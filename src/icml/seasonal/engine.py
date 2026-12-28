"""Seasonal adjustment of monthly nonnegative levels, with frozen model choices."""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.seasonal import STL

METHODS = ("none", "stl7", "stl13", "x11", "seats")
MIN_MONTHS = 60
SCHEMA = "icml.seasonal.models.v1"


def signature(path: Path | None) -> str | None:
    """Return the binary fingerprint (not a software version assumption)."""
    return hashlib.sha256(path.read_bytes()).hexdigest() if path else None


def seasonal_signal(y: np.ndarray, months: np.ndarray) -> float:
    """Robust strength of recurring month-of-year pattern in detrended log levels."""
    z = pd.Series(np.log1p(y))
    residual = (z - z.rolling(13, center=True, min_periods=13).median()).to_numpy()
    keep = np.isfinite(residual)
    if keep.sum() < 36:
        return 0.0
    means = np.array([np.median(residual[keep & (months == m)]) for m in range(1, 13)])
    if not np.isfinite(means).all():
        return 0.0
    return float(np.sqrt(np.mean((means - means.mean()) ** 2)))


def x13_adjust(y: np.ndarray, periods: pd.PeriodIndex, method: str, exe: Path) -> tuple[np.ndarray, str]:
    """Execute a fixed log airline spec, without automdl or automatic outliers."""
    if method not in ("x11", "seats") or np.any(y <= 0):
        raise ValueError("X-13 log candidates require strictly positive levels")
    scale = max(float(np.median(y)) / 100, 1e-12)
    lines = [" ".join(f"{v / scale:.10g}" for v in y[i:i + 6]) for i in range(0, len(y), 6)]
    start = periods[0]
    block = "x11{ save=(d11) }" if method == "x11" else "seats{ save=(s11) }"
    ext = "d11" if method == "x11" else "s11"
    spec = (f"series{{ start={start.year}.{start.month:02d} period=12 data=(\n"
            + "\n".join(lines) + "\n)}\ntransform{function=log}\n"
            + "arima{model=(0 1 1)(0 1 1)}\nforecast{maxlead=36}\n" + block + "\n")
    with tempfile.TemporaryDirectory(prefix="icml-sa-") as temp:
        p = Path(temp)
        (p / "series.spc").write_text(spec, encoding="ascii")
        cp = subprocess.run([str(exe), "series"], cwd=p, capture_output=True,
                            text=True, errors="replace", timeout=60)
        error = (p / "series.err").read_text(errors="replace") if (p / "series.err").exists() else ""
        if cp.returncode or "ERROR:" in cp.stdout or "ERROR:" in error or not (p / f"series.{ext}").exists():
            raise ValueError("X-13 rejected the fixed specification: " + (error or cp.stdout)[-600:])
        data = pd.read_csv(p / f"series.{ext}", sep=r"\s+", skiprows=2, header=None,
                           names=["date", "value"], dtype={"date": str})
        expected = [f"{x.year}{x.month:02d}" for x in periods]
        data = data.set_index("date").reindex(expected)
        out = data.value.to_numpy(float) * scale
        if not np.isfinite(out).all() or np.any(out < 0):
            raise ValueError("Invalid or incomplete X-13 output")
        # Preserve warning text in the calibration/diagnostic record.
        return out, " ".join(error.split())[-1200:]


def monthly_profile(y: np.ndarray, periods: pd.PeriodIndex) -> tuple[np.ndarray, np.ndarray]:
    """Robust recurring month effects in detrended log levels, normalized to zero mean."""
    z = np.log1p(y)
    residual = (pd.Series(z) - pd.Series(z).rolling(13, center=True, min_periods=13).median()).to_numpy()
    months = periods.month.to_numpy()
    usable = np.isfinite(residual)
    if usable.sum() < 36 or any(not (usable & (months == m)).any() for m in range(1, 13)):
        raise ValueError("Insufficient monthly profile support")
    profile = np.array([np.median(residual[usable & (months == m)]) for m in range(1, 13)])
    profile -= profile.mean()
    result = np.maximum(np.expm1(z - profile[months - 1]), 0)
    result[y == 0] = 0
    return result, profile


