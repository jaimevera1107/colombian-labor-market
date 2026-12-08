"""Simple files: only the columns of each thing, no traceability.

They are cut from the full delivery, so both sets come from exactly the same
data and universes. Headers are short names (``Date``, ``Year``, ``Month``,
``Department``, ``Code``, ``Employed`` ...), with only selected indicators and interpretation flags.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from icml.delivery.builder import _numbers, _ratio, _write_xlsx, read_text_table
from icml.domain.territories import load_territories

#: Identifiers and interpretation flags excluded from numeric conversion.
TEXT = frozenset({"Department", "City", "Code", "Sector", "Status", "Backcast", "ExtrapolatedTerritory", "Provisional"})

#: Columns written as real dates in Excel.
DATES = frozenset({"Date"})

LABOR_COUNTS = (
    ("Employed", "employed"),
    ("Unemployed", "unemployed"),
    ("Inactive", "inactive"),
    ("LaborForce", "labor_force"),
    ("WorkingAge", "working_age"),
    ("Population", "population"),
)
LABOR_RATES = (
    ("UnemploymentRate", "unemployment_rate"),
    ("EmploymentRate", "employment_rate"),
    ("ParticipationRate", "participation_rate"),
)
INFORMALITY = (
    ("Population", "population"),
    ("WorkingAge", "working_age"),
    ("LaborForce", "labor_force"),
    ("Employed", "employed"),
    ("Unemployed", "unemployed"),
    ("Inactive", "inactive"),
    ("Informal", "informal"),
    ("Formal", "formal"),
    ("InformalityRate", "informality_rate"),
)
INFORMALITY_CITIES = (
    ("Employed", "employed_frozen"),
    ("Informal", "informal_estimated"),
    ("Formal", "formal_estimated"),
    ("InformalityRate", "informality_rate"),
)
SECTOR_DEPARTMENTS = (("Sector", "sector_code"), ("Employed", "employed_sector"), ("Share", "sector_share"))
SECTOR_NATIONAL = (("Sector", "sector_code"), ("Employed", "occupied"), ("Share", "share"))


def _department_names() -> dict[str, str]:
    return {f"{t.dane_code:02d}": t.name for t in load_territories()}


def _with_rates(frame: pd.DataFrame) -> pd.DataFrame:
    """Add the rates a labor table lacks, with the same identities as the rest."""
    out = frame.copy()
    labor_force = _numbers(out["labor_force"])
    working_age = _numbers(out["working_age"])
    if "unemployment_rate" not in out.columns:
        out["unemployment_rate"] = _ratio(_numbers(out["unemployed"]), labor_force)
        out["employment_rate"] = _ratio(_numbers(out["employed"]), working_age)
        out["participation_rate"] = _ratio(labor_force, working_age)
    return out


def _columns(source: pd.DataFrame, pairs: tuple[tuple[str, str], ...]) -> dict[str, pd.Series]:
    return {new: source[old] for new, old in pairs}


def simple_frame(domain: str, level: str, source: pd.DataFrame) -> pd.DataFrame:
    """Project a full delivered table onto its simple columns.

    Parameters
    ----------
    domain : str
        ``laboral``, ``informalidad`` or ``sectorial``.
    level : str
        ``nacional``, ``ciudades`` or ``departamentos``.
    source : pandas.DataFrame
        The delivered table, read as text.
    """
    period = source["period"]
    data: dict[str, pd.Series] = {
        "Date": period + "-01",  # first day of the month, ISO date
        "Year": period.str[:4],
        "Month": period.str[5:7].astype(int).astype(str),
    }
    if level == "departments":
        codes = source["dep_code"].astype(str).str.zfill(2)
        names = _department_names()
        data["Department"] = codes.map(names)
        data["Code"] = codes
    elif level == "cities":
        data["City"] = source["city_name"]
        data["Code"] = source["city_code"].astype(str).str.zfill(2)
    if domain == "labor":
        source = _with_rates(source)
        data |= _columns(source, LABOR_COUNTS + LABOR_RATES)
    elif domain == "informality":
        data |= _columns(source, INFORMALITY_CITIES if level == "cities" else INFORMALITY)
    elif domain == "sectoral":
        data |= _columns(source, SECTOR_DEPARTMENTS if level == "departments" else SECTOR_NATIONAL)
    elif domain == "sectoral_informality" and level == "departments":
        data |= _columns(source, (
            ("Sector", "sector_code"), ("Employed", "employed"), ("Informal", "informal"),
            ("Formal", "formal"), ("InformalityRate", "informality_rate"),
            ("FormalityRate", "formality_rate"), ("Backcast", "retropolated"),
            ("ExtrapolatedTerritory", "extrapolated_territory"), ("Provisional", "provisional"),
            ("Status", "status"),
        ))
        for name in ("Backcast", "ExtrapolatedTerritory", "Provisional"):
            data[name] = data[name].map({"True": True, "False": False})
            if data[name].isna().any():
                raise ValueError(f"Invalid sectoral informality flag: {name}")
        # The exported view identifies the product as an ICML estimate even
        # when the source is a historical, immutable delivery.
        data["Status"] = source["status"].replace({"EXPERIMENTAL_NOT_OFFICIAL": "ICML_ESTIMATE_NOT_OFFICIAL"})
    else:
        raise ValueError(f"Unknown domain {domain!r}")
    frame = pd.DataFrame(data)
    if frame.get("Department") is not None and frame["Department"].isna().any():
        raise ValueError("A department code has no name in the territory catalog")
    order = [c for c in ("Code", "Sector", "Date") if c in frame.columns]
    return frame.sort_values(order, kind="stable").reset_index(drop=True)


def _export_entries(delivery: Path, manifest: dict, universes: tuple[str, ...]):
    for entry in manifest["outputs"]:
        if entry["universe"] in universes and entry["path"].endswith(".csv"):
            yield entry, read_text_table(delivery / entry["path"])
    from icml.sectoral.formality import PRODUCT_ID, resolve_delivery_path

    item = manifest.get("supplemental_outputs", {}).get(PRODUCT_ID)
    if item is not None:
        source = read_text_table(resolve_delivery_path(delivery, item))
        for universe in universes:
            rows = source.loc[source["universe"].eq(universe)]
            if rows.empty:
                raise ValueError(f"Sectoral informality supplement has no rows for {universe}")
            yield {
                "universe": universe, "domain": "sectoral_informality",
                "level": "departments", "path": item["path"],
            }, rows


def build_simple(
    delivery: Path,
    output: Path | None = None,
    *,
    excel: bool = True,
    csv: bool = True,
    universes: tuple[str, ...] = ("census", "geih"),
    stable_names: bool = False,
    writer: Callable[[pd.DataFrame, Path], None] | None = None,
) -> dict:
    """Write CSV and/or Excel companions without changing the source delivery.

    The default filename convention stays compatible with previous simple
    deliveries. Opt into stable names only in a separate export per run.
    """
    if not csv and not excel:
        raise ValueError("Select at least one export format.")
    if not universes or len(set(universes)) != len(universes) or set(universes) - {"census", "geih"}:
        raise ValueError("Unknown or repeated export universe.")
    delivery = Path(delivery)
    manifest = json.loads((delivery / "MANIFEST.json").read_text("utf-8"))
    output = Path(output) if output else delivery.parent / f"{delivery.name}_simple"
    if delivery.resolve() in (output.resolve(), *output.resolve().parents):
        raise ValueError("The export cannot be inside the source delivery.")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    stamp = manifest["run_id"][:17]
    output.parent.mkdir(parents=True, exist_ok=True)
    written = []
    with tempfile.TemporaryDirectory(prefix=".icml-export-", dir=output.parent) as temp:
        stage = Path(temp) / "result"
        for entry, source in _export_entries(delivery, manifest, universes):
            universe, domain, level = (entry[k] for k in ("universe", "domain", "level"))
            frame = simple_frame(domain, level, source)
            folder = stage / f"universe_{universe}" / domain
            folder.mkdir(parents=True, exist_ok=True)
            name = f"{domain}_{level}"
            if not stable_names:
                name += f"_{universe}_cutoff-{manifest['cutoff']}_{stamp}_simple"
            files = []
            if csv:
                path = folder / f"{name}.csv"
                frame.to_csv(path, index=False, lineterminator="\n", encoding="utf-8-sig")
                files.append(path)
            if excel:
                path = folder / f"{name}.xlsx"
                (writer or (lambda f, p: _write_xlsx(f, p, text_columns=TEXT, date_columns=DATES)))(frame, path)
                files.append(path)
            written.append({
                "files": [f.relative_to(stage).as_posix() for f in files],
                "rows": int(len(frame)), "columns": list(frame.columns),
                "universe": universe, "domain": domain, "level": level, "source": entry["path"],
            })
        if not written:
            raise ValueError("No matching tables in the delivery.")
        result = {
            "folder": str(output), "cutoff": manifest["cutoff"], "run_id": manifest["run_id"],
            "universes": {"census": "ICML (census)", "geih": "GEIH"}, "files": written,
        }
        # The manifest is portable: it intentionally excludes the destination's absolute path.
        (stage / "EXPORT_MANIFEST.json").write_text(
            json.dumps({k: v for k, v in result.items() if k != "folder"}, indent=2) + "\n", encoding="utf-8",
        )
        if output.exists():
            raise FileExistsError(f"Refusing to overwrite {output}")
        stage.rename(output)
    return result
