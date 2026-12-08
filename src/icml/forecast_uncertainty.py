"""Forecast Lab v0.8.0 finite-sample residual calibration."""

import numpy as np

LEVELS = (80, 95)


def radius(errors, level):
    """Finite-sample split-conformal order statistic (no interpolation)."""
    a = np.sort(np.abs(np.asarray(errors, dtype=float)))
    if not np.isfinite(a).all() or level not in LEVELS:
        raise ValueError('Invalid calibration errors or level')
    k = int(np.ceil((len(a)+1)*level/100))
    return float(a[k-1]) if 0 < k <= len(a) else np.nan
