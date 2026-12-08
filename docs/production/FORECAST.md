# ICML Forecast Lab

Run this command **after** updating and verifying a delivery. Updating or
rebuilding a delivery does not run forecasts. The standard installation of
ICML includes the models the command needs; no separate checkout is required.

    icml forecast --dry-run
    icml forecast --horizon 12
    icml forecast --models icml_hw --horizon 12 --output my_hw_forecast

The default panel covers national and departmental labor and informality
rates in both the census and GEIH universes, plus employment and
unemployment levels and the national labor-force level. It does not forecast
the new sector-by-department formality series.

Forecast Lab compares seasonal naive, naive, drift, seasonal drift and
additive damped Holt-Winters. The default fit uses up to ten years of
consecutive monthly history. Each candidate is scored against the same one or
two most recent disjoint holdout blocks, with up to six months in each block.
The successful model with the lowest mean absolute error is refitted to the
available history. Missing coverage is not treated as zero. Select only
Holt-Winters with --models icml_hw or add statistical candidates with
--extra-models ets theta arima sarima. These additional models can take
substantially longer than the default set.

The output directory is a sibling named <delivery>_forecasts by default.
Use --output for other runs, or --force to replace a compatible forecast
export for the same delivery. The delivery itself is not modified.

| File | Contents |
|---|---|
| forecasts.csv | One selected model per series, with origin, target month and point forecast |
| model_scores.csv | Paired validation scores and fit diagnostics by candidate |
| skipped_series.csv | Series that could not be fitted, with the reason |
| FORECAST_SUMMARY.json | Origin delivery digest, candidates, horizon and selection settings |

Run icml plots --only forecasts to chart the selected model. To score realized
months, pass the earlier delivery with --forecast-origin. The figures can
also read older archived forecast files.

## Optional audits

- --audit-intervals adds 80% and 95% intervals using up to 24 earlier
  calibration origins per series. Calibration excludes the model-selection
  blocks and uses a separate absolute-error order statistic per horizon.
  If fewer than 19 errors are available, the interval is omitted. This is
  retrospective calibration, not a guarantee of future coverage. It is
  slower than the standard point-forecast run.
- --reconcile writes coherent_forecasts.csv and coherence_diagnostics.csv as
  separate artifacts. It compares direct rates, structural rates and
  constrained least-squares rates. Census aggregation is bottom-up only if
  the historical 33-territory closure check passes. GEIH is not forced to
  add up to a national estimate. Direct forecast intervals do not transfer
  to the reconciled forecasts.
- The compatibility route for existing independent Forecast Lab installations
  is explicit: pass --lab-python and, for a source checkout, --lab-source.
  Some optional pooled models are available only in that installation.
  Neither option is needed to run the ICML forecasting command.

Point forecasts and intervals are model outputs, not official DANE
observations. The model registry, rate coherence procedures and finite-sample
radius are adapted from the ICML Forecast Lab v0.8.0 project archive
(icml-forecast-v0.8.0-preview.zip, SHA-256
deb230a0fef77623c6d47d9fa1ad8947e8956c6f3b8013341435c2f1f06f39f7).
