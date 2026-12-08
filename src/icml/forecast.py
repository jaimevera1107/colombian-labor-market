"""Built-in ICML Forecast Lab: time-ordered model selection and forecast exports."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from icml.forecast_models import MODELS, predict

FORECAST_SUFFIX = "_forecasts"
FORECAST_FILENAME = "forecasts.csv"
STATUS = "ICML_MODEL_FORECAST"
DEFAULT_MODELS = ("seasonal_naive", "naive", "drift", "seasonal_drift", "icml_hw")
PRODUCTS = {
    "labor.nacionales": ("national_type", ("employed", "unemployed", "labor_force",
                         "unemployment_rate", "employment_rate", "participation_rate")),
    "labor.departamentos": ("dep_code", ("employed", "unemployed", "unemployment_rate",
                            "employment_rate", "participation_rate")),
    "informalidad.nacionales": ("national_type", ("informality_rate",)),
    "informalidad.departamentos": ("dep_code", ("informality_rate",)),
}



def _future_months(last: str, horizon: int) -> list[str]:
    year, month = int(last[:4]), int(last[5:7])
    out = []
    for _ in range(horizon):
        month += 1
        if month > 12:
            month, year = 1, year + 1
        out.append(f"{year}-{month:02d}")
    return out


def forecast_series(values: np.ndarray, horizon: int, fit_years: int = 10) -> dict | None:
    """Holt-Winters forecast of one series; ``None`` when there is not enough clean history."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing

    y = values[-(fit_years * 12):]
    if len(y) < 36 or not np.isfinite(y).all() or np.allclose(y, y[0]):
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = ExponentialSmoothing(y, trend="add", seasonal="add", seasonal_periods=12, damped_trend=True)
        fit = model.fit(optimized=True)
    point = np.asarray(fit.forecast(horizon), dtype=float)
    resid = np.asarray(fit.resid, dtype=float)
    resid = resid[np.isfinite(resid)]
    spread = 1.2816 * resid.std(ddof=1) * np.sqrt(np.arange(1, horizon + 1)) if len(resid) > 12 else np.full(horizon, np.nan)
    return {"point": point, "lower80": point - spread, "upper80": point + spread,
            "aic": float(fit.aic), "fit_months": int(len(y))}


def _final_window(values: np.ndarray, fit_months: int) -> np.ndarray:
    """Keep the finite suffix only; never bridge missing coverage with zeros."""
    values = values[-fit_months:]
    bad = np.flatnonzero(~np.isfinite(values))
    return values[bad[-1] + 1:] if len(bad) else values


def _point(model: str, values: np.ndarray, horizon: int, is_rate: bool) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        point = np.asarray(predict(model, values, horizon), dtype=float)
    if point.shape != (horizon,) or not np.isfinite(point).all():
        raise ValueError("Non-finite or incomplete forecast")
    return np.clip(point, 0, 1 if is_rate else None)


def _choose(values: np.ndarray, models: tuple[str, ...], horizon: int, fit_months: int, is_rate: bool):
    """Rank candidates by paired MAE on the same prior rolling origins."""
    validation_horizon = min(horizon, 6)
    # Two disjoint holdouts keep the monthly run fast and prohibit future leakage.
    starts = [len(values) - validation_horizon * n for n in (2, 1)]
    folds = [(values[max(0, t - fit_months):t], values[t:t + validation_horizon])
             for t in starts if t >= 36]
    scores = []
    for model in models:
        try:
            errors = np.concatenate([_point(model, train, validation_horizon, is_rate) - actual
                                     for train, actual in folds])
            mae = float(np.abs(errors).mean())
            scores.append((model, mae, len(errors), "OK"))
        except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as exc:
            scores.append((model, None, 0, str(exc)))
    ranked = sorted((row for row in scores if row[1] is not None),
                    key=lambda row: (row[1], models.index(row[0])))
    for model, *_ in ranked:
        try:
            point = _point(model, values[-fit_months:], horizon, is_rate)
            return model, point, scores
        except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError):
            continue
    return None, None, scores


