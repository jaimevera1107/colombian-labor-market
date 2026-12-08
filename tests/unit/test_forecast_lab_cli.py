import sys
from subprocess import CompletedProcess

from icml.cli import main
from icml.cli import forecast_lab


def _delivery(tmp_path):
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / "datos" / "1_ingesta").mkdir(parents=True)
    delivery = tmp_path / "datos" / "3_salida" / "2026-08-anchored"
    delivery.mkdir(parents=True)
    (delivery / "MANIFEST.json").write_text("{}", encoding="utf-8")
    return delivery


def test_forecast_lab_uses_latest_delivery_and_forwards_options(tmp_path, monkeypatch):
    delivery = _delivery(tmp_path)
    output = delivery.with_name(f"{delivery.name}_forecast_lab")

    def run(command, *, env, check):
        assert command == [
            sys.executable, "-m", "icml_forecast.operational", str(delivery),
            "--output", str(output), "--horizon", "18", "--audit-intervals",
            "--reconcile", "--extra-models", "global_xgboost", "pmdarima_auto_arima",
        ]
        assert check is False
        return CompletedProcess(command, 7)

    monkeypatch.setattr(forecast_lab.subprocess, "run", run)
    assert main([
        "forecast", "--root", str(tmp_path), "--lab-python", sys.executable, "--horizon", "18",
        "--audit-intervals", "--reconcile", "--extra-models",
        "global_xgboost", "pmdarima_auto_arima",
    ]) == 7
    assert not output.exists()


def test_forecast_lab_rejects_output_inside_delivery(tmp_path, capsys):
    delivery = _delivery(tmp_path)
    assert main([
        "forecast", "--root", str(tmp_path), "--engine", "lab",
        "--output", str(delivery / "results"), "--dry-run",
    ]) == 1
    assert "outside the delivery" in capsys.readouterr().err


def test_lab_is_built_in_and_holt_winters_competes(tmp_path, monkeypatch):
    from icml import forecast

    delivery = _delivery(tmp_path)

    def forecast_delivery(folder, *, horizon, fit_years, output, models):
        assert folder == delivery
        assert horizon == 12
        assert fit_years == 10
        assert "icml_hw" in models and "seasonal_naive" in models
        assert output == delivery.with_name(f"{delivery.name}_forecasts")
        return {"series_forecast": 1, "series_skipped": 0}

    monkeypatch.setattr(forecast, "forecast_delivery", forecast_delivery)
    assert main(["forecast", "--root", str(tmp_path)]) == 0



def test_builtin_dry_run_can_limit_to_one_model_without_external_lab(tmp_path, capsys):
    delivery = _delivery(tmp_path)
    assert main(["forecast", "--root", str(tmp_path), "--models", "icml_hw", "--dry-run"]) == 0
    assert "models: icml_hw" in capsys.readouterr().out
    assert not delivery.with_name(delivery.name + "_forecasts").exists()


def test_force_cannot_replace_unrelated_output(tmp_path, capsys):
    _delivery(tmp_path)
    output = tmp_path / "elsewhere"
    output.mkdir()
    (output / "keep.txt").write_text("Do not delete", encoding="utf-8")
    assert main(["forecast", "--root", str(tmp_path), "--output", str(output), "--force"]) == 1
    assert (output / "keep.txt").read_text() == "Do not delete"
    assert "same delivery" in capsys.readouterr().err
