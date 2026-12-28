# Bogotá sectoral composition: rolling-window anchor (production)

Starting January 2025, ICML incorporates Bogotá D.C.'s branch composition from the
existing GEIH labor-market monthly annex, sheet **Ocupados 23 Ciudades_rama_Trim**.
No additional annex or microdata is needed. This corrects the break between the
independent annual reference ending in 2024 and the extrapolated H16 profile.
The relationship is a city-composition proxy for the district, not an official
monthly departmental branch estimate.

* All 15 existing H16 branches (including NO_INFO) are retained. The source
  transportation and food/accommodation rows are mapped by their labels.
* Every official observation is a three-month moving average. The method fits
  jointly the monthly nonnegative shares to the rolling composition, weighted
  by represented employment. A fixed smoothness penalty (0.04) regularizes
  the underidentified monthly path. Monthly employment and national branch
  capacities constrain the Bogotá shares.
* Reconcile the other 32 territories with biproportional balancing. All original
  monthly departmental employment and national full-universe branch margins
  are preserved, as are represented departmental employment totals.
  Represented national branch proxies may change, and are recalculated.
* The original archived H16 research bundle is immutable. The correction acts
  on the recalculated production inputs after the frozen-year graft and before
  the H9/H16 formal/informal split and delivery. It changes neither labor totals
  nor H9 aggregates. It is not a new official DANE data product.
* The first migration requires an explicit full rebuild (`icml rebuild --through
  YYYY-MM`). Thereafter ordinary `icml update` retains frozen years and fits only
  the open part, using fixed prior months at the boundary of rolling windows.
* `BOGOTA_ANCHOR_AUDIT.json` and `BOGOTA_WINDOWS_AUDIT.csv` document the input
  SHA-256, rolling share error and closure. The labels record the methodology.
  Recalibrate the seasonal model registry after this structural input correction.

The national H16 monthly margins remain the previous ICML estimates; no claim is
made that each of the other territories' new sector levels is independently
observed. The remaining redistribution is a consequence of the national closure.
