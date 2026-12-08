"""Optional plotting tool: figures for a delivery, readable and never wrong about gaps."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("matplotlib")

from icml.plots import delivery as tool

PROJECT = Path(__file__).resolve().parents[2]

PNG = b"\x89PNG\r\n\x1a\n"
DEPARTMENTS = {"05": "Antioquia", "11": "Bogotá D.C.", "99": "Vichada"}
MONTHS = pd.date_range("2000-01-01", "2004-12-01", freq="MS")
META = tool.Meta(cutoff="2004-12", version="9.9.9", run_id="test-delivery")


def make_frames() -> dict:
    """Two universes, national and 3 departments; Vichada has no GEIH representation in 2001-2003."""
    rng = np.random.default_rng(1)
    frames = {}
    for universe in tool.UNIVERSES:
        for level, codes in (("national", [None]), ("departments", list(DEPARTMENTS))):
            labor, informal, sector = [], [], []
            for code in codes:
                for k, date in enumerate(MONTHS):
                    unrepresented = universe == "geih" and code == "99" and pd.Timestamp("2001-01-01") <= date <= pd.Timestamp("2003-12-01")
                    pet = 0.0 if unrepresented else 1e6 * (1 + 0.01 * k) * (3 if code is None else 1)
                    pea, occ = 0.7 * pet, 0.62 * pet
                    base = {"Date": date, "Year": date.year, "Month": date.month}
                    if code is not None:
                        base |= {"Department": DEPARTMENTS[code], "Code": code}
                    nan = np.nan
                    labor.append({**base, "Employed": occ, "Unemployed": pea - occ, "Inactive": pet - pea, "LaborForce": pea, "WorkingAge": pet,
                                  "Population": pet * 1.4, "UnemploymentRate": nan if unrepresented else (pea - occ) / pea if pea else nan,
                                  "EmploymentRate": nan if unrepresented else 0.62, "ParticipationRate": nan if unrepresented else 0.7})
                    informal.append({**base, "Population": pet * 1.4, "WorkingAge": pet, "LaborForce": pea, "Employed": occ, "Unemployed": pea - occ,
                                     "Inactive": pet - pea, "Informal": 0.6 * occ, "Formal": 0.4 * occ,
                                     "InformalityRate": nan if unrepresented else 0.6 - 0.0005 * k})
                    shares = rng.dirichlet(np.ones(len(tool.SECTORS)))
                    for sec, share in zip(tool.SECTORS, shares, strict=True):
                        sector.append({**base, "Sector": sec, "Employed": occ * share, "Share": nan if unrepresented else share})
            frames[(universe, "labor", level)] = pd.DataFrame(labor)
            frames[(universe, "informality", level)] = pd.DataFrame(informal)
            frames[(universe, "sectoral", level)] = pd.DataFrame(sector)
    return frames


@pytest.fixture(scope="module")
def frames():
    return make_frames()


# ------------------------------------------------------------------ pure helpers


def test_slug_is_ascii_and_stable():
    assert tool.slug("Bogotá D.C.") == "bogota-d-c"
    assert tool.slug("San Andrés y Providencia") == "san-andres-y-providencia"
    assert tool.slug("Norte de Santander") == "norte-de-santander"


@pytest.mark.parametrize(
    ("value", "divisor", "unit"),
    [(3.2e7, 1e6, "millions"), (4_500.0, 1e3, "thousands"), (20.0, 1.0, "people"), (float("nan"), 1.0, "people")],
)
def test_units_keep_levels_readable(value, divisor, unit):
    got_divisor, got_unit = tool.scale_units(value)
    assert got_divisor == divisor and unit in got_unit


def test_spans_are_the_contiguous_runs_of_the_mask():
    dates = pd.Series(pd.date_range("2001-01-01", periods=6, freq="MS"))
    runs = tool.spans(pd.Series([False, True, True, False, True, True]), dates)
    assert runs == [(dates[1], dates[2]), (dates[4], dates[5])]
    assert tool.spans(pd.Series([False] * 6), dates) == []
    assert tool.spans(pd.Series([True] * 6), dates) == [(dates[0], dates[5])]


def test_annual_mean_is_by_territory_and_year(frames):
    table = tool.annual_mean(frames[("census", "informality", "departments")], "InformalityRate")
    assert list(table.index) == list(DEPARTMENTS) and list(table.columns) == [2000, 2001, 2002, 2003, 2004]


def test_every_sector_has_a_name_and_a_stable_color():
    colors = tool.sector_colors(tool.SECTORS)
    assert set(colors) == set(tool.SECTORS) and all(tool.SECTOR_NAMES[c] for c in tool.SECTORS)
    assert colors["NO_INFO"] == "#9A9A9A"
    assert tool.sector_colors(["A"])["A"] == colors["A"]  # the color does not depend on which sectors are drawn
    assert tool.sector_label("ZZ") == "ZZ" and tool.sector_colors(["ZZ"])["ZZ"] == "#9A9A9A"


# ------------------------------------------------------------------ figures


def test_everything_is_drawn_for_both_universes(frames, tmp_path):
    items = tool.build_all(frames, tmp_path, META, tool.Options(dpi=40))
    names = {i.path.relative_to(tmp_path).as_posix() for i in items}
    for universe in tool.UNIVERSES:
        assert f"universe_{universe}/national.png" in names
        for code, dep in DEPARTMENTS.items():
            assert f"universe_{universe}/departments/{code}_{tool.slug(dep)}.png" in names
        assert f"comparatives/departmental_dispersion_{universe}.png" in names
    for rate in tool.RATES:
        assert {f"comparatives/departments_{rate}_census_vs_geih.png", f"comparatives/ranking_{rate}.png",
                f"comparatives/heatmap_{rate}_census.png", f"comparatives/heatmap_{rate}_geih.png"} <= names
    assert "comparatives/national_census_vs_geih.png" in names
    assert len(items) == 2 * (1 + 3) + 1 + 4 * 4 + 2
    for item in items:
        data = item.path.read_bytes()
        assert data.startswith(PNG) and len(data) > 5_000, item.path


def test_the_options_narrow_what_is_drawn(frames, tmp_path):
    items = tool.build_all(frames, tmp_path, META, tool.Options(groups=("departments",), universes=("geih",), departments=("11",), dpi=40))
    assert [i.path.name for i in items] == ["11_bogota-d-c.png"]
    only_national = tool.build_all(frames, tmp_path / "n", META, tool.Options(groups=("national",), dpi=40))
    assert {i.universe for i in only_national} == {"census", "geih"} and len(only_national) == 2


def test_a_territory_without_geih_representation_still_draws_and_says_so(frames, tmp_path):
    path = tmp_path / "vichada.png"
    assert tool.plot_dashboard(frames, "geih", code="99", name="Vichada", path=path, meta=META, dpi=40)
    assert path.read_bytes().startswith(PNG)


def test_a_missing_territory_is_not_drawn(frames, tmp_path):
    assert not tool.plot_dashboard(frames, "census", code="77", name="Inexistente", path=tmp_path / "x.png", meta=META, dpi=40)
    assert not (tmp_path / "x.png").exists()


def test_comparatives_need_both_universes(frames, tmp_path):
    items = tool.build_all(frames, tmp_path, META, tool.Options(groups=("comparatives",), universes=("census",), dpi=40))
    names = {i.path.name for i in items}
    assert "national_census_vs_geih.png" not in names and "heatmap_UnemploymentRate_census.png" in names
    assert not any("geih" in n for n in names)


def test_pdf_output_is_supported(frames, tmp_path):
    items = tool.build_all(frames, tmp_path, META, tool.Options(groups=("national",), universes=("census",), fmt="pdf", dpi=40))
    assert items[0].path.suffix == ".pdf" and items[0].path.read_bytes().startswith(b"%PDF")


# ------------------------------------------------------------------ index and command line


def test_the_index_links_every_figure_and_escapes_titles(frames, tmp_path):
    items = tool.build_all(frames, tmp_path, META, tool.Options(groups=("national", "departments"), dpi=40))
    items[0].title = "<script>x</script>"
    index = tool.write_index(tmp_path, items, META)
    page = index.read_text("utf-8")
    assert all(i.path.relative_to(tmp_path).as_posix() in page for i in items)
    assert "<script>x</script>" not in page and "&lt;script&gt;" in page
    assert "9.9.9" in page and (tmp_path / "README.md").is_file()


def test_the_command_refuses_to_overwrite_and_validates_options(frames, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tool, "load_frames", lambda path: (frames, META))
    out = tmp_path / "salida"
    delivery = tmp_path / "delivery"
    args = ["--folder", str(delivery), "--output", str(out), "--only", "national", "--dpi", "40"]
    assert tool.main(args) == 0 and (out / "index.html").is_file()
    assert tool.main(args) == 2 and "--force" in capsys.readouterr().err
    (out / "viejo.txt").write_text("x")
    assert tool.main([*args, "--force"]) == 0 and not (out / "viejo.txt").exists()
    with pytest.raises(SystemExit) as exc:
        tool.main(["--folder", str(tmp_path), "--only", "maps"])
    assert exc.value.code == 2


# ------------------------------------------------------------------ the real delivery of the repository


def _delivery():
    found = sorted((PROJECT / "datos" / "3_salida").glob("*_total")) or sorted((PROJECT / "datos" / "3_salida").glob("*_anclado"))
    return found[-1] if found else None


@pytest.mark.skipif(_delivery() is None, reason="no delivery in datos/3_salida")
def test_the_real_delivery_loads_and_the_national_dashboards_draw(tmp_path):
    real, meta = tool.load_frames(_delivery())
    assert len(real) == 16 and len(tool.departments(real)) == 33
    assert meta.cutoff and meta.version
    out = tmp_path / "graficos"
    assert tool.main(["--folder", str(_delivery()), "--output", str(out), "--only", "national", "--dpi", "40"]) == 0
    assert (out / "universe_census" / "national.png").read_bytes().startswith(PNG)
    assert (out / "universe_geih" / "national.png").is_file() and (out / "index.html").is_file()


@pytest.mark.parametrize("legacy", [False, True])
def test_sectoral_group_reads_current_and_legacy_deliveries(frames, tmp_path, monkeypatch, legacy):
    import json

    from icml.delivery.builder import sha256_file
    from icml.plots import sectoral

    monkeypatch.setattr(tool, "load_frames", lambda _: (frames, META))
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    from icml.sectoral.formality import DELIVERED_PATH, LEGACY_DELIVERED_PATH

    rel = LEGACY_DELIVERED_PATH if legacy else DELIVERED_PATH
    file = delivery / rel
    file.parent.mkdir()
    rows = [
        {
            "universe": universe, "period": month, "dep_code": dep, "sector_code": code,
            "employed": employed, "formal": employed * .4, "informal": employed * .6,
            "formality_rate": .4 if employed else None, "informality_rate": .6 if employed else None,
            "retropolated": i == 0, "provisional": i == 1, "extrapolated_territory": dep == 5,
        }
        for universe in tool.UNIVERSES for dep in (5, 11)
        for i, month in enumerate(("2004-11", "2004-12"))
        for code in ("01", "SIN_MAPEO")
        for employed in (100 if code == "01" else 0,)
    ]
    pd.DataFrame(rows).to_csv(file, index=False)
    manifest = delivery / "MANIFEST.json"
    manifest.write_text(json.dumps({"supplemental_outputs": {
        sectoral.PRODUCT_ID: {"path": rel, "sha256": sha256_file(file)},
    }}), encoding="utf-8")
    original_hash = sha256_file(file)

    assert set(sectoral.load_sectoral(delivery)["dep_code"]) == {"05", "11"}
    output, count = tool.render_delivery(
        delivery, tmp_path / "figures", groups=("sectoral-informality",),
        universes=("census",), departments=("05",), dpi=45,
    )
    assert count == 1
    relative = "sectoral_informality/census/05_antioquia.png"
    assert (output / relative).read_bytes().startswith(PNG)
    index = (output / "index.html").read_text(encoding="utf-8")
    assert relative in index and "ICML estimates" in index
    assert sha256_file(file) == original_hash

    file.write_text("altered", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing or altered"):
        tool.render_delivery(delivery, output, groups=("sectoral-informality",), force=True)
    assert (output / relative).is_file()


def test_old_delivery_still_plots_without_sectoral_supplement(frames, tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "load_frames", lambda _: (frames, META))
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    (delivery / "MANIFEST.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="inside the source delivery"):
        tool.render_delivery(delivery, delivery / "inside", groups=("sectoral-informality",))
    with pytest.raises(ValueError, match="No sectoral informality supplement"):
        tool.render_delivery(delivery, groups=("sectoral-informality",))
    _, count = tool.render_delivery(
        delivery, tmp_path / "figures", groups=("national", "sectoral-informality"),
        universes=("census",), dpi=40,
    )
    assert count == 1
