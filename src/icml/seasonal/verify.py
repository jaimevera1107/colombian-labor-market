"""Independent read-back verification and national charts for seasonal outputs."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from icml.delivery.builder import sha256_file
from icml.seasonal.pipeline import COUNTS, FORM, RATES, TOL, assert_close, ratio, audit_bridge


def verify(folder: Path) -> dict:
    """Verify file hashes, row counts, coverage, and accounting from saved CSVs."""
    folder = folder.resolve()
    m = json.loads((folder/"SEASONAL_MANIFEST.json").read_text(encoding="utf8"))
    if m["schema"] != "icml.seasonal.v1" or sha256_file(folder/"MODELS.json") != m["model_sha256"]:
        raise ValueError("Invalid seasonal manifest or model registry")
    for name, digest in m.get("diagnostics_sha256",{}).items():
        p = folder/name
        if not p.resolve().is_relative_to(folder) or sha256_file(p) != digest:
            raise ValueError(f"Altered diagnostic: {name}")
    tables = {}
    for item in m["outputs"]:
        p = folder/item["path"]
        if not p.resolve().is_relative_to(folder) or sha256_file(p) != item["sha256"]:
            raise ValueError(f"Altered output: {item['path']}")
        if p.suffix == ".csv":
            f = pd.read_csv(p,dtype={"period":str,"dep_code":str,"city_code":str,"sector_code":str})
            if len(f) != item["rows"]:
                raise ValueError(f"Row count changed: {item['path']}")
            keys = ["period"] + [c for c in ("dep_code","city_code","sector_code") if c in f]
            if f.duplicated(keys).any():
                raise ValueError(f"Duplicate keys: {item['path']}")
            expected = pd.period_range("1993-01",m["cutoff"],freq="M").astype(str).tolist()
            for _, g in (f.groupby(keys[1:]) if len(keys)>1 else [(None,f)]):
                if sorted(g.period.tolist()) != expected:
                    raise ValueError(f"Incomplete monthly history: {item['path']}")
            for c in (COUNTS+FORM+["employed_sector"]):
                if c+"_sa" in f and (not np.isfinite(f[c+"_sa"]).all() or (f[c+"_sa"]<0).any()):
                    raise ValueError(f"Invalid adjusted level: {item['path']}/{c}")
            for rate,(a,b) in RATES.items():
                if rate+"_sa" in f:
                    if not np.allclose(f[rate+"_sa"],ratio(f[a+"_sa"],f[b+"_sa"]),
                                       rtol=0,atol=1e-10,equal_nan=True):
                        raise ValueError(f"Incorrect rate: {item['path']}/{rate}")
            tables[item["path"].removesuffix(".csv")]=f
    for u, info in m["audit"].items():
        pref="universe_"+u+"/"
        d=tables[pref+"labor_departments"].set_index(["period","dep_code"]).sort_index()
        nat=tables[pref+"labor_national"].set_index("period").sort_index()
        s=tables[pref+"sectoral_departments"]
        p=tables[pref+"sectoral_formality_departments"]
        if d.reset_index().dep_code.nunique()!=33 or set(s.sector_code)=={""} or "SIN_MAPEO" not in set(p.sector_code):
            raise ValueError("Missing departments or residual sector")
        for name in ["labor_departments","labor_cities","labor_national"]+(["national_reference"] if u=="geih" else []):
            f=tables[pref+name]
            assert_close(f.employed_sa+f.unemployed_sa,f.labor_force_sa,name)
            assert_close(f.labor_force_sa+f.inactive_sa,f.working_age_sa,name)
            if "formal_sa" in f:
                assert_close(f.formal_sa+f.informal_sa,f.employed_sa,name)
            if (f.working_age_sa-f.population_sa>TOL).any():
                raise ValueError("Working age exceeds population")
        sg=s.groupby(["period","dep_code"]).employed_sector_sa.sum().sort_index()
        pg=p.groupby(["period","dep_code"])[["employed_sa","informal_sa","formal_sa"]].sum().sort_index()
        if not sg.index.equals(d.index) or not pg.index.equals(d.index):
            raise ValueError("Inconsistent territorial keys")
        assert_close(sg,d.employed_sa,"Sector employment")
        assert_close(pg,d[pg.columns],"Sector formality")
        assert_close(p.formal_sa+p.informal_sa,p.employed_sa,"Sector cell")
        audit_bridge(s,p)
        if not s.groupby(["period","dep_code"]).size().eq(15).all() or not p.groupby(["period","dep_code"]).size().eq(13).all():
            raise ValueError("Incomplete department-sector panel")
        for table, count_columns in (("sectoral",["employed_sector"]),("sectoral_formality",["employed","formal","informal"])):
            dep=tables[pref+table+"_departments"]
            national=tables[pref+table+"_national"].set_index(["period","sector_code"]).sort_index()
            cols=[c+"_sa" for c in count_columns]
            by_sector=dep.groupby(["period","sector_code"])[cols].sum().sort_index()
            if not national.index.equals(by_sector.index):
                raise ValueError("National sector keys do not equal department sums")
            assert_close(by_sector,national[cols],"National sector totals")
        for col in COUNTS+FORM:
            assert_close(d.groupby(level=0)[col+"_sa"].sum(),nat[col+"_sa"],"National sum")
    return {"status":"PASS","files":len(m["outputs"]),"series":m["model_count"],"cutoff":m["cutoff"]}


def plot_national(folder: Path, output: Path) -> Path:
    """Draw original and adjusted national levels and rates, never overwrite."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    verify(folder)
    if output.exists() or output.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Use a new chart destination outside the companion")
    output.mkdir(parents=True)
    for u in ("census","geih"):
        path=folder/f"universe_{u}"/"labor_national.csv"
        if not path.exists():
            continue
        df=pd.read_csv(path)
        df["date"]=pd.to_datetime(df.period)
        fig,axes=plt.subplots(3,2,figsize=(13,9),sharex=True,constrained_layout=True)
        for ax,(col,title,scale) in zip(axes.ravel(),[
            ("employed","Ocupados (millones)",1e-6),
            ("informal","Informales (millones)",1e-6),
            ("unemployment_rate","Desocupación (%)",100),
            ("employment_rate","Ocupación (%)",100),
            ("participation_rate","Participación (%)",100),
            ("informality_rate","Informalidad (%)",100)]):
            ax.plot(df.date,df[col]*scale,color="#a4adb7",lw=.8,label="Original")
            ax.plot(df.date,df[col+"_sa"]*scale,color="#006d77",lw=1.2,label="Ajustada")
            ax.set_title(title,loc="left");ax.grid(alpha=.2)
        axes[0,0].legend(frameon=False)
        fig.suptitle("ICML | "+("Universo censal" if u=="census" else "GEIH representado")+" | Estimaciones no oficiales")
        fig.savefig(output/f"national_{u}.png",dpi=160)
        plt.close(fig)
    return output


