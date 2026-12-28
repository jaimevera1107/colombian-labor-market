"""Independent, versioned seasonal companion to a verified ICML delivery."""
from __future__ import annotations

import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels
from scipy.special import expit, logit

from icml.delivery.builder import sha256_file
from icml.delivery.verify import verify_delivery
from icml.sectoral.formality import BRIDGE, PRODUCT_ID, resolve_delivery_path
from icml.seasonal.engine import METHODS, SCHEMA, adjust_series, read_registry, seasonal_signal, signature

COUNTS = ["population", "working_age", "labor_force", "employed", "unemployed", "inactive"]
FORM = ["formal", "informal"]
RATES = {"unemployment_rate": ("unemployed", "labor_force"),
         "employment_rate": ("employed", "working_age"),
         "participation_rate": ("labor_force", "working_age"),
         "informality_rate": ("informal", "employed"),
         "formality_rate": ("formal", "employed")}
TOL = 0.002


def ratio(a, b):
    """Undefined rates stay missing; never fill zero denominators."""
    return np.divide(np.asarray(a, dtype=float), np.asarray(b, dtype=float), out=np.full(len(a), np.nan), where=np.asarray(b) > 0)


def assert_close(a, b, label):
    """Require closure in people, not independently rounded percentages."""
    if not np.allclose(a, b, atol=TOL, rtol=0, equal_nan=False):
        raise ValueError(f"{label}: closure failed, maximum gap {np.max(np.abs(np.asarray(a)-np.asarray(b)))}")


def load_table(folder, manifest, universe, domain, level):
    """Load the exact manifest entry and normalize only the identifiers."""
    entries = [e for e in manifest["outputs"] if
               (e["universe"], e["domain"], e["level"]) == (universe, domain, level)
               and e["path"].endswith(".csv")]
    if len(entries) != 1:
        raise ValueError(f"Missing or repeated {universe}/{domain}/{level}")
    p = folder / entries[0]["path"]
    if not p.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Invalid delivery path")
    frame = pd.read_csv(p, dtype={"period": str, "dep_code": str, "city_code": str, "sector_code": str})
    for c in ("dep_code", "city_code"):
        if c in frame:
            frame[c] = frame[c].str.zfill(2)
    return frame


def add_rates(frame, rates=RATES):
    """Recalculate rates from the corresponding original and adjusted levels."""
    for suffix in ("", "_sa"):
        for name, (num, denom) in rates.items():
            if num + suffix in frame and denom + suffix in frame:
                frame[name + suffix] = ratio(frame[num + suffix].to_numpy(), frame[denom + suffix].to_numpy())
    return frame


def reconcile_labor(frame, has_formality=True):
    """Preserve census/projection population; scale only if PET exceeds it."""
    if has_formality:
        frame["employed_sa"] = frame.formal_sa + frame.informal_sa
    frame["labor_force_sa"] = frame.employed_sa + frame.unemployed_sa
    frame["working_age_sa"] = frame.labor_force_sa + frame.inactive_sa
    frame["population_sa"] = frame.population
    excess = frame.working_age_sa > frame.population_sa
    scale = np.minimum(1, ratio(frame.population_sa.to_numpy(), frame.working_age_sa.to_numpy()))
    scale = np.where(np.isfinite(scale), scale, 1)
    for c in (FORM if has_formality else ["employed"]) + ["unemployed", "inactive"]:
        frame[c + "_sa"] *= scale
    if has_formality:
        frame["employed_sa"] = frame.formal_sa + frame.informal_sa
    frame["labor_force_sa"] = frame.employed_sa + frame.unemployed_sa
    frame["working_age_sa"] = frame.labor_force_sa + frame.inactive_sa
    frame["population_cap_applied"] = excess
    return add_rates(frame)


