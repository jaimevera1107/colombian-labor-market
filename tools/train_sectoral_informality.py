"""Fit a candidate from annual aggregate references; never used by icml update."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import logit

from icml.sectoral.formality import _probabilities
from icml.sectoral.predictive_integration import GROUPS

REQUIRED = {
    "dpto", "anio", "agrupacion", "sector", "correlativa", "vintage",
    "estado", "ocupados", "formales", "informales", "sin_clasificar",
    "tasa_informal_pct", "n", "n_efectiva_kish", "cobertura_ei_pct",
}


def train(reference: Path, h9: Path, version: str) -> dict:
    """Return a serializable candidate with versioned training provenance."""
    raw = pd.read_csv(reference, dtype={"sector": str})
    missing = REQUIRED - set(raw)
    if missing:
        raise ValueError(f"Missing annual reference columns: {sorted(missing)}")
    r = raw.loc[
        raw.agrupacion.eq(12) & raw.sector.ne("SIN_MAPEO")
        & raw.estado.eq("MARCO_2018_RECONSTRUIDO_NO_OFICIAL")
    ].copy()
    if (r.empty or r.duplicated(["anio", "dpto", "sector"]).any()
            or set(r.correlativa) != {"LEGACY_MAS_DANE_SIN_MAPEO"}
            or set(r.vintage) != {"MARCO2018_ANUAL_DANE"}
            or r[["ocupados", "formales", "informales", "sin_clasificar"]].lt(0).any().any()
            or not r.tasa_informal_pct.between(0, 100).all()):
        raise ValueError("Invalid annual reference or mixed route, definitions or keys")
    r["sector"] = r.sector.astype(int)
    if set(r.sector) != set(range(1, 13)) or not set(r.dpto).issubset(GROUPS):
        raise ValueError("Invalid sector or territory code")
    h = pd.read_csv(h9, usecols=["period", "dep_code", "geih_employed", "informal_geih"])
    if h.duplicated(["period", "dep_code"]).any():
        raise ValueError("Duplicate H9 keys")
    h["anio"] = h.period.str[:4].astype(int)
    g = h.groupby(["anio", "dep_code"])
    annual = g[["geih_employed", "informal_geih"]].sum().join(g.period.nunique().rename("months"))
    annual["b"] = annual.informal_geih / annual.geih_employed
    a = r.merge(annual[["b", "months"]], left_on=["anio", "dpto"], right_index=True,
                how="left", validate="many_to_one")
    if not a.months.eq(12).all() or not a.b.between(0, 1).all():
        raise ValueError("Missing or incomplete H9 annual controls")
    n = len(a)
    s = a.sector.to_numpy() - 1
    hlog = logit(np.clip(a.b.to_numpy(), .002, .998))
    ans = logit(np.clip(a.tasa_informal_pct.to_numpy() / 100, .002, .998))
    x = np.zeros((n, 25))
    x[np.arange(n), s] = 1.
    x[:, 12] = hlog
    x[np.arange(n), 13 + s] = hlog
    coef = np.linalg.solve(x.T @ x + np.diag([.01] * 12 + [4] + [12] * 12), x.T @ ans)
    a["raw"] = x @ coef
    a["label"] = ans
    a["err"] = 0.
    for _, one in a.groupby(["anio", "dpto"]):
        occ = one.ocupados.to_numpy()
        p = _probabilities(one.raw.to_numpy()[None, :], occ[None, :],
                           np.asarray([occ.sum() * one.b.iloc[0]]))[0]
        residual = one.label.to_numpy() - logit(np.clip(p, .002, .998))
        a.loc[one.index, "err"] = residual - np.average(residual, weights=occ)
    a["group"] = a.dpto.map(GROUPS)

    def estimate(col: str, penalty: int) -> dict:
        pooled = a.groupby([col, "sector"]).err.agg(["sum", "count"])
        return {f"{k}/{s}": float(v["sum"] / (v["count"] + penalty))
                for (k, s), v in pooled.iterrows()}

    regional = estimate("group", 12)
    a["err"] -= [regional.get(f"{g}/{s}", 0.) for g, s in zip(a.group, a.sector, strict=True)]
    return {
        "version": version,
        "w": coef.tolist(),
        "groups": regional,
        "department": estimate("dpto", 4),
        "territory_groups": {str(k): v for k, v in GROUPS.items()},
        "training_years": sorted(map(int, a.anio.unique())),
        "territorios_anclados": sorted(map(int, a.dpto.unique())),
        "training_input_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
    }


def main() -> None:
    """Write a separate candidate without replacing the packaged model."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--annual-reference", required=True, type=Path)
    p.add_argument("--h9", required=True, type=Path)
    p.add_argument("--version", required=True)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    candidate = train(args.annual_reference, args.h9, args.version)
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(candidate, out, ensure_ascii=False, sort_keys=True, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
