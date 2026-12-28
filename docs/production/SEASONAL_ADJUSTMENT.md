# Seasonal adjustment

ICML seasonal outputs are independent research estimates, not DANE seasonal
adjustments. Original deliveries remain immutable. The operation runs on demand
and never changes the monthly update, forecasts, or current pointer.

## Commands

First calibration (all available series in both universes):

    icml seasonal --method auto --format both

To include X-13 X-11 and SEATS candidates, download the official ASCII executable
from https://www.census.gov/data/software/x13as.X-13ARIMA-SEATS.html, and provide
its path:

    icml seasonal --method auto --x13 C:\tools\x13as_ascii.exe --format both

A separate destination is mandatory if rerunning a delivery. Use the preceding
calibration registry after the ordinary monthly update:

    icml seasonal --registry <earlier-seasonal-folder>/MODELS.json --x13 C:\tools\x13as_ascii.exe

(If no binary was used in the initial calibration, omit --x13 on refit.)
Use --folder for an explicit input delivery, --output for a new destination,
--workers to set concurrency, and --universe geih or census for a single universe.
The default format is CSV; both adds Excel with a streaming writer and row/header read-back. Alternatively export the verified CSVs to a separate Excel companion without refitting. Nothing is overwritten.

    icml seasonal --verify <seasonal-folder>
    icml seasonal --plot <seasonal-folder>
    icml seasonal --compare <previous-seasonal-folder> <current-seasonal-folder>
    icml seasonal --export-xlsx <seasonal-folder>


## Methodology

This first specification compares no adjustment, robust STL with seasonal
windows of 7 and 13, and, with the optional pinned executable, fixed log
airline ARIMA (0,1,1)(0,1,1) with X-11 and SEATS. X-13 is invoked directly:
the pandas/statsmodels wrapper inserts X-11 output specifications and runs
automatic ARIMA identification by default. X-13 is currently restricted
to positive series; STL log1p handles nonnegative series and retains zero
months. The model candidates are explicit, not an unrestricted automatic
ARIMA search. A guarded robust monthly profile is additionally considered only
for economic-sector level series whose first selected specification retains
seasonality. Its two disjoint eligible-history halves must show similar month
effects (cosine >= 0.5), and it must improve the same residual/revision score.
The unclassified NO_INFO/SIN_MAPEO category is not subjected to this refinement.
Accepted profiles are registered as a fixed method and refit without another
selection. For a legacy registry, trial the profile refinement only on its
original calibration run with --refine-models; ordinary monthly refits never
repeat it. No calendar effect or outlier is automatically removed;
calendar and pandemic intervention specifications require separate empirical
validation. Robust filtering is intended to reduce outlier influence on
the seasonal component, not subtract real events.

Selection uses robust month-of-year variation of log levels after a centered
13-month median detrend, plus half the median endpoint revision (log units)
for the 12-month common tail of a truncation exercise. This is a transparent
heuristic, not ground-truth model accuracy or a historical vintage backtest.
Weak recurring patterns (RMS < .005) and insufficient support are left
unadjusted. Model errors are recorded. The original full support is retained;
the earlier synthetic/backcast history is excluded from selection. Eligible
starts are 2001 for labor levels, 2015 for fine sectors, 2021 for sectoral
formality; those periods themselves include modeled ICML data. Prior months
use the earliest 36 eligible monthly factors as a donor (or no adjustment).
Monthly updates reuse the recorded specification, re-estimating its
coefficients/filters without repeating model selection; changed engine,
missing keys or failed refits stop rather than silently switching models.

Department and city employment are split into formal and informal levels
where appropriate, unemployment and inactivity are adjusted separately,
then labor force and working-age population and all ratios are recomputed.
Population projections stay fixed; if necessary, adjusted working-age
components are proportionately capped to population. Fine branch levels (15 original branches including NO_INFO) and 13
formal/informal groups obey two reconciliation policies. The original direct
policy (direct-v1) proportionately reconciles fine-sector levels to department
employment and uses a common log-odds shift of informal probabilities to close
department status totals. Its weakness is that a directly adjusted fine-sector
total can reintroduce month effects into independently adjusted status levels.