def reconcile_sector(frame, labor):
    """Proportionally reconcile fine branch levels to the department totals."""
    x = frame.merge(labor[["period", "dep_code", "employed_sa"]],
                    on=["period", "dep_code"], validate="many_to_one")
    sums = x.groupby(["period", "dep_code"])["employed_sector_sa"].transform("sum")
    if ((sums <= 0) & (x.employed_sa > 0)).any():
        raise ValueError("No sector allocation support")
    x["employed_sector_sa"] *= np.divide(x.employed_sa.to_numpy(), sums.to_numpy(), out=np.zeros(len(x)), where=sums.to_numpy() > 0)
    x["sector_share_sa"] = ratio(x.employed_sector_sa.to_numpy(), x.employed_sa.to_numpy())
    x["sector_share"] = ratio(x.employed_sector.to_numpy(),
                              x.groupby(["period", "dep_code"]).employed_sector.transform("sum").to_numpy())
    return x.drop(columns=["employed_sa"])


def reconcile_formality(panel, sector, labor):
    """Reconcile formal status to H9 totals and the fine-to-coarse H16 bridge."""
    groups = (sector.assign(sector_code=sector.sector_code.map(BRIDGE))
              .groupby(["period", "dep_code", "sector_code"], as_index=False).employed_sector_sa.sum())
    key = ["period", "dep_code", "sector_code"]
    y = panel.merge(groups, on=key, validate="one_to_one").merge(
        labor[["period", "dep_code", "informal_sa"]].rename(columns={"informal_sa": "target"}),
        on=key[:2], validate="many_to_one").sort_values(key).reset_index(drop=True)
    if len(y) != len(panel) or not y.groupby(key[:2]).size().eq(len(set(BRIDGE.values()))).all():
        raise ValueError("Missing sector/formality keys")
    n = len(set(BRIDGE.values()))
    w = y.employed_sector_sa.to_numpy().reshape(-1, n)
    i = y.informal_sa.to_numpy().reshape(-1, n)
    f = y.formal_sa.to_numpy().reshape(-1, n)
    raw = ratio(y.informal.to_numpy(), y.employed.to_numpy()).reshape(-1, n)
    p = np.divide(i, i + f, out=np.nan_to_num(raw, nan=.5).copy(), where=i + f > 0)
    z = logit(np.clip(p, 1e-10, 1 - 1e-10))
    target = y.target.to_numpy().reshape(-1, n)[:, 0]
    lo, hi = np.full(len(target), -80.), np.full(len(target), 80.)
    for _ in range(58):
        m = (lo + hi) / 2
        s = (expit(z + m[:, None]) * w).sum(axis=1)
        lo = np.where(s < target, m, lo)
        hi = np.where(s < target, hi, m)
    prob = expit(z + ((lo + hi) / 2)[:, None])
    prob[target <= 0] = 0
    prob[target >= w.sum(axis=1)] = 1
    y["employed_sa"] = w.ravel()
    y["informal_sa"] = (prob * w).ravel()
    y["formal_sa"] = y.employed_sa - y.informal_sa
    return add_rates(y.drop(columns=["target", "employed_sector_sa"]))


RECONCILIATIONS = ("direct-v1", "hybrid-v2")
HYBRID_START = "2021-01"
HYBRID_MONTHS = 24


def resolve_reconciliation(registry: dict | None, requested: str) -> str:
    """A registry freezes the policy; explicit override creates a new delivery."""
    old = registry.get("reconciliation", "direct-v1") if registry is not None else "hybrid-v2"
    policy = old if requested == "auto" else requested
    if old not in RECONCILIATIONS or policy not in RECONCILIATIONS:
        raise ValueError("Invalid reconciliation policy")
    return policy


def hybrid_weight(period: pd.Series) -> np.ndarray:
    """Transition only after the sector-formality eligible calibration start."""
    dates = pd.PeriodIndex(period, freq="M")
    return np.clip((dates.asi8 - pd.Period(HYBRID_START, freq="M").ordinal)
                   / HYBRID_MONTHS, 0.0, 1.0)


