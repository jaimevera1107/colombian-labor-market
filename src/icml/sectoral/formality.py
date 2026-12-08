"""Frozen, non-official departmental/sectoral formality from H9 and H16."""

from __future__ import annotations

import hashlib
import json
from importlib.resources import files
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import expit, logit

from icml.domain.cutoff import month_labels

PRODUCT_ID = "informalidad.sector_departamental"
FILENAME = f"{PRODUCT_ID}.csv"
DELIVERED_PATH = f"sectoral_informality/{FILENAME}"
LEGACY_DELIVERED_PATH = f"experimental/{FILENAME}"
ESTIMATE_STATUS = "ICML_ESTIMATE_NOT_OFFICIAL"
LEGACY_STATUS = "EXPERIMENTAL_NOT_OFFICIAL"


def resolve_delivery_path(folder: Path, entry: dict) -> Path:
    """Allow only recognized, checksummed representations of the delivery panel."""
    from icml.delivery.builder import sha256_file

    relative = entry.get("path")
    if relative not in (DELIVERED_PATH, LEGACY_DELIVERED_PATH):
        raise ValueError("Unknown sectoral informality delivery path")
    path = Path(folder) / relative
    if not path.resolve().is_relative_to(Path(folder).resolve()):
        raise ValueError("Sectoral informality path escapes the delivery")
    if not path.is_file() or sha256_file(path) != entry.get("sha256"):
        raise ValueError("Missing or altered sectoral informality panel. Run icml verify.")
    return path

TOLERANCE = 1e-3
KEYS = ["period", "dep_code", "sector_code"]
OUTPUT_KEYS = ["universe", *KEYS]
STATUSES = ["employed", "informal", "formal"]
SECTORS = tuple(f"{n:02d}" for n in range(1, 13)) + ("SIN_MAPEO",)
# A fixed aggregate bridge for H16; do not label the original branches Rev. 5.
BRIDGE = dict(zip(
    ("A", "B", "C", "D_E", "F", "G", "H", "I", "J", "K", "L",
     "M_N", "O_P_Q", "R_S_T_U", "NO_INFO"),
    ("01", "02", "03", "04", "05", "06", "06", "06", "07", "08",
     "09", "10", "11", "12", "SIN_MAPEO"), strict=True,
))
COLUMNS = {
    "geih": ("employed_represented_sector_proxy", "geih_employed",
             "informal_geih", "formal_geih"),
    "census": ("employed_full_sector", "employed", "informal_full", "formal_full"),
}
TARGETS = {
    "geih": ("geih_employed", "informal_geih", "formal_geih"),
    "census": ("employed", "informal_full", "formal_full"),
}


def _finite_nonnegative(a: np.ndarray) -> bool:
    return bool(np.isfinite(a).all() and (a >= 0).all())


