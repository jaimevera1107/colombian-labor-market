"""The flat column export exposes both ICML and GEIH without altering the source."""

from datetime import datetime
import json

import pandas as pd
import pytest
from openpyxl import load_workbook

from icml.delivery.builder import sha256_file
from icml.delivery.simple import build_simple
from icml.sectoral.formality import DELIVERED_PATH, LEGACY_DELIVERED_PATH, PRODUCT_ID


@pytest.fixture(params=[DELIVERED_PATH, LEGACY_DELIVERED_PATH])
def delivery(tmp_path, request):
    path = tmp_path / "delivery"
    csv = path / request.param
    csv.parent.mkdir(parents=True)
    csv.write_text(
        "universe,period,dep_code,sector_code,employed,informal,formal,informality_rate,"
        "formality_rate,retropolated,extrapolated_territory,provisional,status\n"
        "census,2026-09,5,04,10,6,4,.6,.4,False,False,True,ICML_ESTIMATE_NOT_OFFICIAL\n"
        "geih,2026-09,5,SIN_MAPEO,0,0,0,,,False,False,True,EXPERIMENTAL_NOT_OFFICIAL\n",
        encoding="utf-8",
    )
    manifest = {
        "outputs": [], "run_id": "test-cutoff-2026-09", "cutoff": "2026-09",
        "supplemental_outputs": {PRODUCT_ID: {"path": request.param, "sha256": sha256_file(csv)}},
    }
    (path / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path, csv


def test_stable_tables_export_both_and_preserve_excel_types(delivery, tmp_path):
    path, source = delivery
    digest = sha256_file(source)
    out = tmp_path / "export"
    build_simple(path, out, stable_names=True)
    report = json.loads((out / "EXPORT_MANIFEST.json").read_text("utf-8"))
    assert report["cutoff"] == "2026-09" and len(report["files"]) == 2
    rel = "sectoral_informality/sectoral_informality_departments"
    wb = load_workbook(out / f"universe_census/{rel}.xlsx", read_only=True)
    try:
        header, data = list(wb["datos"].values)
        row = dict(zip(header, data, strict=True))
        assert row["Date"] == datetime(2026, 9, 1)
        assert row["Code"] == "05" and row["Sector"] == "04"
        assert row["Provisional"] is True
        assert row["FormalityRate"] == .4
    finally:
        wb.close()
    frame = pd.read_csv(out / f"universe_geih/{rel}.csv", dtype=str)
    assert frame.Sector.iloc[0] == "SIN_MAPEO"
    assert frame.InformalityRate.isna().all()
    assert frame.Status.iloc[0] == "ICML_ESTIMATE_NOT_OFFICIAL"
    assert sha256_file(source) == digest


def test_exports_one_format_and_refuses_to_overwrite(delivery, tmp_path):
    path, _ = delivery
    out = tmp_path / "only"
    build_simple(path, out, stable_names=True, universes=("geih",), csv=False)
    assert len(list(out.rglob("*.xlsx"))) == 1
    assert not list(out.rglob("*.csv"))
    assert not (out / "universe_census").exists()
    with pytest.raises(FileExistsError):
        build_simple(path, out)
    with pytest.raises(ValueError, match="inside the source delivery"):
        build_simple(path, path / "unsafe")


def test_export_does_not_publish_a_partial_folder(delivery, tmp_path):
    path, _ = delivery
    out = tmp_path / "partial"

    def fail(frame, target):
        raise RuntimeError("writer failed")

    with pytest.raises(RuntimeError, match="writer failed"):
        build_simple(path, out, writer=fail)
    assert not out.exists()