def revisions(previous: Path, current: Path, output: Path) -> Path:
    """Compare two immutable companions on their common monthly keys."""
    verify(previous)
    verify(current)
    if output.exists() or any(output.resolve().is_relative_to(x.resolve()) for x in (previous,current)):
        raise ValueError("Use a new revision report outside both companions")
    a=json.loads((previous/"SEASONAL_MANIFEST.json").read_text(encoding="utf8"))
    b=json.loads((current/"SEASONAL_MANIFEST.json").read_text(encoding="utf8"))
    paths={e["path"] for e in a["outputs"] if e["path"].endswith(".csv")}
    if paths!={e["path"] for e in b["outputs"] if e["path"].endswith(".csv")}:
        raise ValueError("Different table coverage")
    rows=[]
    for path in sorted(paths):
        opts={"dtype":{"period":str,"dep_code":str,"city_code":str,"sector_code":str}}
        x=pd.read_csv(previous/path,**opts)
        y=pd.read_csv(current/path,**opts)
        keys=["period"]+[c for c in ("dep_code","city_code","sector_code") if c in x]
        cols=[c for c in x if c.endswith("_sa") and pd.api.types.is_numeric_dtype(x[c]) and c[:-3] in x]
        z=x[keys+cols+[c[:-3] for c in cols]].merge(y[keys+cols+[c[:-3] for c in cols]],on=keys,
                                          suffixes=("_old","_new"),validate="one_to_one")
        if len(z)!=min(len(x),len(y)):
            raise ValueError("Unexpected changes in series coverage")
        latest=z.period.max()
        for c in cols:
            sa=(z[c+"_new"]-z[c+"_old"]).abs()
            raw=(z[c[:-3]+"_new"]-z[c[:-3]+"_old"]).abs()
            last=sa[z.period==latest]
            rows.append({"table":path,"indicator":c,"overlap_rows":len(z),"last_common_month":latest,
                         "raw_max_abs_revision":raw.max(),"sa_max_abs_revision":sa.max(),
                         "sa_last_common_mean_abs_revision":last.mean(),
                         "sa_last_common_max_abs_revision":last.max()})
    output.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(rows).to_csv(output,index=False,encoding="utf-8-sig",mode="x")
    return output
