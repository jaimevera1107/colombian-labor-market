"""Plot and score saved forecasts without refitting the models."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from icml.plots.delivery import RATES, Frames, Meta, _heading, _mpl, series

RATES_BY_VARIABLE = {
    "unemployment_rate": "UnemploymentRate",
    "employment_rate": "EmploymentRate",
    "participation_rate": "ParticipationRate",
    "informality_rate": "InformalityRate",
}
LEGACY = "Holt-Winters"
LAB = "Forecast Lab"
EXTERNAL_LAB = "External Forecast Lab"
BASELINE = "Seasonal naive"
KEY = ["universe", "level", "unit", "rate", "month", "engine"]
COLORS = {LEGACY: "#0072B2", LAB: "#D55E00", EXTERNAL_LAB: "#008867"}


def _national_unit(universe: str, domain: str) -> str:
    if universe == "census":
        return "ICML_COMPLETO"
    if domain == "informality":
        return "GEIH_REPRESENTADO_CNPV2018"
    return "DANE_REFERENCIA"


def _first(table: pd.DataFrame, *columns: str) -> pd.Series:
    for column in columns:
        if column in table:
            return table[column]
    msg = " or ".join(columns)
    raise ValueError(f"Forecast CSV needs column {msg}")


def _canonical(
    table: pd.DataFrame,
    engine: str,
    cutoff: str,
) -> pd.DataFrame:
    """Translate the CSV fields without guessing series universe or units."""
    month = _first(table, "period", "target_period", "target_month", "target")
    point = _first(table, "forecast", "yhat", "point", "point_forecast")
    variable = _first(table, "variable", "indicator", "measure", "metric")
    raw_rate = variable.map(lambda v: RATES_BY_VARIABLE.get(v, v))
    if "level" in table:
        level = (
            table["level"]
            .str.lower()
            .replace(
                {"department": "departments", "nacional": "national"},
            )
        )
    else:
        product = _first(table, "product", "source_product", "domain")
        level = product.str.extract(r"(nacionales|departamentos)$")[0].map(
            {"nacionales": "national", "departamentos": "departments"},
        )
    universe = _first(table, "universe").str.lower()
    unit = _first(
        table,
        "unit",
        "unit_id",
        "territory",
        "territory_code",
        "territory_id",
    )
    unit = unit.where(
        ~unit.str.fullmatch(r"\d{1,2}", na=False), unit.str.zfill(2)
    )
    unit = unit.where(
        ~(
            (level == "national")
            & unit.isin(
                ["00", "national", "national_total", "TOTAL_NACIONAL"],
            )
        ),
        "ICML_COMPLETO",
    )
    out = pd.DataFrame(
        {
            "universe": universe,
            "level": level,
            "unit": unit,
            "rate": raw_rate,
            "month": pd.to_datetime(month, errors="coerce").dt.to_period("M"),
            "point": pd.to_numeric(point, errors="coerce"),
            "engine": engine,
            "model": table.get("model", engine),
        }
    )
    out = out[out["rate"].isin(RATES)]
    if out.empty:
        raise ValueError(f"{engine}: no matching labor rates in forecast CSV.")
    origin = pd.Period(cutoff, freq="M")
    origin_columns = (
        "origin",
        "origin_period",
        "origin_month",
        "cutoff",
        "forecast_origin",
    )
    for column in origin_columns:
        if column in table:
            reported = pd.to_datetime(
                table.loc[out.index, column],
                errors="coerce",
            ).dt.to_period("M")
            if not (reported == origin).all():
                raise ValueError(
                    f"{engine}: forecast origin does not match {cutoff}."
                )
            break
    if "horizon" in table:
        horizon = pd.to_numeric(
            table.loc[out.index, "horizon"], errors="coerce"
        )
        months = out["month"].map(
            lambda m: m.ordinal - origin.ordinal if pd.notna(m) else np.nan,
        )
        if not (months == horizon).all():
            raise ValueError(
                f"{engine}: inconsistent forecast horizon/origin."
            )
    bad = (
        out["month"].isna()
        | (out["month"] <= origin)
        | ~np.isfinite(out["point"])
        | ~out["universe"].isin(["census", "geih"])
        | ~out["level"].isin(["national", "departments"])
        | out["unit"].isna()
    )
    if bad.any():
        raise ValueError(f"{engine}: invalid key, date or point forecast.")
    if out.duplicated(KEY).any():
        raise ValueError(f"{engine}: duplicate forecast keys.")
    return out.reset_index(drop=True)


def load_forecasts(
    origin: Path,
    cutoff: str,
    *,
    lab_csv: Path | None = None,
) -> pd.DataFrame:
    """Load full-horizon engine CSVs beside the exact origin delivery."""
    native = origin.with_name(f"{origin.name}_forecasts")
    integrated = native / "forecasts.csv"
    files = (
        {LAB: integrated, EXTERNAL_LAB: lab_csv} if integrated.is_file()
        else {
            LEGACY: native / "forecasts_EXPERIMENTAL.csv",
            LAB: lab_csv or origin.with_name(f"{origin.name}_forecast_lab") / "forecasts.csv",
        }
    )
    if lab_csv is not None and not lab_csv.is_file():
        raise FileNotFoundError(lab_csv)
    checks = []
    for engine, path in files.items():
        if path is not None and path.is_file():
            try:
                checks.append(
                    _canonical(pd.read_csv(path, dtype=str), engine, cutoff)
                )
            except ValueError as exc:
                raise ValueError(f"{path}: {exc}") from exc
    return pd.concat(checks, ignore_index=True) if checks else pd.DataFrame()


def _lookup(
    frames: Frames,
    universe: str,
    level: str,
    unit: str,
    rate: str,
) -> pd.Series:
    domain, column, *_ = RATES[rate]
    frame = series(
        frames, universe, domain, level, unit if level != "national" else None
    )
    if frame is None or frame.empty or column not in frame:
        return pd.Series(dtype="float64", index=pd.PeriodIndex([], freq="M"))
    choice = frame.set_index(frame["Date"].dt.to_period("M"))[column]
    if choice.index.has_duplicates:
        raise ValueError(
            f"Multiple observations per month for {universe}/{unit}/{rate}."
        )
    return choice


def error_rows(
    predicted: pd.DataFrame,
    actual_frames: Frames,
    origin_frames: Frames,
    cutoff: str,
) -> pd.DataFrame:
    """Score realized targets and build seasonal naive from the origin."""
    records = []
    group = ["universe", "level", "unit", "rate"]
    origin = pd.Period(cutoff, freq="M")
    for key, forecasts in predicted.groupby(group, sort=True):
        universe, level, unit, rate = key
        if level == "national" and unit != _national_unit(
            universe, RATES[rate][0]
        ):
            continue
        actual = _lookup(actual_frames, universe, level, unit, rate)
        original = _lookup(origin_frames, universe, level, unit, rate)
        last = original.get(origin, np.nan)
        for month, rows in forecasts.groupby("month"):
            outcome = actual.get(month, np.nan)
            if not np.isfinite(outcome):
                continue
            horizon = month.ordinal - origin.ordinal
            models = {
                row.engine: (row.model, row.point)
                for row in rows.itertuples(index=False)
            }
            previous_year = month - 12
            if previous_year <= origin:
                baseline = original.get(previous_year, np.nan)
                if np.isfinite(baseline):
                    models[BASELINE] = (BASELINE, baseline)
            for engine, (model, point) in models.items():
                error = (point - outcome) * 100
                direction = None
                if np.isfinite(last):
                    direction = bool(
                        np.sign(np.round(point - last, 12))
                        == np.sign(np.round(outcome - last, 12)),
                    )
                records.append(
                    {
                        **dict(zip(group, key, strict=True)),
                        "origin": str(origin),
                        "target": str(month),
                        "horizon": horizon,
                        "engine": engine,
                        "model": model,
                        "forecast": point,
                        "actual": outcome,
                        "error_pp": error,
                        "absolute_error_pp": abs(error),
                        "correct_direction": direction,
                    }
                )
    return pd.DataFrame(records)


def plot_comparison(
    forecasts: pd.DataFrame,
    actual: Frames,
    history: Frames,
    meta: Meta,
    origin: str,
    *,
    universe: str,
    code: str | None,
    name: str,
    destination: Path,
    dpi: int,
) -> bool:
    """Plot saved curves and actual values with the forecast origin marked."""
    level = "departments" if code else "national"
    curves = forecasts[
        (forecasts["universe"] == universe)
        & (forecasts["level"] == level)
        & (
            forecasts["unit"].eq(code)
            if code
            else forecasts["unit"].eq(
                forecasts["rate"].map(
                    lambda rate: _national_unit(universe, RATES[rate][0]),
                )
            )
        )
    ]
    if curves.empty:
        return False
    cutoff = pd.Period(origin, freq="M")
    plt, mdates, percent, _ = _mpl()  # type: ignore[no-untyped-call]
    fig, grid = plt.subplots(2, 2, figsize=(12, 7), layout="constrained")
    axes: Iterable[Any] = grid.flat
    for (rate, (domain, _, label, _)), ax in zip(
        RATES.items(), axes, strict=True
    ):
        unit = code or _national_unit(universe, domain)
        past = _lookup(history, universe, level, unit, rate)
        past = past.loc[(past.index > cutoff - 24) & (past.index <= cutoff)]
        if not past.empty:
            ax.plot(
                past.index.to_timestamp(),
                past,
                color="#4A4A4A",
                label="Origin history",
            )
        observed = _lookup(actual, universe, level, unit, rate)
        observed = observed.loc[observed.index > cutoff]
        if not observed.empty:
            ax.plot(
                observed.index.to_timestamp(),
                observed,
                color="#009E73",
                marker="o",
                lw=1.6,
                label="New ICML data",
            )
        for engine, rows in curves.loc[curves["rate"] == rate].groupby(
            "engine"
        ):
            dates = rows.sort_values("month")
            ax.plot(
                dates["month"].dt.to_timestamp(),
                dates["point"],
                marker=".",
                color=COLORS[engine],
                lw=1.6,
                label=engine,
            )
        if not (curves["rate"] == rate).any():
            ax.text(
                0.02, 0.04, "No forecast for this rate", transform=ax.transAxes
            )
        ax.axvline(cutoff.start_time, ls=":", color="0.5")
        ax.set_title(label)
        ax.yaxis.set_major_formatter(percent(1.0))
        ax.xaxis.set_major_locator(mdates.MonthLocator(interval=6))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            ax.legend(handles, labels, loc="best")
    _heading(
        fig,
        f"Forecast comparison · {name}",
        meta,
        f"Forecast origin {origin} · {universe}",
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=dpi)
    plt.close(fig)
    return True