New calibrations use hybrid-v2. Its indirect alternative independently scales
the adjusted formal and informal components across the 13 groups to the status
totals of each department; no zero-support group is allocated employment. The
fine branches within each group retain their relative direct adjusted shares.
Both endpoints obey the same department and bridge identities. The final policy
is their convex combination: direct through January 2021, then a linear
24-month transition to the indirect endpoint in January 2023. Thus the modeled
pre-2021 formality history does not determine the fine branch totals. The weight
is explicit on each affected row and fixed by calendar, not chosen month by
month. An older registry without policy uses the original direct policy;
--reconciliation hybrid-v2 explicitly migrates to a new seasonal companion,
and subsequent refits reuse that policy. An explicit direct-v1 remains
available as a comparator. Audit the summed fine branches against the
corresponding formality group for each department and month, not only totals.
National census and represented GEIH totals are indirect sums, as are
national branches. The separate published GEIH national labor reference is
adjusted directly and is not forced to equal the represented territories.
Cities are nonadditive.

Raw and seasonally adjusted columns are in the same companion tables,
with _sa identifying the latter. Undefined zero-denominator rates remain
blank. Outputs include MODELS.json (versioned choices and candidate scores),
FIT_DIAGNOSTICS.csv and FINAL_DIAGNOSTICS.csv (including residual seasonality
after reconciliation), and RECONCILIATION_DIAGNOSTICS.csv (flags introduced, resolved or persistent in primary levels), RATE_DIAGNOSTICS.csv (RMS in percentage points; complementary rates counted once), and SEASONAL_MANIFEST.json with checksums, coverage
and maximum closure errors. PASS_IDENTITIES means accounting closure, not
that every series has passed a statistical seasonality test. Residual flags
are review items; historical values can revise with each refit. An official
published DANE adjusted series can be a benchmark, not a reconciliation
constraint. Save successive companions to study vintage revisions.


## September 2026 benchmark, same-vintage method study

The first calibration compared residual month effects and pseudo-vintage
endpoint revisions across 3,237 level series. A direct closure introduced
216 additional formal/informal level flags (22 before closure, 238 after).
A comparison of constant and eligibility-aware hybrid weights, and additive
weighted projections, retained the 2021–2023 transition policy. It reduces
the original 831 full-panel residual diagnostics to 439, keeping all seven
labor tables byte-identical and preserving the 15-to-13 bridge. Fine-sector
diagnostics go from 75 to 76 including national tables; coarse formality
diagnostics decrease from 744 to 351. In a pseudo-vintage truncation at
September 2025, the fine-sector median absolute log revision (x100) is
0.85 direct vs 0.90 hybrid, while the status revisions decrease; informal
rates have median revision 0.183 pp direct vs 0.164 pp hybrid. This experiment
uses the same full-vintage chosen models, not real-time archived data.
A targeted robust profile comparison accepted eight of 30 flagged economic
level series (four distinct Bogotá series, both universes), further reducing
the original diagnostic count to 429. No separate adjustment of calculated
rates was performed; rates are derived and their residual magnitude is
reported in pp. Neither closure nor fewer heuristic alerts guarantees absence
of meaningful seasonality. The remainder, including unclassified employment,
is explicitly reviewable. The official DANE national reference comparison is
unchanged (same national labor output).

Final frozen refit: 429 flags among 8,075 diagnostics, 207 distinct flagged rate families (including shares), seven above one pp RMS. The 15 CSV files and registry repeated byte-for-byte. The refined pseudo-vintage rate median revision is 0.165 pp, still below the direct 0.183 pp. The remaining diagnostics are not suppressed or reclassified as passed.