def _calibrate(values: np.ndarray, model: str, horizon: int, fit_months: int, is_rate: bool):
    """Use up to 24 earlier origins; exclude both later model-selection blocks."""
    from icml.forecast_uncertainty import LEVELS, radius

    stop = len(values) - 2 * min(horizon, 6)
    last = stop - horizon
    residuals = []
    for t in range(max(36, last - 23), last + 1):
        try:
            point = _point(model, values[max(0, t - fit_months):t], horizon, is_rate)
        except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError):
            continue
        residuals.append(values[t:t + horizon] - point)
    n = len(residuals)
    for j in range(horizon):
        yield n, {level: radius(np.asarray(residuals)[:, j], level) if n >= 19 else np.nan
                  for level in LEVELS}


def _source_frame(delivery: Path, entry: dict) -> pd.DataFrame:
    path = (delivery / entry["path"]).resolve()
    if not path.is_relative_to(delivery.resolve()):
        raise ValueError("Forecast input path is outside the delivery.")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != entry.get("sha256"):
        raise ValueError(f"Forecast input has an invalid SHA-256: {entry['path']}")
    frame = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False)
    if list(frame.columns) != entry["columns"] or len(frame) != entry["rows"]:
        raise ValueError(f"Forecast input does not match the delivery manifest: {entry['path']}")
    if not frame["universe"].eq(entry["universe"]).all():
        raise ValueError(f"Forecast input universe does not match: {entry['path']}")
    return frame


