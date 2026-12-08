from __future__ import annotations

import pandas as pd
import pytest

from icml.cli import main
from icml.plots import delivery
from icml.plots.forecast import BASELINE, LAB, LEGACY, load_forecasts


def _fixture(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / "datos" / "1_ingesta").mkdir(parents=True)
    root = tmp_path / "datos" / "3_salida"
    origin, later = root / "august", root / "september"
    for path in (origin, later):
        path.mkdir(parents=True)
        (path / "MANIFEST.json").write_text("{}", encoding="utf-8")
    history = pd.DataFrame(
        {
            "Date": pd.to_datetime(["2025-09-01", "2026-08-01"]),
            "UnemploymentRate": [0.08, 0.09],
        }
    )
    realized = pd.concat(
        [
            history,
            pd.DataFrame(
                {
                    "Date": [pd.Timestamp("2026-09-01")],
                    "UnemploymentRate": [0.085],
                }
            ),
        ],
        ignore_index=True,
    )

    def load(path):
        frames = history if path == origin else realized
        cutoff = "2026-08" if path == origin else "2026-09"
        return {("census", "labor", "national"): frames}, delivery.Meta(cutoff)

    monkeypatch.setattr(delivery, "load_frames", load)
    native = origin.with_name("august_forecasts")
    native.mkdir()
    native_csv = native / "forecasts_EXPERIMENTAL.csv"
    native_csv.write_text(
        "product,universe,unit,variable,period,horizon,forecast\n"
        "labor.nacionales,census,ICML_COMPLETO,unemployment_rate,2026-09,1,0.088\n",
        encoding="utf-8",
    )
    lab = origin.with_name("august_forecast_lab")
    lab.mkdir()
    lab_csv = lab / "forecasts.csv"
    lab_csv.write_text(
        "universe,product,territory_id,indicator,model,window,horizon,origin,target_period,forecast\n"
        "census,labor.nacionales,ICML_COMPLETO,unemployment_rate,baseline,120,1,2026-08,2026-09,0.084\n",
        encoding="utf-8",
    )
    return origin, later, lab_csv


def test_plots_command_compares_with_realized_month(tmp_path, monkeypatch):
    origin, later, _ = _fixture(tmp_path, monkeypatch)
    assert (
        main(
            [
                "plots",
                "--root",
                str(tmp_path),
                "--folder",
                str(later),
                "--only",
                "forecasts",
                "--forecast-origin",
                str(origin),
            ]
        )
        == 0
    )
    destination = later.with_name("september_plots")
    assert (destination / "forecasts/census_national.png").read_bytes()[
        :4
    ] == b"\x89PNG"
    assert (
        "forecasts/forecast_errors.csv"
        in (destination / "index.html").read_text()
    )
    scored = pd.read_csv(
        destination / "forecasts/forecast_errors.csv"
    ).set_index("engine")
    assert set(scored.index) == {LEGACY, LAB, BASELINE}
    assert scored.loc[LEGACY, "error_pp"] == pytest.approx(0.30)
    assert scored.loc[LAB, "error_pp"] == pytest.approx(-0.10)
    assert scored.loc[BASELINE, "error_pp"] == pytest.approx(-0.50)
    assert set(scored["target"]) == {"2026-09"}
    assert set(scored["horizon"]) == {1}
    assert scored["correct_direction"].all()


def test_plot_never_scores_the_future(tmp_path, monkeypatch):
    origin, _, _ = _fixture(tmp_path, monkeypatch)
    dest, count = delivery.render_delivery(origin, groups=("forecasts",))
    assert count == 1
    assert not (dest / "forecasts/forecast_errors.csv").exists()


def test_rejects_wrong_forecast_origin(tmp_path, monkeypatch):
    origin, _, csv = _fixture(tmp_path, monkeypatch)
    csv.write_text(csv.read_text().replace("2026-08", "2026-07"))
    with pytest.raises(ValueError, match="forecast origin"):
        load_forecasts(origin, "2026-08")


def test_rejects_duplicate_forecast_keys(tmp_path, monkeypatch):
    origin, _, csv = _fixture(tmp_path, monkeypatch)
    text = csv.read_text()
    csv.write_text(text + text.splitlines()[-1] + "\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_forecasts(origin, "2026-08")



def test_integrated_forecast_has_one_lab_series_and_accepts_external_comparison(tmp_path, monkeypatch):
    origin, _, external = _fixture(tmp_path, monkeypatch)
    integrated = origin.with_name(origin.name + "_forecasts") / "forecasts.csv"
    integrated.write_text(
        "universe,product,territory_id,indicator,model,origin,target_period,horizon,forecast\n"
        "census,labor.nacionales,ICML_COMPLETO,unemployment_rate,icml_hw,2026-08,2026-09,1,0.086\n",
        encoding="utf-8",
    )
    forecasts = load_forecasts(origin, "2026-08")
    assert forecasts[["engine", "model"]].values.tolist() == [[LAB, "icml_hw"]]
    comparison = load_forecasts(origin, "2026-08", lab_csv=external)
    assert set(comparison.engine) == {LAB, "External Forecast Lab"}
