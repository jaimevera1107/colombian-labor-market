<div align="center">

  # ICML

  **Colombian Labor Market Conditions Indicators**

  *Reconstruction, monthly update and validation of Colombian labor-market series.*

  [![Version](https://img.shields.io/badge/version-2.7.0-183153?style=flat-square)](CHANGELOG.md)
  ![Cutoff](https://img.shields.io/badge/cutoff-2026--09-536779?style=flat-square)
  ![Python](https://img.shields.io/badge/Python-3.11%2B-376994?style=flat-square)
  [![License](https://img.shields.io/badge/license-MIT-536779?style=flat-square)](LICENSE)
  ![Use](https://img.shields.io/badge/use-research-687687?style=flat-square)

  [**Two universes**](#what-the-two-universes-mean) · [**Quick start**](#quick-start) · [**Commands**](#commands) · [**Monthly update**](#monthly-update) · [**Scope and limits**](#scope-and-limits) · [**Documentation**](#documentation)

</div>

---

ICML assembles monthly series of **labor market, informality and employment by sector and formality** for **33 Colombian territories**, from **January 1993**, in two universes:

- **ICML (census):** coverage of the whole territory.
- **GEIH:** coverage of the population represented by the Gran Encuesta Integrada de Hogares.

The repository holds the code, the inputs, the frozen processing parameters, the tests and the delivery pipeline, so research results can be **rebuilt and verified** without any external file.

> [!IMPORTANT]
> **ICML results are research products and are not official DANE statistics.** This is version **2.7.0**, with a documented cutoff of **2026-09**.

## At a glance

| Dimension | Scope |
|:--|:--|
| **Period** | Monthly series from `1993-01` |
| **Territorial coverage** | 33 territories; national and departmental dashboards |
| **Universes** | Census and GEIH |
| **Content** | Labor market, informality and employment by sector |
| **Periodic inputs** | Two DANE annexes of the same month |
| **Quality** | 53 automatic checks when the sectoral formality panel is included |
| **Latest documented version** | `2.7.0` · cutoff `2026-09` |

## What the two universes mean

![Two population universes: survey coverage for GEIH and full territorial coverage for ICML](docs/images/icml-universes.svg)

| Use | GEIH universe (`geih`) | ICML census universe (`census`) |
|:--|:--|:--|
| **Population** | The population represented by the GEIH design and official expansion factors at each date. “National” means the published survey domain, not every resident. | The entire territory, using the adjusted CNPV 2018 population and projections as demographic anchors. ICML models the geographic complement not represented by GEIH. |
| **Territorial scale** | Observed domains where published, plus ICML reconstructions or estimates where no equivalent monthly annex cell exists. Survey coverage varies over time. | 33 territorial units (32 departments plus Bogotá D.C.), including areas outside the survey domains. It is not a second survey or a monthly census count. |
| **Cities** | GEIH domains and other urban signals identified in the outputs. | Where the delivery shares urban series across universes, those retain their GEIH domains. Do not sum them into a census national total. |
| **Department × sector formality** | ICML model estimates for the GEIH scope. | The same ICML method applied to whole-territory estimates. The training reference covers 23 territories; the remaining 10 are marked as extrapolated. This is separate from the 12 sector groups and the `SIN_MAPEO` residual. |

For the **September 2026 repo cutoff**, ICML uses the DANE GEIH 2018 framework
and the two releases below. The dates are publication dates, not reference
periods. For newer cuts consult DANE and use the two annexes for the same
closing month.

| Official reference | Publication | Source |
|:--|:--|:--|
| Monthly labor market, September 2026 | 30 Oct 2026 | [DANE bulletin](https://www.dane.gov.co/files/operaciones/GEIH/bol-GEIH-sep2026.pdf) · [Excel annex](https://www.dane.gov.co/files/operaciones/GEIH/anex-GEIH-sep2026.xlsx) |
| Informal employment, July–September 2026 | 13 Nov 2026 | [DANE bulletin](https://www.dane.gov.co/files/operaciones/GEIH/bol-GEIHEISS-jul-sep2026.pdf) · [Excel annex and SAS/Stata code](https://www.dane.gov.co/files/operaciones/GEIH/anex-GEIHEISS-jul-sep2026.xlsx) |
| GEIH survey design and variables | 2018 sampling framework | [DANE 2026 microdata and methodology](https://microdatos.dane.gov.co/index.php/catalog/900/study-description) |
| CNPV and demographic coverage | 2018 census base | [DANE population projections and backcasts](https://www.dane.gov.co/index.php/estadisticas-por-tema/demografia-y-poblacion/proyecciones-de-poblacion) · [ICML census bridge](docs/census/README.md) |

### What matches DANE, and by how much?

| September 2026 comparison | DANE | ICML output | How to read the difference |
|:--|--:|--:|:--|
| National GEIH unemployment rate | 8.0170% | 8.0170% | Direct monthly GEIH reference; the observed national labor rates match to below 0.0001 percentage points across the 304 comparable months in the annex. |
| National GEIH employment | 24,249,269 | 24,249,269 | Same reference, shown to the nearest person. Across the six comparable national labor counts, the largest absolute gap was under 0.05 person (less than 0.000003%). |
| National GEIH informal share, July–September | 54.51% | 54.30% | −0.21 pp. ICML estimates monthly values. Compare the ratio of summed informal and employed counts over the same three months, not the September rate alone. |
| GEIH manufacturing employment, September | 2,773,473 | 2,800,847 | +0.99%. ICML's national sum of territorial sector estimates is not a copy of the monthly annex. With mining and utilities grouped as published, the largest relative gap across the 13 published groups plus the residual was 1.71% in this snapshot. |
| Population, GEIH domain versus whole territory | 52,671,067 | 53,894,080 | +2.32% in the **ICML census** universe. This is a coverage difference, not a replication error. |

The **monthly departmental informal series, with or without a sector split,
are estimated by ICML**. The monthly annexes used here do not publish a
department-by-month counterpart. The DANE informal employment annex does
report some national and urban sector results on rolling quarters, not this
departmental panel. The sectoral formality model was trained using weighted
annual aggregates prepared from **2021–2025 GEIH microdata** for 23
territories. Reproducing monthly releases only needs the two annexes; the
microdata are neither bundled nor required for routine updates. See the
[formal/informal methodology](docs/production/SECTORAL_INFORMALITY.md)
and the [audit notes and sources](docs/production/DANE_COMPARISON.md).

## What the results look like

### National reconstruction

Monthly labor market and sectoral composition in Colombia, January 1993 to
September 2026 (ICML universe).

![Colombia: historical labor-market rates, levels, informality and sectoral composition](docs/images/national-labor-market.png)

### Departmental example: Antioquia

Monthly formal and informal employment rates by sector, with employment counts
at the September 2026 cutoff (ICML universe).

![Antioquia: formality and informality by sector](docs/images/antioquia-sectoral-formality.png)

### Forecast example

The four national rates in the ICML universe, using the September 2026
delivery as the origin and forecasting the next 12 months.

![Forecast Lab: national unemployment, employment, participation and informality rates](docs/images/national-forecast.png)

## Quick start

### 1. Clone and install

Git and Python 3.12 are required for the locked example below. Use a new,
empty directory for a clean test. The installer sets up a local `.venv`;
there is no need to activate it.

```powershell
git clone https://github.com/jaimevera1107/colombian-labor-market.git ICML
Set-Location ICML
.\install.bat --locked
.\icml.bat checksums --strict
.\.venv\Scripts\python.exe -m pytest -q
```

### 2. Build, audit and export the included September cutoff

```powershell
.\icml.bat status
.\icml.bat rebuild --through 2026-09 --yes
.\icml.bat verify
.\icml.bat report
.\icml.bat export --format both
```

Use `rebuild` for a fresh clone. For an existing verified September delivery
from before version 2.7, use `update --through 2026-09 --dry-run`, then
`update --through 2026-09` to promote the layout without rebuilding it.
For a new month, put both annexes in their input folders and preview with
`update --dry-run` before running `update`. Use `verify` on the new delivery
before exporting or forecasting.

### 3. Forecast and open the charts

```powershell
.\icml.bat forecast --dry-run
.\icml.bat forecast --horizon 12
.\icml.bat plots
```

Open the printed `index.html`. To generate only the forecast charts without
replacing the full gallery:

```powershell
.\icml.bat plots --only forecasts --output .\datos\3_salida\forecast_charts
```

On Linux or macOS use `./install.sh --locked`, `./icml.sh` in place of
`.\icml.bat`, and `.venv/bin/python -m pytest -q`. On any system you can
also use `python -m icml` from the installed environment. See [the testing
guide](TESTING.md) before rebuilding an existing base.

## Commands

| Goal | Command |
|:--|:--|
| Inputs, status and next step | `icml status` |
| Rebuild the whole history from scratch | `icml rebuild` |
| Rebuild through a given month | `icml rebuild --through 2026-07` |
| Update the published base with the processable months | `icml update` |
| Export CSV and Excel by universe | `icml export --format both` |
| Draw the latest delivery | `icml plots` |
| Run the delivery audits again | `icml verify` |
| Statistical diagnostics of the newest month (z-scores, YoY, revisions) | `icml report` |
| Run Forecast Lab separately from updates | `icml forecast` |
| Verify the checkout against `SHA256SUMS` | `icml checksums` |
| Show what a command would do | `icml <command> --dry-run` |
| Options of a command | `icml <command> --help` |

When an operation would replace the published base, `rebuild` asks for confirmation; `--yes` skips the question (required when there is no terminal, as in CI). `update` never asks.

### Forecast on demand

`icml forecast` uses the built-in Forecast Lab engine. Holt-Winters is one of
its models. Forecasts are saved separately from the historical data:
`icml rebuild` and `icml update` never run them.

```powershell
.\icml.bat forecast --horizon 12
.\icml.bat plots --only forecasts
```

For a later observed delivery, use `icml plots --only forecasts --forecast-origin
<earlier-delivery>` to compare the saved forecast with realized outcomes. Compare
the same universe, territory, rate and horizon. A forecast is not an official
observation. The [Forecast Lab guide](docs/production/FORECAST.md) describes
model selection, interval calibration, reconciliation and output files.

### Export tables

`icml export` writes CSV and Excel tables in a separate, run-specific directory.
Use `--universe icml` or `--universe geih` for one universe, and `--format csv`
or `--format xlsx` for one format. See the [delivery and export guide](docs/production/EXPORTS.md).

### Rebuild versus update

| | Rebuild: `rebuild` | Update: `update` |
|:--|:--|:--|
| **Use** | First build, restart, or a methodological change | Add processable months to an existing base |
| **History** | Recomputes the period from 1993 | Keeps the years anchored by the departmental annex frozen (through 2025) |
| **Prerequisite** | The inputs of the period | A previously published base |
| **Control** | Confirmation, audit and a new delivery | Audit of the delivery; never goes back to an earlier cutoff |

A full rebuild takes **10 to 15 minutes**. When a cutoff earlier than the current one is requested, the program prepares a working copy without modifying the original inputs in `datos/`.

## Monthly update

The routine uses **two official DANE Excel files of the same month**:

| Input | Source | Location in the project |
|:--|:--|:--|
| Labor market (GEIH) | Labor-market annexes | `datos/1_ingesta/geih_mercado_laboral/` |
| Informality and social security | GEIH informality annexes | `datos/1_ingesta/geih_informalidad/` |

**Procedure:**

1. Download both annexes of the **same month**. The informality annex may be published after the labor-market one; without both, that month is not computed.
2. Place each file in its folder. Renaming is not required: the month is read inside the workbook. Keep the annexes of earlier periods.
3. Check the inputs with `icml status` and, if the month is supported by the model, run `icml update`.
4. Review the audit result (`PASS` or the detail of the failures) and the monthly diagnostics (`MONTHLY_REPORT.md` next to the delivery: which series moved beyond their usual range, year-over-year changes, revisions against the previous delivery). They can be repeated with `icml verify` and `icml report`. Add `--verbose` to see the solver warnings during a run.
5. Optionally run `icml plots` and keep the folders of the full delivery, the simple files and the figures.

```powershell
.\icml status
.\icml update --dry-run
.\icml update
.\icml plots
```

> [!NOTE]
> **Months after August 2026.** The frozen parameters (census bridge, informality priors, national sectoral composition) are frozen through `2026-08`. For a later month they are carried forward with explicit rules and the products say so (`prior_provenance`, `source_status`); see [EXTENSION_BEYOND_FROZEN_CUTOFF.md](docs/production/EXTENSION_BEYOND_FROZEN_CUTOFF.md). September 2026 is included and exercises this path. Run `icml update --dry-run` first and review the manifest.

### Figures

```bash
icml plots
icml plots --only national,comparatives --universe census
icml plots --departments 05,11
icml plots --only sectoral-informality --departments 05,11
```

A `<delivery>_plots/` folder is created with national, departmental, comparative and sectoral informality figures (when available); `index.html` browses them. **Drawing never changes a number.** See [PLOTS.md](docs/production/PLOTS.md).

## Scope and limits

Monthly deliveries also include the
[departmental sectoral formality panel](docs/production/SECTORAL_INFORMALITY.md):
33 territories since January 1993, 12 sector groups plus a residual, with a
frozen model and no additional monthly input.

The validity of the series depends on the universe, the historical coverage and the documented methodological decisions. In particular:

- **Representativeness differences:** in the GEIH universe the rates of nine territories stay empty between 2001 and 2013 (Arauca, Casanare, Putumayo, San Andrés, Amazonas, Guainía, Guaviare, Vaupés and Vichada) because the survey did not represent them then. **They are not accidental gaps.**
- **Months after `2026-08`:** processed with frozen parameters carried forward and tagged; no re-estimation of the informality priors or the census bridge.
- **The reference vintage depends on the machine:** the frozen products reproduce byte for byte on the platform they were frozen on (recorded in `datos/2_procesamiento/productos_congelados/REFERENCE_PLATFORM.json`). Tree models (XGBoost) are not bit-reproducible across operating systems, so on another platform the comparison accepts a small, bounded difference in the modelled territories and `rebuild`/`update` report it. To make a new machine the strict reference, recompute and run `tools/refreeze_reference.py` (see [REFERENCE_VINTAGE.md](docs/production/REFERENCE_VINTAGE.md)).
- **A new annual departmental annex:** the anchored year comes from the configured file (`geih_departamentos_2025.xlsx`). Adding a new annex is **not** a matter of copying it: the configuration has to change and a total recalculation has to run.
- **Methodological changes:** changes that touch closed years need a new version, a changelog entry and a controlled total recalculation.

Advanced total recalculation after a methodological change:

```bash
icml recalc --root . --mode total --confirm-total
```

### Reproducibility rules

- Never edit or delete files under `datos/1_ingesta/` or `datos/2_procesamiento/`.
- Never delete historical deliveries from `datos/3_salida/`: the latest one is the reference of the next recalculation.
- Never run two recalculations at the same time.
- Never modify `configs/` without assessing the effect on the historical reconstruction.

### Frequent messages

<details>
<summary><strong>Usual messages and what to do</strong></summary>

| Message or situation | Explanation / action |
|:--|:--|
| Rebuild asks for confirmation | A base is already published. Use `update` to add a month, or confirm (`--yes`) to rebuild. |
| There is no published base to update | Run `rebuild` first. |
| Both annexes of the month are not available | Add the missing annex before processing. |
| The annexes reach past `2026-08` | They are processed; the frozen parameters are carried forward and the products say so. |
| "Already up to date" | No new processable months. |
| `BLOCKED: An existing input was modified` | If it is an intentional DANE correction, see `icml recalc --root . --accept-modified`. |
| The file name and the month inside the workbook disagree | Fix the name or use the file of the right month. |
| Two files declare the same month | Keep only the valid annex. |

Excel lock files (`~$` prefix) are ignored. `icml recalc` and `icml delivery` remain available for advanced administration.

</details>

## Repository layout

```text
.
├── README.md, TESTING.md, CHANGELOG.md, LICENSE
├── install.sh / install.bat        # create .venv and install from PyPI (--locked pins versions)
├── icml.sh / icml.bat              # run icml without activating .venv
├── pyproject.toml                  # package metadata and dependency ranges
├── requirements/                   # locked environment of the reference vintage (optional, --locked)
├── SHA256SUMS                      # hash of every versioned file (icml checksums)
├── configs/                        # stage configurations of the reference vintage (rc1) and the golden catalog
├── src/icml/                       # the package (see docs/production/ARCHITECTURE.md)
├── tests/                          # unit and regression tests
├── tools/                          # maintainer scripts (vintage root, census anchor extractor)
├── docs/                           # methodology and operations
└── datos/
    ├── 1_ingesta/                  # DANE annexes and original workbooks (never edited)
    ├── 2_procesamiento/            # prepared sources, frozen parameters and products, published base
    └── 3_salida/                   # deliveries, simple files and figures (generated locally)
```

The repository ships the source code, the tests, the documentation, the input annexes and the frozen parameters (about **100 MB**, no Git LFS). Deliveries, figures and the published base are generated locally by `icml rebuild`. The folder names under `datos/` are deliberately unchanged: hundreds of versioned manifests and catalogs record those paths and the integrity checks depend on them.

To check the integrity of a downloaded copy:

```bash
sha256sum -c SHA256SUMS      # Linux / macOS
icml checksums               # any system with Python
```

The standard installer does not include `torch`; three tests of the informality MLP experiment need it: `pip install -e ".[ml]"`.

## Publishing and backups

Every delivery is a reproducible version of the results. Before committing, refresh the hash listing and run the integrity check:

```bash
icml checksums --write
git add -A
git commit -m "Delivery YYYY-MM"
git push
```

See [PUBLISHING.md](docs/production/PUBLISHING.md) for the first push and the organization of the deliveries.

## Documentation

| Document | Content |
|:--|:--|
| [TESTING.md](TESTING.md) | Guided exercise: rebuild through July, update with August, draw and publish |
| [Processing framework](docs/PROCESSING_FRAMEWORK.md) | Rules, gates and operation of the processing |
| [Technical index](docs/README.md) | Navigation of the project documentation |
| [Architecture](docs/production/ARCHITECTURE.md) | Package layout, command groups and data flow |
| [Monthly update](docs/production/MONTHLY_UPDATE.md) | Operational guide of the monthly cycle |
| [Labor reconstruction](docs/production/LABOR_RECONSTRUCTION.md) | PET, population and 1993–2000 components |
| [Reference vintage](docs/production/REFERENCE_VINTAGE.md) | What is frozen, the platform it depends on, and how to refreeze |
| [Changelog](CHANGELOG.md) | Version history |

---

<div align="center">

**ICML 2.0** · Research project on the Colombian labor market

**Author:** Jaime A. Vera-Jaramillo · **License:** [MIT](LICENSE)

</div>

### Seasonal adjustment

Bogotá's sectoral composition from 2025 onward is anchored to GEIH rolling-quarter observations (monthly estimates, not official monthly department data). See [methodology](docs/production/BOGOTA_SECTORAL_ANCHOR.md). Existing installations must run one full rebuild before incremental updates.

On-demand seasonal companions: `icml seasonal --method auto`. See [methodology and commands](docs/production/SEASONAL_ADJUSTMENT.md).
