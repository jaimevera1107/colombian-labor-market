# ICML delivery and exports

An audited run stays in its timestamped folder under `datos/3_salida/`.
`MANIFEST.json` records the cutoff, the source annexes and the checksums of the
full delivery. That folder is the source of record. Earlier runs stay intact.

| Location | Use |
| --- | --- |
| `<delivery>/universe_census/` | Full ICML estimates, covering the whole territory |
| `<delivery>/universe_geih/` | Full series for the population represented by GEIH |
| `<delivery>/sectoral_informality/` | Full departmental sectoral formality panel for both universes |
| `<delivery>_simple/` | Short-column CSV and Excel files created by a normal update |
| `<delivery>_tables/` | On-demand export, with predictable filenames inside a run-specific folder |
| `<delivery>_plots/` | Charts and a browsable index |
| `<delivery>_forecasts/` | On-demand Forecast Lab results |

Use `icml export` to select one universe or one file format without rebuilding
the underlying estimates:

```powershell
.\icml.bat export --format both
.\icml.bat export --universe icml --format xlsx --output .\datos\3_salida\icml_excel
.\icml.bat export --universe geih --format csv --output .\datos\3_salida\geih_csv
```

`--universe icml` is an alias for `census`. The folder names stay
`universe_census` and `universe_geih` for compatibility. The command verifies the
source, writes to a new directory and refuses to overwrite an existing one.
`EXPORT_MANIFEST.json` lists the source run, cutoff, tables and their file formats.
The same table in CSV and Excel is **one dataset**, not two observations.

The original 16 tables keep their short-column schemas and their existing
timestamped names in `_simple`. The promoted panel adds one table per universe
under `sectoral_informality/`, with formal and informal counts and rates,
`SIN_MAPEO` and flags for backcasting, extrapolation and provisional periods.
The readable names and stable filenames are in the on-demand export. Excel
preserves dates as dates and codes as text; use a text type for codes when
importing CSV into another tool.

For a dashboard folder import, select **one delivery, one format and the intended
universes/tables**. Do not point a recursive import at multiple runs or ingest
both copies of the same table. Existing OLO loaders should keep their current
table selection until the new sectoral table is explicitly added to their model.

These are maintained ICML estimates. A change in publication status does not make
an estimate an official DANE observation.