def reconcile_indirect(panel: pd.DataFrame, fine: pd.DataFrame,
                       labor: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Close adjusted formal/informal components separately and bridge to fine branches.

    The direct fine sector estimates determine support and within-group shares.
    A zero-support group remains zero. Department status totals are exact.
    """
    keys = ["period", "dep_code"]
    group_keys = keys + ["sector_code"]
    support = (fine.assign(sector_code=fine.sector_code.map(BRIDGE))
               .groupby(group_keys, as_index=False).employed_sector_sa.sum()
               .rename(columns={"employed_sector_sa": "support"}))
    y = (panel.merge(support, on=group_keys, validate="one_to_one")
         .merge(labor[keys + ["formal_sa", "informal_sa"]].rename(
             columns={"formal_sa": "f_target", "informal_sa": "i_target"}),
             on=keys, validate="many_to_one"))
    if len(y) != len(panel) or len(y) != len(support):
        raise ValueError("Incomplete indirect reconciliation support")
    group = [y[k] for k in keys]
    total_support = y.support.groupby(group).transform("sum").to_numpy()
    for col, target in (("formal_sa", "f_target"), ("informal_sa", "i_target")):
        base = y[col].where(y.support > 0, 0.0)
        denom = base.groupby(group).transform("sum").to_numpy()
        target_values = y[target].to_numpy()
        if ((denom <= 0) & (total_support <= 0) & (target_values > 0)).any():
            raise ValueError("No branch support for positive department status")
        fallback = np.divide(y.support.to_numpy(), total_support,
                             out=np.zeros(len(y)), where=total_support > 0)
        shares = np.divide(base.to_numpy(), denom, out=fallback, where=denom > 0)
        y[col] = shares * target_values
    y["employed_sa"] = y.formal_sa + y.informal_sa
    z = (fine.assign(group=fine.sector_code.map(BRIDGE))
         .merge(y[keys + ["sector_code", "employed_sa"]].rename(
             columns={"sector_code": "group", "employed_sa": "group_e"}),
             on=keys + ["group"], validate="many_to_one"))
    if len(z) != len(fine):
        raise ValueError("Missing fine branch in indirect reconciliation")
    denom = z.groupby(keys + ["group"]).employed_sector_sa.transform("sum").to_numpy()
    weights = np.divide(z.employed_sector_sa.to_numpy(), denom,
                        out=np.zeros(len(z)), where=denom > 0)
    z["employed_sector_sa"] = weights * z.group_e
    return z.drop(columns=["group", "group_e"]), y.drop(
        columns=["support", "f_target", "i_target"])


def reconcile_joint(panel: pd.DataFrame, sector: pd.DataFrame, labor: pd.DataFrame,
                    policy: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Preserve exact department and bridge identities for both policies."""
    direct_fine = reconcile_sector(sector, labor)
    direct_group = reconcile_formality(panel, direct_fine, labor)
    if policy == "direct-v1":
        return direct_fine, direct_group
    if policy != "hybrid-v2":
        raise ValueError(f"Unknown reconciliation policy {policy}")
    keys = ["period", "dep_code", "sector_code"]
    indirect_fine, indirect_group = reconcile_indirect(panel, direct_fine, labor)
    fine = direct_fine.sort_values(keys).reset_index(drop=True)
    p = direct_group.sort_values(keys).reset_index(drop=True)
    indirect_fine = indirect_fine.sort_values(keys).reset_index(drop=True)
    indirect_group = indirect_group.sort_values(keys).reset_index(drop=True)
    if not fine[keys].equals(indirect_fine[keys]) or not p[keys].equals(indirect_group[keys]):
        raise ValueError("Direct and indirect keys differ")
    a = hybrid_weight(fine.period)
    b = hybrid_weight(p.period)
    fine["employed_sector_sa"] = ((1-a)*fine.employed_sector_sa
                                  + a*indirect_fine.employed_sector_sa)
    for col in ("employed", "formal", "informal"):
        p[col+"_sa"] = (1-b)*p[col+"_sa"] + b*indirect_group[col+"_sa"]
    fine["reconciliation_weight"] = a
    p["reconciliation_weight"] = b
    fine["sector_share_sa"] = ratio(fine.employed_sector_sa.to_numpy(),
                                    fine.groupby(keys[:2]).employed_sector_sa.transform("sum").to_numpy())
    return fine, add_rates(p)


def audit_bridge(fine: pd.DataFrame, panel: pd.DataFrame) -> float:
    """Check all fine branch cells against their corresponding formality groups."""
    keys = ["period", "dep_code", "sector_code"]
    if set(fine.sector_code) != set(BRIDGE) or set(panel.sector_code) != set(BRIDGE.values()):
        raise ValueError("Incomplete sector nomenclature")
    groups = (fine.assign(sector_code=fine.sector_code.map(BRIDGE))
              .groupby(keys).employed_sector_sa.sum().sort_index())
    target = panel.set_index(keys).employed_sa.sort_index()
    if not groups.index.equals(target.index):
        raise ValueError("Sector bridge keys differ")
    assert_close(groups, target, "Fine-to-coarse group employment")
    return float((groups-target).abs().max())


class SeriesRegistry:
    """Calibrate each level once, then refit exactly those choices."""
    def __init__(self, exe, models, methods, workers, refine_models=False):
        self.exe, self.models, self.methods, self.workers = exe, models, methods, workers
        self.records, self.diagnostics = {}, []
        self.refine_models = refine_models

    def adjust(self, table, keys, cols, start, prefix):
        table = table.sort_values(keys + ["period"]).reset_index(drop=True).copy()
        if table.duplicated(keys + ["period"]).any():
            raise ValueError(f"Duplicate keys in {prefix}")
        groups = table.groupby(keys, sort=False) if keys else [((), table)]
        jobs = []
        for name, g in groups:
            name = name if isinstance(name, tuple) else (name,)
            date = pd.PeriodIndex(g.period, freq="M")
            for c in cols:
                key = "/".join([prefix, *map(str, name), c])
                model = None if self.models is None else self.models.get(key)
                if self.models is not None and model is None:
                    raise ValueError(f"Uncalibrated series: {key}")
                profile_allowed = prefix.endswith(("/sector", "/sector_formality")) and name[-1] not in ("NO_INFO", "SIN_MAPEO")
                jobs.append((key, g.index.to_numpy(), g[c].to_numpy(float), date, model, c, profile_allowed))

        def run(job):
            key, idx, y, date, model, c, profile_allowed = job
            try:
                result, record, diag = adjust_series(y, date, start, model, self.methods, self.exe, profile_allowed, self.refine_models)
            except ValueError as exc:
                raise ValueError(f"{key}: {exc}; {len(date)} dates {date[0]} to {date[-1]}") from exc
            return key, idx, c, result, record, diag

        for c in cols:
            table[c + "_sa"] = np.nan
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for key, idx, c, result, record, diag in pool.map(run, jobs):
                table.loc[idx, c + "_sa"] = result
                self.records[key] = record
                self.diagnostics.append({"series": key, **diag})
        table["history_status"] = np.where(table.period < start, "EARLY_DONOR_OR_UNADJUSTED",
                                           "ELIGIBLE_ICML_HISTORY_NOT_ALL_OBSERVED")
        print(f"  {prefix}: {len(jobs)} series", flush=True)
        return table


def aggregate(frame, keys, cols):
    """Aggregate only additive domains."""
    return frame.groupby(keys, as_index=False)[cols + [c+"_sa" for c in cols]].sum()


def percentage_point_signal(y: np.ndarray, months: np.ndarray) -> float:
    """RMS of recurring rate residuals, in percentage points, not log units."""
    z = pd.Series(np.asarray(y, dtype=float)*100)
    res = (z-z.rolling(13,center=True,min_periods=13).median()).to_numpy()
    keep = np.isfinite(res)
    if keep.sum() < 36 or any(not (keep & (months==m)).any() for m in range(1,13)):
        return 0.0
    levels = np.array([np.median(res[keep & (months==m)]) for m in range(1,13)])
    return float(np.sqrt(np.mean((levels-levels.mean())**2)))


def final_diagnostic(frame, keys, cols, start, prefix):
    """Measure remaining recurring seasonality on the actual published numbers."""
    result = []
    for name, g in (frame.groupby(keys, sort=False) if keys else [((), frame)]):
        g = g.loc[g.period >= start].sort_values("period")
        if not len(g):
            continue
        months = pd.PeriodIndex(g.period, freq="M").month.to_numpy()
        for col in cols:
            orig = g[col].to_numpy(float)
            sa = g[col+"_sa"].to_numpy(float)
            # Rates are recorded in percentage-point units for this diagnostic.
            mult = 100 if col.endswith("_rate") or col.endswith("_share") else 1
            if np.isfinite(orig).all() and np.isfinite(sa).all():
                raw = seasonal_signal(orig*mult, months)
                after = seasonal_signal(sa*mult, months)
                record = {"table": prefix, "key": str(name), "indicator": col,
                          "raw_signal": raw, "final_signal": after,
                          "residual_flag": bool(after >= .005 and after > raw*.8)}
                if col.endswith(("_rate","_share")):
                    record["raw_signal_pp"] = percentage_point_signal(orig,months)
                    record["final_signal_pp"] = percentage_point_signal(sa,months)
                result.append(record)
    return result


def build_seasonal(folder: Path, output: Path, *, universes=("census", "geih"),
                   registry_path=None, exe=None, method="auto", workers=4, excel=False,
                   reconciliation="auto", refine_models=False):
    """Build a separate output atomically; source deliveries are never modified."""
    folder, output = folder.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(folder):
        raise ValueError("Use a new destination outside the source delivery")
    if workers < 1 or workers > 32:
        raise ValueError("workers must be between 1 and 32")
    if exe is not None:
        exe = Path(exe).resolve(strict=True)
    if method in ("x11", "seats") and exe is None:
        raise ValueError("Provide --x13 for X-13 methods")
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    if verify_delivery(folder, write_report=False)["status"] != "PASS":
        raise ValueError("Source delivery failed verification")
    registry = read_registry(Path(registry_path), exe) if registry_path else None
    if registry and registry.get("universes") != list(universes):
        raise ValueError("Registry universes differ from requested universes")
    if registry and registry.get("statsmodels") != statsmodels.__version__:
        raise ValueError("Statsmodels version changed; explicitly recalibrate")
    if refine_models and (registry is None or manifest["cutoff"] != registry["calibration_cutoff"] or manifest["run_id"] != registry["source_run"]):
        raise ValueError("Profile refinement requires the same source run and original calibration cutoff")
    if registry and manifest["cutoff"] < registry["calibration_cutoff"]:
        raise ValueError("Cannot use a registry calibrated after the source cutoff")
    # An older registry has the original direct policy. A fresh calibration
    # uses hybrid-v2; an explicit override produces a new companion and policy.
    policy = resolve_reconciliation(registry, reconciliation)
    methods = tuple(m for m in METHODS if exe or m not in ("x11", "seats")) if method == "auto" else ("none", method) if method != "none" else ("none",)
    reg = SeriesRegistry(exe, registry["series"] if registry else None, methods, workers, refine_models)
    panel_path = resolve_delivery_path(folder, manifest["supplemental_outputs"][PRODUCT_ID])
    all_panel = pd.read_csv(panel_path, dtype={"dep_code":str, "period":str, "sector_code":str})
    all_panel["dep_code"] = all_panel.dep_code.str.zfill(2)
    output.parent.mkdir(parents=True, exist_ok=True)
    audit, final, entries = {}, [], []
    t = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix=".icml-seasonal-", dir=output.parent) as tmp:
        stage = Path(tmp)/"result"
        stage.mkdir()
        def write(name, frame, keys, start, cols):
            p = stage / (name + ".csv")
            p.parent.mkdir(parents=True, exist_ok=True)
            frame["seasonal_status"] = "ICML_SEASONALLY_ADJUSTED_NOT_OFFICIAL"
            if "history_status" not in frame:
                frame["history_status"] = np.where(frame.period < start, "EARLY_DONOR_OR_UNADJUSTED",
                                                    "ELIGIBLE_ICML_HISTORY_NOT_ALL_OBSERVED")
            frame.to_csv(p, index=False, encoding="utf-8-sig")
            entries.append({"path":p.relative_to(stage).as_posix(),"rows":len(frame),"sha256":sha256_file(p)})
            final.extend(final_diagnostic(frame, keys, cols, start, name))
            if excel:
                xp = p.with_suffix(".xlsx")
                from icml.seasonal.excel import write_table_xlsx, verify_table_xlsx
                write_table_xlsx(frame,xp)
                verify_table_xlsx(xp,len(frame),frame.columns.tolist())
                entries.append({"path":xp.relative_to(stage).as_posix(),"rows":len(frame),"sha256":sha256_file(xp)})

        for u in universes:
            print(f"Seasonal calibration / refit: {u}", flush=True)
            def load(domain, level):
                return load_table(folder, manifest, u, domain, level)
            prefix = f"universe_{u}"
            d = load("labor", "departments")[["period","dep_code",*COUNTS]]
            inf = load("informality", "departments")
            d = d.merge(inf[["period","dep_code","employed",*FORM]].rename(columns={"employed":"anchor_e"}),
                        on=["period","dep_code"], validate="one_to_one")
            assert_close(d.employed, d.anchor_e, "Department H9/H16 employment")
            d = d.drop(columns="anchor_e")
            assert_close(d.employed, d.formal+d.informal, "Department original formality")
            d = reconcile_labor(reg.adjust(d, ["dep_code"], FORM+["unemployed","inactive"], "2001-01", f"{u}/department"))
            c = load("labor","cities")[["period","city_code","city_name",*COUNTS]]
            ci = load("informality","cities")[["period","city_code","employed_frozen","informal_estimated","formal_estimated"]]
            c = c.merge(ci, on=["period","city_code"], validate="one_to_one")
            assert_close(c.employed,c.employed_frozen,"City employment")
            c = c.rename(columns={"formal_estimated":"formal","informal_estimated":"informal"}).drop(columns="employed_frozen")
            c = reconcile_labor(reg.adjust(c,["city_code"],FORM+["unemployed","inactive"],"2001-01",f"{u}/city"))
            s = load("sectoral","departments")[["period","dep_code","sector_code","employed_sector"]]
            if set(s.sector_code) != set(BRIDGE):
                raise ValueError("Unexpected fine sector nomenclature")
            s = reg.adjust(s,["dep_code","sector_code"],["employed_sector"],"2015-01",f"{u}/sector")
            panel = all_panel.loc[all_panel.universe.eq(u),["period","dep_code","sector_code","employed",*FORM,"retropolated","extrapolated_territory","provisional"]]
            p = reg.adjust(panel,["dep_code","sector_code"],FORM,"2021-01",f"{u}/sector_formality")
            s, p = reconcile_joint(p,s,d,policy)
            bridge_gap = audit_bridge(s,p)
            n=add_rates(aggregate(d,["period"],COUNTS+FORM))
            n["national_type"]="ICML_COMPLETO" if u=="census" else "GEIH_REPRESENTADO_CNPV2018"
            sn=aggregate(s,["period","sector_code"],["employed_sector"])
            for suffix in ("","_sa"):
                sn["sector_share"+suffix] = ratio(sn["employed_sector"+suffix].to_numpy(), sn.groupby("period")["employed_sector"+suffix].transform("sum").to_numpy())
            pn=add_rates(aggregate(p,["period","sector_code"],["employed",*FORM]))
            # Direct official national reference is a separate GEIH domain; do
            # not silently identify it with sum of represented departments.
            if u=="geih":
                ref = load("labor","national")[["period","national_type",*COUNTS]]
                ref = reconcile_labor(reg.adjust(ref,[],["employed","unemployed","inactive"],"2001-01",f"{u}/national_reference"),False)
                write(f"{prefix}/national_reference",ref,[],"2001-01",COUNTS+[k for k in RATES if k in ref])
            # All identities independently checked on final exported levels.
            di=d.set_index(["period","dep_code"]).sort_index()
            sd=s.groupby(["period","dep_code"]).employed_sector_sa.sum().sort_index()
            pdp=p.groupby(["period","dep_code"])[[x+"_sa" for x in ["employed",*FORM]]].sum().sort_index()
            if not sd.index.equals(di.index) or not pdp.index.equals(di.index):
                raise ValueError("Department keys do not match sector keys")
            assert_close(sd,di.employed_sa,"Sector employment")
            for x in ["employed",*FORM]:
                assert_close(pdp[x+"_sa"],di[x+"_sa"],f"Sector formality {x}")
                if not np.isfinite(p[x+"_sa"]).all() or (p[x+"_sa"] < 0).any():
                    raise ValueError("Non-finite or negative sector status")
            for frame in (d,c,n):
                assert_close(frame.employed_sa+frame.unemployed_sa,frame.labor_force_sa,"Labor force")
                assert_close(frame.labor_force_sa+frame.inactive_sa,frame.working_age_sa,"Working-age")
                assert_close(frame.formal_sa+frame.informal_sa,frame.employed_sa,"Formality")
                if (frame.working_age_sa-frame.population_sa>TOL).any():
                    raise ValueError("Working-age population exceeds population")
            assert_close(p.formal_sa+p.informal_sa,p.employed_sa,"Sector status")
            audit[u]={"departments":d.dep_code.nunique(),"cities":c.city_code.nunique(),
                      "fine_sector_rows":len(s),"formality_sector_rows":len(p),
                      "max_sector_employment_gap":float((sd-di.employed_sa).abs().max()),
                      "max_sector_formality_gap":float((pdp-di[pdp.columns]).abs().to_numpy().max()),
                      "population_caps":int(d.population_cap_applied.sum()+c.population_cap_applied.sum()),
                      "max_sector_bridge_gap":bridge_gap}
            for lev,frame,keys in (("departments",d,["dep_code"]),("cities",c,["city_code"]),("national",n,[])):
                write(f"{prefix}/labor_{lev}",frame,keys,"2001-01",COUNTS+FORM+list(RATES))
            for lev,frame,keys in (("departments",s,["dep_code","sector_code"]),("national",sn,["sector_code"])):
                write(f"{prefix}/sectoral_{lev}",frame,keys,"2015-01",["employed_sector","sector_share"])
            for lev,frame,keys in (("departments",p,["dep_code","sector_code"]),("national",pn,["sector_code"])):
                write(f"{prefix}/sectoral_formality_{lev}",frame,keys,"2021-01",["employed",*FORM,"informality_rate","formality_rate"])
        if registry and set(reg.records) != set(registry["series"]):
            raise ValueError("Registry keys differ from the current delivery")
        models = {"schema":SCHEMA,"statsmodels":statsmodels.__version__,"x13_sha256":signature(exe),
                  "universes":list(universes),"calibration_cutoff":registry["calibration_cutoff"] if registry else manifest["cutoff"],
                  "source_run":registry["source_run"] if registry else manifest["run_id"],
                  "reconciliation":policy,"series":reg.records}
        (stage/"MODELS.json").write_text(json.dumps(models,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        pd.DataFrame(reg.diagnostics).to_csv(stage/"FIT_DIAGNOSTICS.csv",index=False)
        final_frame = pd.DataFrame(final)
        final_frame.to_csv(stage/"FINAL_DIAGNOSTICS.csv",index=False)
        # Complementary rates describe the same formal/informal composition.
        # Retain both in the full table but report the unique diagnostic in pp.
        rates = final_frame.loc[final_frame.indicator.str.endswith(("_rate","_share"))].copy()
        rates["rate_family"] = rates.indicator.replace({"formality_rate":"formality_composition",
                                                       "informality_rate":"formality_composition"})
        rate_summary = (rates.groupby(["table","key","rate_family"],as_index=False)
                        .agg(raw_signal_pp=("raw_signal_pp","max"), final_signal_pp=("final_signal_pp","max"),
                             residual_flag=("residual_flag","max")))
        rate_summary.to_csv(stage/"RATE_DIAGNOSTICS.csv",index=False)
        unique_flagged_rates = rate_summary.loc[rate_summary.residual_flag]
        # Compare the same eligible span and indicator for independently fitted
        # primary sector components versus the final reconciled components.
        import ast
        components = final_frame.loc[
            (final_frame.table.str.endswith("/sectoral_departments") & final_frame.indicator.eq("employed_sector"))
            | (final_frame.table.str.endswith("/sectoral_formality_departments") & final_frame.indicator.isin(FORM))
        ].copy()
        def model_key(row):
            dep, sector = ast.literal_eval(row.key)
            u = row.table.split("/")[0].removeprefix("universe_")
            domain = "sector" if row.indicator == "employed_sector" else "sector_formality"
            return f"{u}/{domain}/{dep}/{sector}/{row.indicator}"
        components["series"] = components.apply(model_key,axis=1)
        fit_frame = pd.DataFrame(reg.diagnostics)
        joined = components.merge(fit_frame[["series","method","adjusted_signal"]],on="series",validate="one_to_one")
        if len(joined) != len(components):
            raise ValueError("Missing pre-reconciliation diagnostics")
        joined["prefit_flag"] = (joined.adjusted_signal >= .005) & (joined.adjusted_signal > joined.raw_signal*.8)
        joined["transition"] = np.select(
            [joined.prefit_flag & joined.residual_flag, ~joined.prefit_flag & joined.residual_flag,
             joined.prefit_flag & ~joined.residual_flag],
            ["PERSISTENT","INTRODUCED_BY_RECONCILIATION","RESOLVED_BY_RECONCILIATION"],default="NO_FLAG")
        joined["residual_category"] = joined.series.str.contains("/NO_INFO/|/SIN_MAPEO/",regex=True)
        joined.to_csv(stage/"RECONCILIATION_DIAGNOSTICS.csv",index=False)
        report = {"schema":"icml.seasonal.v1","source_run":manifest["run_id"],"cutoff":manifest["cutoff"],
                  "source_manifest_sha256":sha256_file(folder/"MANIFEST.json"),"status":"PASS_IDENTITIES",
                  "reconciliation":policy,
                  "reconciliation_counts":{str(k):int(v) for k,v in joined.transition.value_counts().items()},
                  "distinct_flagged_rate_families":len(unique_flagged_rates),
                  "flagged_rate_families_gt_1pp":int((unique_flagged_rates.final_signal_pp>1).sum()),
                  "diagnostics_sha256":{n:sha256_file(stage/n) for n in ("FIT_DIAGNOSTICS.csv","FINAL_DIAGNOSTICS.csv","RECONCILIATION_DIAGNOSTICS.csv","RATE_DIAGNOSTICS.csv")},
                  "model_count":len(reg.records),"residual_flags":sum(r["residual_flag"] for r in final),
                  "elapsed_s":time.perf_counter()-t,"audit":audit,"outputs":entries,
                  "model_sha256":sha256_file(stage/"MODELS.json")}
        (stage/"SEASONAL_MANIFEST.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        if output.exists():
            raise FileExistsError(output)
        stage.rename(output)
    return report