def _probabilities(z: np.ndarray, w: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Apply one log-odds shift per territory-month, retaining every sector count."""
    lo = np.full(len(z), -80.)
    hi = np.full(len(z), 80.)
    for _ in range(57):
        mid = (lo + hi) / 2
        counts = (expit(z + mid[:, None]) * w).sum(axis=1)
        below = counts < target
        lo = np.where(below, mid, lo)
        hi = np.where(below, hi, mid)
    p = expit(z + ((lo + hi) / 2)[:, None])
    p[target <= 0] = 0
    p[(target > 0) & (target >= w.sum(axis=1))] = 1
    return p


def _columns(frame: pd.DataFrame) -> np.ndarray:
    return frame[STATUSES].to_numpy(dtype=float)


def audit_panel(
    panel: pd.DataFrame, anchors: dict[str, pd.DataFrame],
    sectoral: dict[str, pd.DataFrame], cutoff: str,
) -> dict:
    """Independently check shape, reproduced H16 cells and H9 totals and rates."""
    months = month_labels(last=cutoff)
    if (
        set(panel["universe"]) != {"census", "geih"}
        or sorted(panel["period"].unique()) != months
        or len(panel) != len(months) * 33 * len(SECTORS) * 2
        or panel.duplicated(OUTPUT_KEYS).any()
    ):
        raise ValueError("Incomplete sectoral informality calendar or duplicate keys")
    vals = _columns(panel)
    residual = float(np.abs(vals[:, 1] + vals[:, 2] - vals[:, 0]).max())
    if not _finite_nonnegative(vals) or residual > TOLERANCE:
        raise ValueError("Invalid sectoral informality counts")
    real = panel["employed"].gt(0)
    for name, qty in [("informality_rate", "informal"), ("formality_rate", "formal")]:
        v = panel.loc[real, name].to_numpy(float)
        expected = (panel.loc[real, qty] / panel.loc[real, "employed"]).to_numpy()
        if (not np.isfinite(v).all() or (v < 0).any() or (v > 1).any()
                or (len(v) and np.abs(v - expected).max() > 1e-9)
                or panel.loc[~real, name].notna().any()):
            raise ValueError(f"Invalid {name} or undefined zero-employment rate")
    gaps = {}
    for universe in COLUMNS:
        p = panel.loc[panel.universe.eq(universe)]
        bydept = p.groupby(KEYS[:2], sort=True)[STATUSES].sum()
        occupied = p.set_index(KEYS).employed.sort_index()
        expected = anchors[universe].set_index(KEYS[:2])[STATUSES].sort_index()
        bycell = sectoral[universe].set_index(KEYS).employed.sort_index()
        if (not occupied.index.equals(bycell.index)
                or not bydept.index.equals(expected.index)
                or len(bydept) != len(months) * 33
                or bydept.index.get_level_values("dep_code").nunique() != 33
                or set(p.sector_code) != set(SECTORS)):
            raise ValueError(f"Incompatible keys for {universe}")
        gaps[universe] = {
            **{f"h9_{k}": float(v) for k, v in (bydept - expected).abs().max().items()},
            "h16_cells": float((occupied - bycell).abs().max()),
        }
    if any(not np.isfinite(x) or x > TOLERANCE for g in gaps.values() for x in g.values()):
        raise ValueError(f"H9/H16 margins incompatible: {gaps}")
    return {"status": "PASS", "rows": len(panel), "max_gap_persons": gaps,
            "max_identity_gap_persons": residual, "tolerance_persons": TOLERANCE}


def _aggregate_h16(frame: pd.DataFrame, value: str) -> pd.DataFrame:
    if frame.duplicated(KEYS).any() or set(frame.sector_code) != set(BRIDGE):
        raise ValueError("Unknown, missing or duplicate H16 sector")
    if (not _finite_nonnegative(frame[value].to_numpy(float))
            or not frame.groupby(KEYS[:2]).size().eq(len(BRIDGE)).all()):
        raise ValueError("Incomplete or invalid H16 cells")
    return (frame.assign(sector_code=frame.sector_code.map(BRIDGE))
            .groupby(KEYS, as_index=False)[value].sum().rename(columns={value: "employed"}))


def _input(h9: Path, h16: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    h = pd.read_csv(h9, dtype={"period": str, "dep_code": int})
    s = pd.read_csv(h16, dtype={"period": str, "dep_code": int, "sector_code": str})
    return h, s


def build_panel(h9: Path, h16: Path, target: Path, cutoff: str) -> dict:
    """Generate one auditable CSV, using no training file or external data."""
    bundle = files("icml.sectoral").joinpath("data/sectoral_informality_v1.json").read_bytes()
    spec = json.loads(bundle)
    h, s = _input(h9, h16)
    panels = []
    anchors, cells = {}, {}
    for universe, (emp, total, informal, formal) in COLUMNS.items():
        a = h[KEYS[:2] + [total, informal, formal]].rename(
            columns=dict(zip((total, informal, formal), STATUSES, strict=True))
        ).sort_values(KEYS[:2])
        e = _aggregate_h16(s, emp).sort_values(KEYS)
        if (a.duplicated(KEYS[:2]).any() or not _finite_nonnegative(_columns(a))
                or not e[KEYS[:2]].drop_duplicates().reset_index(drop=True)
                .equals(a[KEYS[:2]].reset_index(drop=True))):
            raise ValueError(f"Invalid H9 anchors for {universe}")
        if not e.groupby(KEYS[:2]).size().eq(len(SECTORS)).all():
            raise ValueError(f"Incomplete H16 bridge for {universe}")
        weights = e.employed.to_numpy(float).reshape((-1, len(SECTORS)))
        target_i = a.informal.to_numpy(float)
        logits = logit(np.clip(np.divide(
            target_i, a.employed.to_numpy(float), out=np.zeros(len(a)),
            where=a.employed.to_numpy(float) > 0,
        ), .002, .998))
        w = np.asarray(spec["w"], dtype=float)
        z = np.column_stack((w[:12] + logits[:, None] * (w[12] + w[13:]), logits))
        for j, d in enumerate(a.dep_code):
            g = spec["territory_groups"].get(str(d))
            for k in range(12):
                z[j, k] += (spec["groups"].get(f"{g}/{k + 1}", 0.)
                            + spec["department"].get(f"{d}/{k + 1}", 0.))
        p = _probabilities(z, weights, target_i).ravel()
        result = e.assign(universe=universe)
        result.loc[result.employed.lt(1e-8), "employed"] = 0.
        result["informal"] = result.employed * p
        result["formal"] = result.employed - result.informal
        result["informality_rate"] = np.where(result.employed.gt(0), p, np.nan)
        result["formality_rate"] = np.where(result.employed.gt(0), 1 - p, np.nan)
        result["retropolated"] = result.period.lt(f"{min(spec['training_years'])}-01")
        result["extrapolated_territory"] = ~result.dep_code.isin(spec["territorios_anclados"])
        result["provisional"] = result.period.gt(f"{max(spec['training_years'])}-12")
        result["status"] = ESTIMATE_STATUS
        panels.append(result)
        anchors[universe], cells[universe] = a, e
    panel = pd.concat(panels, ignore_index=True)[OUTPUT_KEYS + STATUSES + [
        "informality_rate", "formality_rate", "retropolated", "extrapolated_territory",
        "provisional", "status",
    ]]
    audit = audit_panel(panel, anchors, cells, cutoff)
    panel.to_csv(target, index=False, float_format="%.12g", lineterminator="\n")
    return {**audit, "model_version": spec["version"],
            "model_sha256": hashlib.sha256(bundle).hexdigest(),
            "training_years": spec["training_years"],
            "model_input_reference_sha256": spec["training_input_sha256"],
            "target_schema": "icml.sectoral_informality.v1"}


def promote_panel(source: Path, target: Path, legacy_audit: dict) -> dict:
    """Change only the final CSV status field of an already audited vintage.

    The caller verifies the active source hash and the eight source-product
    hashes. Keeping the original row bytes avoids platform-dependent changes
    in the published numbers, even if an estimate was calculated on Windows.
    """
    bundle = files("icml.sectoral").joinpath("data/sectoral_informality_v1.json").read_bytes()
    version = json.loads(bundle)["version"]
    previous_bundle = bundle.replace(
        f'"version": "{version}"'.encode(), f'"version": "{version}-experimental"'.encode(), 1,
    )
    original_digest = hashlib.sha256(previous_bundle).hexdigest()
    if (legacy_audit.get("status") != "PASS"
            or legacy_audit.get("model_sha256") != original_digest):
        raise ValueError("The archived sectoral panel was not audited with the supported legacy model")
    old_suffix = b"," + LEGACY_STATUS.encode()
    new_suffix = b"," + ESTIMATE_STATUS.encode()
    source_lines = source.read_bytes().splitlines(keepends=True)
    if not source_lines or not source_lines[0].rstrip(b"\r\n").endswith(b",status"):
        raise ValueError("Missing final status field in archived sectoral panel")
    rows = len(source_lines) - 1
    if legacy_audit.get("rows") != rows or rows == 0:
        raise ValueError("Archived sectoral panel row count differs from the audit")
    for i in range(1, len(source_lines)):
        row = source_lines[i].rstrip(b"\r\n")
        if not row.endswith(old_suffix):
            raise ValueError("Unexpected status in archived sectoral panel")
        source_lines[i] = row[:-len(old_suffix)] + new_suffix + source_lines[i][len(row):]
    target.write_bytes(b"".join(source_lines))
    return {
        **legacy_audit, "model_version": version,
        "source_model_sha256": original_digest,
        "model_sha256": hashlib.sha256(bundle).hexdigest(),
        "metadata_only_promotion": True,
    }


def verify_delivered(
    panel_path: Path, h9: dict[str, Path], h16: dict[str, Path], cutoff: str,
    *, expected_status: str = ESTIMATE_STATUS,
) -> dict:
    """Repeat the core identities from the files a reader received."""
    panel = pd.read_csv(panel_path, dtype={"period": str, "sector_code": str})
    if set(panel["status"]) != {expected_status}:
        raise ValueError("Unexpected sectoral informality provenance status")
    anchors = {
        u: pd.read_csv(path, usecols=KEYS[:2] + STATUSES, dtype={"period": str})
        for u, path in h9.items()
    }
    cells = {}
    # Separate deliveries use the common name employed_sector in both universes.
    for u, path in h16.items():
        f = pd.read_csv(path, usecols=KEYS + ["employed_sector"], dtype={"period": str})
        cells[u] = _aggregate_h16(f, "employed_sector")
    return audit_panel(panel, anchors, cells, cutoff)
