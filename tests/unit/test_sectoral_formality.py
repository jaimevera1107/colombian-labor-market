"""The supplemental CIIU panel must close against H9 and H16 as delivered."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from icml.sectoral.formality import BRIDGE, ESTIMATE_STATUS, LEGACY_STATUS, build_panel, verify_delivered


def _inputs(root: Path) -> tuple[Path, Path]:
    h, s = [], []
    for dep in range(1, 34):
        full, geih = float(dep * 100), float(dep * 80)
        h.append(dict(period="1993-01", dep_code=dep,
                      employed=full, geih_employed=geih,
                      informal_full=full * .57, formal_full=full * .43,
                      informal_geih=geih * .61, formal_geih=geih * .39))
        s.extend(dict(period="1993-01", dep_code=dep, sector_code=sector,
                      employed_full_sector=full / 14 if sector != "NO_INFO" else 0,
                      employed_represented_sector_proxy=geih / 14 if sector != "NO_INFO" else 0)
                 for sector in BRIDGE)
    hpath, spath = root / "h9.csv", root / "h16.csv"
    pd.DataFrame(h).to_csv(hpath, index=False)
    pd.DataFrame(s).to_csv(spath, index=False)
    return hpath, spath


def test_full_grid_and_balance(tmp_path: Path) -> None:
    h, s = _inputs(tmp_path)
    path = tmp_path / "out.csv"
    a = build_panel(h, s, path, "1993-01")
    p = pd.read_csv(path, dtype={"sector_code": str})
    assert a["status"] == "PASS"
    assert a["rows"] == len(p) == 33 * 13 * 2
    assert p.loc[p.sector_code.eq("SIN_MAPEO"), "informality_rate"].isna().all()
    assert p.loc[p.employed.gt(0), "informality_rate"].between(0, 1).all()
    assert p.retropolated.all()
    assert set(p.status) == {ESTIMATE_STATUS}
    assert np.abs(p.informal + p.formal - p.employed).max() < 1e-6
    by = p.groupby("universe")[["employed", "informal"]].sum()
    assert by.loc["geih", "informal"] == pytest.approx(.61 * by.loc["geih", "employed"])
    assert by.loc["census", "informal"] == pytest.approx(.57 * by.loc["census", "employed"])
    # Build the H9/H16 views that the delivery format gives readers.
    anchors, sectors = {}, {}
    for u, cols, count in [
        ("census", ["employed", "informal_full", "formal_full"], "employed_full_sector"),
        ("geih", ["geih_employed", "informal_geih", "formal_geih"],
         "employed_represented_sector_proxy"),
    ]:
        anchors[u], sectors[u] = tmp_path / f"h9_{u}.csv", tmp_path / f"h16_{u}.csv"
        a = pd.read_csv(h)[["period", "dep_code", *cols]]
        a.columns = ["period", "dep_code", "employed", "informal", "formal"]
        a.to_csv(anchors[u], index=False)
        pd.read_csv(s)[["period", "dep_code", "sector_code", count]].rename(
            columns={count: "employed_sector"}
        ).to_csv(sectors[u], index=False)
    assert verify_delivered(path, anchors, sectors, "1993-01")["status"] == "PASS"
    p.assign(status=LEGACY_STATUS).to_csv(path, index=False)
    assert verify_delivered(path, anchors, sectors, "1993-01", expected_status=LEGACY_STATUS)["status"] == "PASS"
    with pytest.raises(ValueError, match="provenance status"):
        verify_delivered(path, anchors, sectors, "1993-01")
    p.loc[0, "informal"] += 1.
    p.to_csv(path, index=False)
    with pytest.raises(ValueError, match="counts"):
        verify_delivered(path, anchors, sectors, "1993-01")


def test_reject_incompatible_margins(tmp_path: Path) -> None:
    h, s = _inputs(tmp_path)
    raw = pd.read_csv(h)
    raw.loc[0, "formal_geih"] += 20
    raw.to_csv(h, index=False)
    path = tmp_path / "out.csv"
    with pytest.raises(ValueError, match="incompatible"):
        build_panel(h, s, path, "1993-01")
    assert not path.exists()


def test_reject_missing_native_branch(tmp_path: Path) -> None:
    h, s = _inputs(tmp_path)
    pd.read_csv(s).iloc[1:].to_csv(s, index=False)
    path = tmp_path / "out.csv"
    with pytest.raises(ValueError, match="Incomplete"):
        build_panel(h, s, path, "1993-01")
    assert not path.exists()


def test_promotion_keeps_archived_decimal_bytes_and_checks_audit(tmp_path: Path) -> None:
    from hashlib import sha256
    from importlib.resources import files

    from icml.sectoral.formality import promote_panel

    bundle = files("icml.sectoral").joinpath("data/sectoral_informality_v1.json").read_bytes()
    old_hash = sha256(bundle.replace(
        b'"version": "1.0.0"', b'"version": "1.0.0-experimental"', 1,
    )).hexdigest()
    original = b"period,formal,status\r\n1993-01,7.000000000001," + LEGACY_STATUS.encode() + b"\r\n"
    source, target = tmp_path / "old.csv", tmp_path / "new.csv"
    source.write_bytes(original)
    report = {"status": "PASS", "rows": 1, "model_sha256": old_hash}
    result = promote_panel(source, target, report)
    assert result["metadata_only_promotion"] and result["model_version"] == "1.0.0"
    assert source.read_bytes() == original
    assert target.read_bytes() == original.replace(LEGACY_STATUS.encode(), ESTIMATE_STATUS.encode())
    with pytest.raises(ValueError, match="audited"):
        promote_panel(source, target, {**report, "model_sha256": "wrong"})
    with pytest.raises(ValueError, match="row count"):
        promote_panel(source, target, {**report, "rows": 2})
