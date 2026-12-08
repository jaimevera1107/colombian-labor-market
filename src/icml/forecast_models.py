"""Deterministic point models from ICML Forecast Lab (v0.8.0).

These functions retain the algorithms in the Forecast Lab model registry.
The operational runner in this repository controls model choice and output.
"""

import warnings

import numpy as np


def _predict_arima(
    name: str,
    y: np.ndarray,
    horizon: int
) -> np.ndarray:

    from statsmodels.tsa.arima.model import ARIMA
    from statsmodels.tools.sm_exceptions import ConvergenceWarning

    y = np.asarray(y, dtype=np.float64)

    if not np.all(np.isfinite(y)):
        raise ValueError('ARIMA requires finite observations')

    # Numerical standardization
    location = float(np.mean(y))
    scale = float(np.std(y))

    if scale <= 1e-12:
        raise ValueError('Constant or near-constant series')

    z = (y - location) / scale

    seasonal = (
        (0, 1, 1, 12)
        if name == 'sarima'
        else (0, 0, 0, 0)
    )

    diagnostics = []

    # Deterministic optimizer fallback
    for optimizer in ('lbfgs', 'powell'):

        try:

            model = ARIMA(
                z,
                order=(1, 1, 1),
                seasonal_order=seasonal,
                trend='n',
                enforce_stationarity=True,
                enforce_invertibility=True
            )

            with warnings.catch_warnings(record=True) as captured:

                warnings.simplefilter(
                    'always',
                    ConvergenceWarning
                )

                fit = model.fit(
                    method='statespace',
                    method_kwargs={
                        'method': optimizer,
                        'maxiter': 300,
                        'disp': False
                    }
                )

            retvals = fit.mle_retvals

            if not retvals.get('converged', False):

                diagnostics.append(
                    f'{optimizer}: {retvals}'
                )

                continue

            if not np.isfinite(fit.llf):

                diagnostics.append(
                    f'{optimizer}: non-finite likelihood'
                )

                continue

            if not np.all(np.isfinite(fit.params)):

                diagnostics.append(
                    f'{optimizer}: non-finite parameters'
                )

                continue

            forecast_z = np.asarray(
                fit.forecast(horizon),
                dtype=np.float64
            )

            # Return to original scale
            forecast = location + scale * forecast_z

            if not np.all(np.isfinite(forecast)):

                diagnostics.append(
                    f'{optimizer}: non-finite forecasts'
                )

                continue

            if optimizer != 'lbfgs':
                warnings.warn(
                    f'{name.upper()} converged using {optimizer}',
                    RuntimeWarning
                )

            for warning in captured:
                if not issubclass(
                    warning.category, ConvergenceWarning
                ):
                    warnings.warn(
                        warning.message,
                        warning.category
                    )

            return forecast

        except (
            ValueError,
            RuntimeError,
            FloatingPointError,
            np.linalg.LinAlgError
        ) as exc:

            diagnostics.append(
                f'{optimizer}: {type(exc).__name__}: {exc}'
            )

    raise RuntimeError(
        f'{name.upper()} failed with all optimizers: '
        + ' | '.join(diagnostics)
    )


def predict(
    name: str,
    y: np.ndarray,
    horizon: int
) -> np.ndarray:

    if name == 'naive':
        return np.repeat(y[-1], horizon)

    if name == 'seasonal_naive':
        return np.resize(y[-12:], horizon)

    if name == 'drift':
        return (
            y[-1]
            + np.arange(1, horizon + 1)
            * (y[-1] - y[0]) / (len(y) - 1)
        )

    if name == 'seasonal_drift':
        return (
            np.resize(y[-12:], horizon)
            + (np.arange(horizon) // 12 + 1)
            * np.mean(y[-12:] - y[-24:-12])
        )

    if name == 'icml_hw':

        from statsmodels.tsa.holtwinters import ExponentialSmoothing

        y = y[-120:]

        if np.allclose(y, y[0]):
            raise ValueError(
                'Constant series: legacy model skips'
            )

        fit = ExponentialSmoothing(
            y,
            trend='add',
            seasonal='add',
            seasonal_periods=12,
            damped_trend=True
        ).fit(optimized=True)

        if not fit.mle_retvals.success:
            raise RuntimeError(
                'Optimizer did not converge'
            )

        return np.asarray(fit.forecast(horizon))

    if name == 'ets':

        from statsmodels.tsa.exponential_smoothing.ets import ETSModel

        fit = ETSModel(
            y,
            error='add',
            trend='add',
            seasonal='add',
            seasonal_periods=12,
            damped_trend=True
        ).fit(disp=False)

        if not fit.mle_retvals.get('converged', False):
            raise RuntimeError('ETS did not converge')

        return np.asarray(fit.forecast(horizon))

    if name == 'theta':

        from statsmodels.tsa.forecasting.theta import ThetaModel

        fit = ThetaModel(
            y,
            period=12,
            deseasonalize=True,
            method='additive'
        ).fit()

        return np.asarray(fit.forecast(horizon))

    if name in ('arima', 'sarima'):
        return _predict_arima(name, y, horizon)

    raise ValueError(f'Unknown forecast model: {name}')


MODELS = (
    'naive',
    'seasonal_naive',
    'drift',
    'seasonal_drift',
    'icml_hw',
    'ets',
    'theta',
    'arima',
    'sarima',
)