def forecast_delivery(
    delivery: Path,
    horizon: int = 12,
    fit_years: int = 10,
    output: Path | None = None,
    *,
    models: tuple[str, ...] = DEFAULT_MODELS,
    audit_intervals: bool = False,
    reconcile: bool = False,
) -> dict:
    """Fit and select Forecast Lab models on an immutable monthly delivery."""
    if not 1 <= horizon <= 18 or fit_years < 3:
        raise ValueError("Use a forecast horizon of 1–18 months and at least three fit years.")
    if not models or len(set(models)) != len(models) or not set(models) <= set(MODELS):
        raise ValueError(f"Unknown or repeated forecast models. Select from: {', '.join(MODELS)}.")
    delivery = Path(delivery).resolve()
    output = Path(output).resolve() if output else delivery.with_name(f"{delivery.name}{FORECAST_SUFFIX}")
    if output.is_relative_to(delivery) or delivery.is_relative_to(output):
        raise ValueError("Forecast output must be outside the delivery and cannot contain it.")
    if output.exists():
        raise FileExistsError(f"{output} already exists")
    raw_manifest = (delivery / "MANIFEST.json").read_bytes()
    manifest = json.loads(raw_manifest)
    cutoff = pd.Period(manifest["cutoff"], freq="M")
    months = _future_months(str(cutoff), horizon)
    rows, scores, skipped, intervals = [], [], [], []
    seen = set()
    for entry in manifest["outputs"]:
        product, universe = entry["source_product"], entry["universe"]
        if product not in PRODUCTS or not entry["path"].lower().endswith(".csv"):
            continue
        if universe not in ("census", "geih") or (product, universe) in seen:
            raise ValueError("Invalid or duplicate forecast input product/universe.")
        seen.add((product, universe))
        key, indicators = PRODUCTS[product]
        frame = _source_frame(delivery, entry)
        frame[key] = frame[key].str.strip()
        if key == "dep_code":
            frame[key] = frame[key].str.zfill(2)
        if not frame["period"].str.fullmatch(r"\d{4}-(0[1-9]|1[0-2])").all():
            raise ValueError(f"Invalid monthly periods in {entry['path']}.")
        frame["period"] = pd.PeriodIndex(frame["period"], freq="M")
        if (frame["period"] > cutoff).any() or frame[key].eq("").any() or frame.duplicated([key, "period"]).any():
            raise ValueError(f"Invalid or duplicate forecast input keys in {entry['path']}.")
        calendar = pd.period_range(frame["period"].min(), cutoff, freq="M")
        for unit, group in frame.groupby(key, sort=True):
            g = group.set_index("period").reindex(calendar)
            for variable in indicators:
                k = {"product": product, "universe": universe, "territory_id": unit, "indicator": variable}
                if variable not in g:
                    skipped.append({**k, "reason": "Column not in delivery"})
                    continue
                is_rate = variable.endswith("_rate")
                numeric = pd.to_numeric(g[variable].replace("", np.nan), errors="raise").to_numpy(float)
                if is_rate and np.any((numeric < 0) | (numeric > 1)):
                    raise ValueError(f"Invalid rate outside [0,1]: {k}")
                w = fit_years * 12
                values = _final_window(numeric, w + 2 * min(horizon, 6))
                if len(values) < 36 + min(horizon, 6):
                    skipped.append({**k, "reason": "Insufficient recent consecutive history"})
                    continue
                model, point, comparisons = _choose(values, models, horizon, w, is_rate)
                scores.extend({**k, "model": candidate, "mae": mae, "n": n, "diagnostic": detail,
                               "selected": candidate == model}
                              for candidate, mae, n, detail in comparisons)
                if model is None:
                    skipped.append({**k, "reason": "No candidate scored and fit successfully"})
                    continue
                if audit_intervals:
                    # Retain enough earlier history for calibration, independent of model selection.
                    required = w + 2 * min(horizon, 6) + horizon + 23
                    cal = _final_window(numeric, required)
                    for j, (n, radii) in enumerate(_calibrate(cal, model, horizon, w, is_rate)):
                        flags = {"n_calibration": n, "interval_status":
                                 "CALIBRATED_RETROSPECTIVE" if np.isfinite(radii[95]) else "INSUFFICIENT_CALIBRATION"}
                        for level, spread in radii.items():
                            flags[f"lower{level}"] = float(np.clip(point[j] - spread, 0, 1 if is_rate else None))
                            flags[f"upper{level}"] = float(np.clip(point[j] + spread, 0, 1 if is_rate else None))
                        intervals.append(flags)
                rows.extend({**k, "model": model, "origin": str(cutoff), "target_period": month,
                             "horizon": i + 1, "forecast": float(point[i]), "window": min(w, len(values)),
                             "status": STATUS} for i, month in enumerate(months))
    if not rows:
        raise ValueError("No series could be forecast from this delivery.")
    summary = {
        "schema": "icml.forecast.v1", "run_id": manifest["run_id"], "cutoff": str(cutoff),
        "delivery_sha256": hashlib.sha256(raw_manifest).hexdigest(),
        "icml_version": manifest.get("software_version"), "engine": "Forecast Lab",
        "horizon_months": horizon, "fit_years": fit_years, "models": list(models),
        "validation": {"method": "last two disjoint rolling origins (where available)",
                       "selection": "paired mean absolute error", "horizon": min(horizon, 6)},
        "series_forecast": len(rows) // horizon, "series_skipped": len(skipped), "status": STATUS,
        "scope": "Forecasts, not official observations. The point export is univariate.",
        "intervals": "Historical residuals; no guaranteed coverage" if audit_intervals else "not requested",
        "coherent_rate_policies": bool(reconcile),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    # Stage a complete set and atomically publish the new sibling directory.
    with tempfile.TemporaryDirectory(prefix=".forecast-", dir=output.parent) as work:
        stage = Path(work) / "ready"
        stage.mkdir()
        frame = pd.DataFrame(rows)
        if audit_intervals:
            frame = pd.concat([frame, pd.DataFrame(intervals)], axis=1)
        frame.to_csv(stage / FORECAST_FILENAME, index=False, lineterminator=chr(10))
        if reconcile:
            from icml.forecast_coherence import LABOR, TI, load_denominators, transform

            # Reconcile rates only; bounds were calibrated for the direct models, not the policies.
            rate_columns = ["product", "universe", "territory_id", "indicator", "origin",
                            "target_period", "horizon", "model", "forecast", "status"]
            rates = frame.loc[frame.indicator.isin((*LABOR, TI)), rate_columns]
            denominators = load_denominators(delivery, summary["delivery_sha256"])
            coherent, issues = transform(rates, denominators)
            coherent.to_csv(stage / "coherent_forecasts.csv", index=False, lineterminator=chr(10))
            issues.reindex(columns=["origin", "horizon", "universe", "product", "territory_id",
                                    "policy", "reason"]).to_csv(
                stage / "coherence_diagnostics.csv", index=False, lineterminator=chr(10))
        pd.DataFrame(scores).to_csv(stage / "model_scores.csv", index=False, lineterminator="\n")
        pd.DataFrame(skipped, columns=["product", "universe", "territory_id", "indicator", "reason"]).to_csv(
            stage / "skipped_series.csv", index=False, lineterminator="\n")
        (stage / "FORECAST_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        stage.rename(output)
    return summary