def pattern_stability(y: np.ndarray, periods: pd.PeriodIndex) -> float:
    """Cosine similarity of detrended month effects in two disjoint halves.

    This diagnostic uses a centered trend within each eligible input vintage;
    it is a persistence check, not ground-truth validation.
    """
    z = np.log1p(y)
    residual = (pd.Series(z) - pd.Series(z).rolling(13, center=True, min_periods=13).median()).to_numpy()
    months = periods.month.to_numpy()
    halves = []
    for mask in (np.arange(len(y)) < len(y)//2, np.arange(len(y)) >= len(y)//2):
        valid = np.isfinite(residual) & mask
        if any(not (valid & (months == m)).any() for m in range(1, 13)):
            return -1.0
        a = np.array([np.median(residual[valid & (months == m)]) for m in range(1, 13)])
        halves.append(a-a.mean())
    denominator = float(np.linalg.norm(halves[0])*np.linalg.norm(halves[1]))
    return float(np.dot(*halves)/denominator) if denominator > 0 else -1.0


def refine_profile(y: np.ndarray, periods: pd.PeriodIndex, record: dict, exe: Path | None) -> dict:
    """Only trial a profile when the original selected model retains seasonality."""
    record = record.copy()
    if len(y) < MIN_MONTHS or np.count_nonzero(y) < 36 or record["method"] == "profile":
        return record
    chosen = record.get("candidates", {}).get(record["method"], {})
    if not {"remaining","revision"} <= chosen.keys():
        return record
    raw = seasonal_signal(y, periods.month.to_numpy())
    if chosen["remaining"] < .005 or chosen["remaining"] <= .8*raw:
        return record
    # Compare at identical vintage with the same criterion as first calibration.
    try:
        current, _ = fit(y, periods, record["method"], exe)
        earlier, _ = fit(y[:-12], periods[:-12], record["method"], exe)
        remain = seasonal_signal(current, periods.month.to_numpy())
        rev = float(np.median(np.abs(np.log1p(current[-24:-12]) - np.log1p(earlier[-12:]))))
        candidate, _ = monthly_profile(y, periods)
        truncated, _ = monthly_profile(y[:-12], periods[:-12])
        new_remaining = seasonal_signal(candidate, periods.month.to_numpy())
        new_rev = float(np.median(np.abs(np.log1p(candidate[-24:-12]) - np.log1p(truncated[-12:]))))
        similarity = pattern_stability(y, periods)
        score = new_remaining + .5*new_rev
        accepted = bool(similarity >= .5 and score < remain+.5*rev and new_remaining < .8*raw)
        candidate_record = {"score": score, "remaining": new_remaining, "revision": new_rev,
                            "pattern_cosine": similarity, "accepted": accepted, "warning": ""}
    except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
        candidate_record = {"error": str(exc)[:500], "accepted": False}
        accepted = False
    record["candidates"] = {**record.get("candidates", {}), "profile": candidate_record}
    if accepted:
        record["previous_method"] = record["method"]
        record["method"] = "profile"
        record["reason"] = "stable_residual_profile"
    return record


def fit(y: np.ndarray, periods: pd.PeriodIndex, method: str, exe: Path | None) -> tuple[np.ndarray, str]:
    """Refit only the chosen specification."""
    if method == "none":
        return y.copy(), ""
    if method == "profile":
        return monthly_profile(y, periods)[0], ""
    if method.startswith("stl"):
        # Robust fit on log1p counts; approximation preserves intermittent zeros.
        # Jump=2 reduces computational cost without changing the chosen span.
        res = STL(np.log1p(y), period=12, seasonal=int(method[3:]), robust=True,
                  seasonal_jump=2, trend_jump=2, low_pass_jump=2).fit()
        out = np.maximum(np.expm1(np.log1p(y) - res.seasonal), 0)
        out[y == 0] = 0
        return out, ""
    if exe is None:
        raise ValueError("This calibrated series needs the pinned X-13 executable")
    return x13_adjust(y, periods, method, exe)


def calibrate(y: np.ndarray, periods: pd.PeriodIndex, methods: tuple[str, ...],
              exe: Path | None) -> dict:
    """Compare residual seasonality and pseudo-vintage endpoint revisions."""
    t = time.perf_counter()
    if len(y) < MIN_MONTHS or np.count_nonzero(y) < 36:
        return {"method": "none", "reason": "short_or_sparse", "candidates": {},
                "elapsed_s": time.perf_counter() - t}
    raw = seasonal_signal(y, periods.month.to_numpy())
    # Practical threshold: recurring log-level RMS below 0.5% is not adjusted.
    if raw < .005:
        return {"method": "none", "reason": "weak_monthly_pattern", "raw_signal": raw,
                "candidates": {}, "elapsed_s": time.perf_counter() - t}
    candidates = {}
    for method in methods:
        try:
            full, note = fit(y, periods, method, exe)
            prior, _ = fit(y[:-12], periods[:-12], method, exe)
            remaining = seasonal_signal(full, periods.month.to_numpy())
            revision = float(np.median(np.abs(np.log1p(full[-24:-12]) - np.log1p(prior[-12:]))))
            # Compare two properties in log units; this is a documented selection
            # rule, not a test against unknown ground-truth adjusted data.
            score = remaining + 0.5 * revision
            candidates[method] = {"score": score, "remaining": remaining,
                                  "revision": revision, "warning": note}
        except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
            candidates[method] = {"error": str(exc)[:500]}
    valid = {k: v for k, v in candidates.items() if "score" in v}
    selected = min(valid, key=lambda k: valid[k]["score"]) if valid else "none"
    return {"method": selected, "reason": "score", "raw_signal": raw,
            "candidates": candidates, "elapsed_s": time.perf_counter() - t}


def adjust_series(y: np.ndarray, periods: pd.PeriodIndex, train_start: str,
                  model: dict | None, methods: tuple[str, ...], exe: Path | None,
                  profile_allowed=False, refine_model=False):
    """Fit only on eligible history, apply an explicitly labelled early donor."""
    y = np.asarray(y, dtype=float)
    if len(periods) == 0 or not (np.diff(periods.asi8) == 1).all():
        raise ValueError("Monthly series has missing or repeated dates")
    if not np.isfinite(y).all() or (y < 0).any():
        raise ValueError("Invalid levels in seasonal input")
    eligible = periods >= pd.Period(train_start, freq="M")
    if not eligible.any():
        raise ValueError("No eligible calibration history")
    obs = y[eligible]
    dates = periods[eligible]
    t = time.perf_counter()
    record = calibrate(obs, dates, methods, exe) if model is None else model.copy()
    if model is None:
        record["train_start"] = train_start
        record["calibration_cutoff"] = str(dates[-1])
    elif record.get("train_start") != train_start:
        raise ValueError("Calibration span changed: explicitly recalibrate")
    if profile_allowed and (model is None or refine_model):
        record = refine_profile(obs, dates, record, exe)
    method = record["method"]
    fitted, note = fit(obs, dates, method, exe)
    result = y.copy()
    result[eligible] = fitted
    # The imposed pre-observation history is never used to select the model.
    # Early eligible seasonal factors are the donor; preserve structural zeros.
    if (~eligible).any() and method != "none":
        delta = np.log1p(obs[:36]) - np.log1p(fitted[:36])
        donor = np.array([np.median(delta[dates.month[:36] == m]) for m in range(1, 13)])
        result[~eligible] = np.maximum(np.expm1(np.log1p(y[~eligible]) - donor[periods.month[~eligible] - 1]), 0)
        result[y == 0] = 0
    diag = {"method": method, "eligible_start": train_start, "raw_signal": seasonal_signal(obs, dates.month.to_numpy()),
            "adjusted_signal": seasonal_signal(result[eligible], dates.month.to_numpy()),
            "warning": note, "elapsed_s": time.perf_counter() - t}
    return result, record, diag


def read_registry(path: Path, exe: Path | None) -> dict:
    """Read an explicit model registry, rejecting changed engine or schema."""
    obj = json.loads(path.read_text(encoding="utf-8"))
    if obj.get("schema") != SCHEMA or obj.get("x13_sha256") != signature(exe):
        raise ValueError("Registry/engine mismatch; use the original engine or recalibrate")
    return obj
