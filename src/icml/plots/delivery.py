"""Figures of an ICML delivery (optional tool).

Reads a finished delivery (the folder that holds ``MANIFEST.json``) and
draws, for both universes:

* a **dashboard** of the national series and of **every department**
  (labor rates, levels, informality and sectoral composition);
* **comparatives** of the main rates (TD, TO, TGP, TI): national census vs
  GEIH, the 33 departments as small multiples, yearly heat maps, ranking of
  the last month and departmental dispersion around the national value;
* **sectoral formality** by department when the experimental panel is included.

It never modifies the delivery and is not needed to compute anything: it
only reads results. The output folder ``<delivery>_plots/`` keeps its
published name and holds an ``index.html`` to browse everything.

    icml plots
    icml plots --only nacional,comparativos --universe censo
    icml plots --departments 05,11 --format pdf
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from icml.layout import PLOTS_SUFFIX

UNIVERSES = ("census", "geih")
UNIVERSE_LABEL = {"census": "Census universe (whole territory)", "geih": "GEIH universe (represented part)"}
UNIVERSE_COLOR = {"census": "#1F4E79", "geih": "#D55E00"}
#: Census thick and behind, GEIH thin and on top: where they coincide both stay visible.
UNIVERSE_WIDTH = {"census": 2.6, "geih": 1.1}
UNIVERSE_ORDER = {"census": 2, "geih": 3}
SPLICE = pd.Timestamp("2001-01-01")

#: Rate -> (domain, column, label, color). Colors are the Okabe-Ito palette (readable with color blindness).
RATES = {
    "UnemploymentRate": ("labor", "UnemploymentRate", "Unemployment rate (TD)", "#D55E00"),
    "EmploymentRate": ("labor", "EmploymentRate", "Employment rate (TO)", "#0072B2"),
    "ParticipationRate": ("labor", "ParticipationRate", "Participation rate (TGP)", "#009E73"),
    "InformalityRate": ("informality", "InformalityRate", "Informality rate (TI)", "#CC79A7"),
}

SECTORS = ("A", "B", "C", "D_E", "F", "G", "H", "I", "J", "K", "L", "M_N", "O_P_Q", "R_S_T_U", "NO_INFO")
#: Short labels of the CIIU Rev. 4 A.C. sections the ICML uses (docs/sectoral/README.md).
SECTOR_NAMES = {
    "A": "Agriculture and fishing",
    "B": "Mining and quarrying",
    "C": "Manufacturing",
    "D_E": "Electricity, gas and water",
    "F": "Construction",
    "G": "Trade",
    "H": "Transport",
    "I": "Accommodation and food",
    "J": "Information and communication",
    "K": "Finance and insurance",
    "L": "Real estate",
    "M_N": "Professional and administrative",
    "O_P_Q": "Public administration, education and health",
    "R_S_T_U": "Other services",
    "NO_INFO": "No information",
}
TEXT_COLUMNS = {"Department", "City", "Code", "Sector"}
GROUPS = ("national", "departments", "comparatives", "forecasts", "sectoral-informality")
FORMATS = ("png", "pdf", "svg")

Frames = dict[tuple[str, str, str], pd.DataFrame]


@dataclass
class Meta:
    """What the figures say about where they come from."""

    cutoff: str = ""
    version: str = ""
    run_id: str = ""


@dataclass
class Output:
    """One figure written, for the index."""

    path: Path
    group: str
    title: str
    universe: str = ""


@dataclass
class Options:
    groups: tuple[str, ...] = GROUPS
    universes: tuple[str, ...] = UNIVERSES
    departments: tuple[str, ...] = ()
    dpi: int = 100
    fmt: str = "png"
    done: list[Output] = field(default_factory=list)


# ----------------------------------------------------------------------------- matplotlib


def _mpl():
    """Import matplotlib on demand, with the non-interactive backend."""
    try:
        import matplotlib
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise SystemExit("Esta herramienta necesita matplotlib (pip install matplotlib; el instalador ya lo incluye).") from exc
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, PercentFormatter

    plt.rcParams.update(
        {
            "font.size": 9,
            "axes.titlesize": 10,
            "axes.titleweight": "bold",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.axisbelow": True,
            "axes.titlelocation": "left",
            "grid.color": "#E3E3E3",
            "grid.linewidth": 0.6,
            "legend.frameon": False,
            "figure.facecolor": "white",
        }
    )
    return plt, mdates, PercentFormatter, FuncFormatter


# ----------------------------------------------------------------------------- helpers


def slug(text: str) -> str:
    """ASCII-safe file name fragment: ``Bogotá D.C.`` -> ``bogota-d-c``."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def scale_units(maximum: float) -> tuple[float, str]:
    """Divisor and unit name that keep a level readable (millions, thousands or people)."""
    if not np.isfinite(maximum):
        return 1.0, "people"
    if maximum >= 1e6:
        return 1e6, "millions of people"
    if maximum >= 1e3:
        return 1e3, "thousands of people"
    return 1.0, "people"


def spans(mask: pd.Series, dates: pd.Series) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Contiguous runs where ``mask`` is true, as (first date, last date)."""
    out, start, last = [], None, None
    for flag, date in zip(mask.to_numpy(bool), dates, strict=True):
        if flag and start is None:
            start = date
        if flag:
            last = date
        if not flag and start is not None:
            out.append((start, last))
            start = None
    if start is not None:
        out.append((start, last))
    return out


def annual_mean(frame: pd.DataFrame, column: str) -> pd.DataFrame:
    """Annual mean of ``column`` by territory code: rows = Codigo, columns = year."""
    return frame.groupby(["Code", "Year"])[column].mean().unstack("Year")


def sector_label(code: str) -> str:
    return SECTOR_NAMES.get(code, code)


def sector_colors(codes: Iterable[str]) -> dict[str, str]:
    """Stable color per sector across every figure; the residual category is gray."""
    plt, *_ = _mpl()
    palette = plt.get_cmap("tab20")
    order = {code: i for i, code in enumerate(SECTORS)}
    colors = {}
    for code in codes:
        if code == "NO_INFO" or code not in order:
            colors[code] = "#9A9A9A"
        else:
            colors[code] = palette(order[code] % 20)
    return colors


# ----------------------------------------------------------------------------- data


def load_frames(delivery: Path) -> tuple[Frames, Meta]:
    """Read a delivery into simple frames keyed by (universe, domain, level).

    The simple frames (Fecha, DPT, Codigo, rates...) are the same the simple files hold,
    so the figures work whether or not the ``_simple`` folder exists.
    """
    from icml.delivery.builder import read_text_table
    from icml.delivery.simple import simple_frame

    delivery = Path(delivery)
    manifest = json.loads((delivery / "MANIFEST.json").read_text("utf-8"))
    frames: Frames = {}
    for entry in manifest["outputs"]:
        if not entry["path"].endswith(".csv"):
            continue
        frame = simple_frame(entry["domain"], entry["level"], read_text_table(delivery / entry["path"]))
        frame["Date"] = pd.to_datetime(frame["Date"])
        for column in frame.columns:
            if column not in TEXT_COLUMNS and column != "Date":
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frames[(entry["universe"], entry["domain"], entry["level"])] = frame
    meta = Meta(manifest.get("cutoff", ""), manifest.get("software_version", ""), manifest.get("run_id", ""))
    return frames, meta


def departments(frames: Frames) -> pd.DataFrame:
    """Code and name of every department present, sorted by code."""
    for universe in UNIVERSES:
        frame = frames.get((universe, "labor", "departments"))
        if frame is not None:
            return frame[["Code", "Department"]].drop_duplicates().sort_values("Code").reset_index(drop=True)
    return pd.DataFrame(columns=["Code", "Department"])


def series(frames: Frames, universe: str, domain: str, level: str, code: str | None = None) -> pd.DataFrame | None:
    """One territory's rows (or the national ones) sorted by date; ``None`` if absent."""
    frame = frames.get((universe, domain, level))
    if frame is None:
        return None
    if code is not None:
        frame = frame[frame["Code"] == code]
    return frame.sort_values("Date").reset_index(drop=True)


# ----------------------------------------------------------------------------- panels


def _heading(fig, title: str, meta: Meta, *notes: str) -> None:
    """Title, then a gray line with the notes and the provenance; space is reserved for both."""
    height = fig.get_figheight()
    fig.suptitle(title, fontsize=13, fontweight="bold", y=0.998, va="top")
    lines = [*notes, f"ICML {meta.version} · cutoff {meta.cutoff}"]
    fig.text(0.5, 0.998 - 0.34 / height, "\n".join(lines), ha="center", va="top", fontsize=8, color="0.35", linespacing=1.4)
    engine = fig.get_layout_engine()
    if engine is not None:
        engine.set(rect=(0, 0, 1, 1 - (0.5 + 0.16 * len(lines)) / height))


def _legend_above(ax, ncols: int) -> None:
    """Legend over the panel's top-right corner so it never covers a line."""
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncols=ncols, fontsize=8, handlelength=1.6, columnspacing=1.2)


def _style_time(ax, mdates, first: pd.Timestamp, last: pd.Timestamp, label_splice: str | bool = False) -> None:
    """Time axis with the reconstructed stretch shaded and the 2001-01 splice marked.

    ``label_splice``: ``"full"`` names both marks (wide panels), ``"compact"`` writes only
    the splice, rotated along its line (narrow panels), ``False`` writes nothing.
    """
    ax.xaxis.set_major_locator(mdates.YearLocator(5))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_xlim(first, last)
    ax.axvspan(first, SPLICE, color="0.5", alpha=0.08, lw=0, zorder=0)
    ax.axvline(SPLICE, color="0.4", lw=0.8, ls="--")
    if label_splice == "compact":
        ax.text(SPLICE, 0.02, " empalme 2001-01", transform=ax.get_xaxis_transform(), rotation=90, va="bottom",
                ha="left", fontsize=7.5, color="0.35")
    elif label_splice:
        ax.text(first, 1.0, " reconstruction 1993-2000", transform=ax.get_xaxis_transform(), va="top", ha="left",
                fontsize=7.5, color="0.35")
        ax.text(SPLICE, 1.0, " empalme 2001-01", transform=ax.get_xaxis_transform(), va="top", ha="left",
                fontsize=7.5, color="0.35")


def _mark_unrepresented(ax, dates: pd.Series, mask: pd.Series, label: bool = False) -> None:
    for start, end in spans(mask, dates):
        ax.axvspan(start, end, color="#E8B4B4", alpha=0.35, lw=0, zorder=0)
        if label:
            ax.text(start, 0.02, " not represented in the GEIH", transform=ax.get_xaxis_transform(), va="bottom",
                    ha="left", fontsize=7.5, color="#8A3A3A")


def _levels(ax, frame: pd.DataFrame, columns: Mapping[str, str], colors: Mapping[str, str]) -> None:
    peak = float(np.nanmax(frame[list(columns)].to_numpy(float))) if len(frame) else 0.0
    divisor, unit = scale_units(peak)
    for column, label in columns.items():
        ax.plot(frame["Date"], frame[column] / divisor, label=label, color=colors[column], lw=1.4)
    ax.set_ylabel(unit)
    _legend_above(ax, len(columns))
    ax.set_ylim(bottom=0)


def plot_dashboard(
    frames: Frames,
    universe: str,
    *,
    code: str | None,
    name: str,
    path: Path,
    meta: Meta,
    dpi: int = 100,
) -> bool:
    """Draw the dashboard of one territory (``code=None`` = national). ``False`` if there is no data."""
    plt, mdates, PercentFormatter, _ = _mpl()
    level = "national" if code is None else "departments"
    labor = series(frames, universe, "labor", level, code)
    if labor is None or labor.empty:
        return False
    informal = series(frames, universe, "informality", level, code)
    sector = series(frames, universe, "sectoral", level, code)
    labor = labor.copy()
    # Mark periods with no GEIH representation for shading only —
    # do NOT blank the data. All 33 territories cover the full
    # 1993-to-present range in both universes.
    unrepresented = labor["WorkingAge"].fillna(0) <= 0
    first, last = labor["Date"].min(), labor["Date"].max()

    fig = plt.figure(figsize=(12.5, 13.2), layout="constrained")
    grid = fig.add_gridspec(4, 2, height_ratios=[1.1, 1, 1, 1.2])

    ax = fig.add_subplot(grid[0, :])
    for rate in ("UnemploymentRate", "EmploymentRate", "ParticipationRate"):
        _, column, label, color = RATES[rate]
        ax.plot(labor["Date"], labor[column], label=label, color=color, lw=1.5)
    ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_title("Labor market: rates")
    _legend_above(ax, 3)
    _style_time(ax, mdates, first, last, label_splice="full")
    _mark_unrepresented(ax, labor["Date"], unrepresented, label=bool(unrepresented.any()))

    ax = fig.add_subplot(grid[1, 0])
    _levels(ax, labor, {"WorkingAge": "WorkingAge", "LaborForce": "LaborForce", "Employed": "Employed"},
            {"WorkingAge": "#7F7F7F", "LaborForce": "#E69F00", "Employed": "#0072B2"})
    ax.set_title("Population and employment")
    _style_time(ax, mdates, first, last)
    _mark_unrepresented(ax, labor["Date"], unrepresented)

    ax = fig.add_subplot(grid[1, 1])
    _levels(ax, labor, {"Unemployed": "Unemployed", "Inactive": "Inactive"},
            {"Unemployed": "#D55E00", "Inactive": "#56B4E9"})
    ax.set_title("Unemployed and inactive")
    _style_time(ax, mdates, first, last)
    _mark_unrepresented(ax, labor["Date"], unrepresented)

    ax = fig.add_subplot(grid[2, 0])
    ax.set_title("Informality: rate")
    if informal is not None and not informal.empty:
        ax.plot(informal["Date"], informal["InformalityRate"], color=RATES["InformalityRate"][3], lw=1.5)
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        _style_time(ax, mdates, first, last)
        _mark_unrepresented(ax, labor["Date"], unrepresented)
    else:
        ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", color="0.5")

    ax = fig.add_subplot(grid[2, 1])
    ax.set_title("Informal and formal")
    if informal is not None and not informal.empty:
        peak = float(np.nanmax((informal["Informal"] + informal["Formal"]).to_numpy(float)))
        divisor, unit = scale_units(peak)
        ax.stackplot(informal["Date"], informal["Informal"].fillna(0) / divisor, informal["Formal"].fillna(0) / divisor,
                     labels=["Informal", "Formal"], colors=[RATES["InformalityRate"][3], "#BBD3E8"], lw=0)
        ax.set_ylabel(unit)
        _legend_above(ax, 2)
        _style_time(ax, mdates, first, last)
        _mark_unrepresented(ax, labor["Date"], unrepresented)

    ax = fig.add_subplot(grid[3, :])
    ax.set_title("Employment composition by sector")
    if sector is not None and not sector.empty:
        wide = sector.pivot(index="Date", columns="Sector", values="Share").reindex(columns=[c for c in SECTORS if c in set(sector["Sector"])])
        wide = wide.loc[:, wide.max() > 0.0005].fillna(0.0)
        colors = sector_colors(wide.columns)
        ax.stackplot(wide.index, *[wide[c] for c in wide.columns], labels=[sector_label(c) for c in wide.columns],
                     colors=[colors[c] for c in wide.columns], lw=0)
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        ax.set_ylim(0, 1)
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncols=5, fontsize=8)
        _style_time(ax, mdates, first, last)
        _mark_unrepresented(ax, labor["Date"], unrepresented)

    notes = ["sombreado gris: tramo reconstruido (1993-2000)"]
    if unrepresented.any():
        notes.append("antes de 2001 el universo GEIH reconstruye todo el territorio; desde 2014 solo la parte representada")
    _heading(fig, f"{name} · {UNIVERSE_LABEL[universe]}", meta, *notes)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return True


# ----------------------------------------------------------------------------- comparatives


def _rate_series(frames: Frames, universe: str, rate: str, level: str, code: str | None = None) -> pd.DataFrame | None:
    domain, column, *_ = RATES[rate]
    frame = series(frames, universe, domain, level, code)
    return None if frame is None else frame[["Date", column]].rename(columns={column: "valor"})


def plot_national_comparison(frames: Frames, path: Path, meta: Meta, dpi: int = 100) -> bool:
    """National: the four rates, census against GEIH."""
    plt, mdates, PercentFormatter, _ = _mpl()
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 8), layout="constrained", sharex=True)
    drawn = False
    for ax, rate in zip(axes.ravel(), RATES, strict=True):
        for universe in UNIVERSES:
            data = _rate_series(frames, universe, rate, "national")
            if data is not None and not data.empty:
                ax.plot(data["Date"], data["valor"], color=UNIVERSE_COLOR[universe], lw=UNIVERSE_WIDTH[universe],
                        zorder=UNIVERSE_ORDER[universe], label=UNIVERSE_LABEL[universe])
                drawn = True
        ax.set_title(RATES[rate][2])
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        lo = min((frames[(u, RATES[rate][0], "national")]["Date"].min() for u in UNIVERSES if (u, RATES[rate][0], "national") in frames), default=SPLICE)
        hi = max((frames[(u, RATES[rate][0], "national")]["Date"].max() for u in UNIVERSES if (u, RATES[rate][0], "national") in frames), default=SPLICE)
        _style_time(ax, mdates, lo, hi, label_splice="compact" if rate == "UnemploymentRate" else False)
    if not drawn:
        plt.close(fig)
        return False
    axes[0, 0].legend(loc="upper right", fontsize=8.5)
    _heading(fig, "National rates: census universe vs GEIH universe", meta, "dashed line: 2001-01 splice")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return True


def plot_department_grid(frames: Frames, rate: str, path: Path, meta: Meta, dpi: int = 100) -> bool:
    """The 33 departments in miniature for one rate, both universes over the national reference."""
    plt, mdates, PercentFormatter, _ = _mpl()
    deps = departments(frames)
    if deps.empty:
        return False
    cols = 6
    rows = int(np.ceil(len(deps) / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(14, 2.05 * rows + 1.2), layout="constrained", sharex=True, sharey=True)
    flat = axes.ravel()
    reference = _rate_series(frames, "census", rate, "national")
    for ax, (_, dep) in zip(flat, deps.iterrows(), strict=False):
        if reference is not None:
            ax.plot(reference["Date"], reference["valor"], color="0.7", lw=0.8)
        for universe in UNIVERSES:
            data = _rate_series(frames, universe, rate, "departments", dep["Code"])
            if data is not None and not data.empty:
                ax.plot(data["Date"], data["valor"], color=UNIVERSE_COLOR[universe], lw=UNIVERSE_WIDTH[universe] * 0.6,
                        zorder=UNIVERSE_ORDER[universe])
        ax.set_title(dep["Department"], fontsize=8)
        ax.axvline(SPLICE, color="0.4", lw=0.5, ls="--")
        ax.xaxis.set_major_locator(mdates.YearLocator(10))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        ax.tick_params(labelsize=7)
    for ax in flat[len(deps):]:
        ax.set_visible(False)
    handles = [plt.Line2D([], [], color=UNIVERSE_COLOR[u], lw=UNIVERSE_WIDTH[u], label=UNIVERSE_LABEL[u]) for u in UNIVERSES]
    handles.append(plt.Line2D([], [], color="0.7", lw=1.2, label="National (census)"))
    fig.legend(handles=handles, loc="outside lower center", ncols=3, fontsize=9)
    _heading(fig, f"{RATES[rate][2]}: the 33 departments", meta, "same vertical scale in every department")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return True


def plot_heatmap(frames: Frames, universe: str, rate: str, path: Path, meta: Meta, dpi: int = 100) -> bool:
    """Department by year (annual mean) heat map, sorted by the latest year."""
    plt, mdates, PercentFormatter, _ = _mpl()
    domain, column, label, _ = RATES[rate]
    frame = frames.get((universe, domain, "departments"))
    deps = departments(frames)
    if frame is None or deps.empty:
        return False
    table = annual_mean(frame, column)
    table = table.dropna(how="all")
    if table.empty:
        return False
    last_full = table.columns[-1]
    order = table.sort_values(last_full, ascending=True, na_position="first").index
    table = table.loc[order]
    names = deps.set_index("Code")["Department"].reindex(table.index)
    fig, ax = plt.subplots(figsize=(12.5, 0.27 * len(table) + 2.2), layout="constrained")
    cmap = plt.get_cmap("viridis").copy()
    cmap.set_bad("#EDEDED")
    mesh = ax.pcolormesh(np.arange(table.shape[1] + 1), np.arange(table.shape[0] + 1), np.ma.masked_invalid(table.to_numpy(float)), cmap=cmap)
    ax.set_yticks(np.arange(table.shape[0]) + 0.5, labels=names.to_numpy(), fontsize=8)
    step = 3
    ticks = np.arange(0, table.shape[1], step)
    ax.set_xticks(ticks + 0.5, labels=[str(int(table.columns[i])) for i in ticks], fontsize=8)
    ax.grid(False)
    ax.spines[:].set_visible(False)
    bar = fig.colorbar(mesh, ax=ax, shrink=0.8, pad=0.01)
    bar.ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    notes = ["gris = sin dato (la GEIH no representa el territorio)"] if universe == "geih" else []
    _heading(fig, f"{label}: annual average by department · {UNIVERSE_LABEL[universe]}", meta, *notes, "the last year is partial")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return True


def plot_ranking(frames: Frames, rate: str, path: Path, meta: Meta, dpi: int = 100) -> bool:
    """Latest month: every department, censo against GEIH, with the national value."""
    plt, mdates, PercentFormatter, _ = _mpl()
    domain, column, label, _ = RATES[rate]
    values: dict[str, pd.Series] = {}
    for universe in UNIVERSES:
        frame = frames.get((universe, domain, "departments"))
        if frame is not None and not frame.empty:
            latest = frame["Date"].max()
            values[universe] = frame[frame["Date"] == latest].set_index("Code")[column]
    if "census" not in values:
        return False
    deps = departments(frames).set_index("Code")["Department"]
    order = values["census"].sort_values().index
    fig, ax = plt.subplots(figsize=(10, 0.3 * len(order) + 2), layout="constrained")
    y = np.arange(len(order))
    for universe in UNIVERSES:
        if universe in values:
            ax.scatter(values[universe].reindex(order), y, color=UNIVERSE_COLOR[universe], s=90 if universe == "census" else 24,
                       label=UNIVERSE_LABEL[universe], zorder=3 if universe == "census" else 4)
    if "geih" in values:
        ax.hlines(y, values["census"].reindex(order), values["geih"].reindex(order), color="0.8", lw=1.2, zorder=2)
    for universe in UNIVERSES:
        national = _rate_series(frames, universe, rate, "national")
        if national is not None and not national.empty:
            ax.axvline(national.sort_values("Date")["valor"].iloc[-1], color=UNIVERSE_COLOR[universe], lw=1, ls=":", alpha=0.8)
    ax.set_yticks(y, labels=deps.reindex(order).to_numpy(), fontsize=8)
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    month = frames[("census", domain, "departments")]["Date"].max().strftime("%Y-%m")
    ax.legend(loc="lower right", fontsize=8.5)
    _heading(fig, f"{label} by department · {month}", meta, "dotted lines: national value")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return True


def plot_dispersion(frames: Frames, universe: str, path: Path, meta: Meta, dpi: int = 100) -> bool:
    """How far the departments sit from the national value, over time, for the four rates."""
    plt, mdates, PercentFormatter, _ = _mpl()
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 8), layout="constrained", sharex=True)
    drawn = False
    for ax, rate in zip(axes.ravel(), RATES, strict=True):
        domain, column, label, color = RATES[rate]
        frame = frames.get((universe, domain, "departments"))
        national = _rate_series(frames, universe, rate, "national")
        if frame is None or frame.empty:
            continue
        wide = frame.pivot(index="Date", columns="Code", values=column)
        low, high = wide.quantile(0.1, axis=1), wide.quantile(0.9, axis=1)
        ax.fill_between(wide.index, wide.min(axis=1), wide.max(axis=1), color=color, alpha=0.12, lw=0, label="minimum to maximum")
        ax.fill_between(wide.index, low, high, color=color, alpha=0.3, lw=0, label="10th to 90th percentile")
        ax.plot(wide.index, wide.median(axis=1), color=color, lw=1.2, ls="--", label="departmental median")
        if national is not None:
            ax.plot(national["Date"], national["valor"], color="black", lw=1.4, label="national")
        ax.set_title(label)
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        _style_time(ax, mdates, wide.index.min(), wide.index.max(), label_splice="compact" if rate == "UnemploymentRate" else False)
        drawn = True
    if not drawn:
        plt.close(fig)
        return False
    axes[0, 0].legend(loc="upper right", fontsize=8)
    _heading(fig, f"Departmental dispersion around the national value · {UNIVERSE_LABEL[universe]}", meta)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return True


# ----------------------------------------------------------------------------- orchestration


def _record(options: Options, path: Path, group: str, title: str, universe: str = "") -> None:
    options.done.append(Output(path, group, title, universe))


def build_all(frames: Frames, output: Path, meta: Meta, options: Options | None = None) -> list[Output]:
    """Draw everything the options ask for into ``output`` and return what was written."""
    options = options or Options()
    ext = options.fmt
    output = Path(output)
    deps = departments(frames)
    wanted = set(options.departments)
    if "national" in options.groups:
        for universe in options.universes:
            path = output / f"universe_{universe}" / f"national.{ext}"
            if plot_dashboard(frames, universe, code=None, name="National", path=path, meta=meta, dpi=options.dpi):
                _record(options, path, "national", "National", universe)
    if "departments" in options.groups:
        for universe in options.universes:
            for _, dep in deps.iterrows():
                if wanted and dep["Code"] not in wanted:
                    continue
                path = output / f"universe_{universe}" / "departments" / f"{dep['Code']}_{slug(dep['Department'])}.{ext}"
                if plot_dashboard(frames, universe, code=dep["Code"], name=dep["Department"], path=path, meta=meta, dpi=options.dpi):
                    _record(options, path, "departments", dep["Department"], universe)
    if "comparatives" in options.groups:
        folder = output / "comparatives"
        path = folder / f"national_census_vs_geih.{ext}"
        if {"census", "geih"} <= set(options.universes) and plot_national_comparison(frames, path, meta, options.dpi):
            _record(options, path, "comparatives", "National rates: census vs GEIH")
        for rate in RATES:
            if {"census", "geih"} <= set(options.universes):
                path = folder / f"departments_{rate}_census_vs_geih.{ext}"
                if plot_department_grid(frames, rate, path, meta, options.dpi):
                    _record(options, path, "comparatives", f"{RATES[rate][2]}: the 33 departments")
                path = folder / f"ranking_{rate}.{ext}"
                if plot_ranking(frames, rate, path, meta, options.dpi):
                    _record(options, path, "comparatives", f"{RATES[rate][2]}: ranking of the last month")
            for universe in options.universes:
                path = folder / f"heatmap_{rate}_{universe}.{ext}"
                if plot_heatmap(frames, universe, rate, path, meta, options.dpi):
                    _record(options, path, "comparatives", f"{RATES[rate][2]}: annual heat map", universe)
        for universe in options.universes:
            path = folder / f"departmental_dispersion_{universe}.{ext}"
            if plot_dispersion(frames, universe, path, meta, options.dpi):
                _record(options, path, "comparatives", "Departmental dispersion", universe)
    return options.done


def write_index(output: Path, items: list[Output], meta: Meta) -> Path:
    """index.html (thumbnails grouped by section) and README.md."""
    output = Path(output)
    sections = {
        "comparatives": "Rate comparatives",
        "national": "National dashboards",
        "departments": "Dashboards by department",
        "forecasts": "Forecasts and observed outcomes",
        "sectoral-informality": "Sectoral formality and informality (experimental)",
    }
    body = []
    for group, heading in sections.items():
        rows = [i for i in items if i.group == group]
        if not rows:
            continue
        body.append(f"<h2>{html.escape(heading)} <small>({len(rows)})</small></h2><div class='grid'>")
        for item in rows:
            rel = item.path.relative_to(output).as_posix()
            label = html.escape(item.title + (f" · {item.universe}" if item.universe else ""))
            thumb = f"<img loading='lazy' src='{html.escape(rel)}' alt='{label}'>" if item.path.suffix == ".png" else "<span>PDF/SVG</span>"
            body.append(f"<figure><a href='{html.escape(rel)}'>{thumb}</a><figcaption>{label}</figcaption></figure>")
        body.append("</div>")
    if (output / "forecasts" / "forecast_errors.csv").is_file():
        body.append("<p><a href='forecasts/forecast_errors.csv'>"
                    "Download realized forecast errors (CSV)</a></p>")
    page = (
        "<!doctype html><html lang='en'><meta charset='utf-8'><title>ICML: figures</title>"
        "<style>body{font-family:system-ui,sans-serif;margin:24px;color:#222}h1{margin-bottom:0}"
        ".sub{color:#666;margin-top:4px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}"
        "figure{margin:0}img{width:100%;border:1px solid #ddd;border-radius:4px}figcaption{font-size:13px;margin-top:4px}"
        "small{color:#888;font-weight:normal}</style>"
        f"<h1>ICML: figures of the delivery</h1><p class='sub'>Version {html.escape(meta.version)} · cutoff {html.escape(meta.cutoff)}"
        f" · {html.escape(meta.run_id)}</p>" + "".join(body) + "</html>"
    )
    index = output / "index.html"
    index.write_text(page, encoding="utf-8")
    (output / "README.md").write_text(
        f"# Figures of the delivery {meta.run_id}\n\nVersion {meta.version} · cutoff {meta.cutoff}. Open `index.html` in the browser.\n\n"
        "* `universe_census/` and `universe_geih/`: one national dashboard and one per department "
        "(labor rates, levels, informality and sectoral composition).\n"
        "* `comparatives/`: national census vs GEIH, the 33 departments as small multiples per rate, annual heat maps, "
        "ranking of the last month and departmental dispersion.\n"
        "* `sectoral_informality/`: monthly formal and informal rates and latest-month counts by sector and department, when available.\n"
        "* `forecasts/`: saved forecast curves, when available, and errors where"
        " the target month has been observed.\n\n"
        "Grey shading: reconstructed stretch (1993-2000). Dashed line: 2001-01 splice. Pink band (GEIH): "
        "months in which the territory is not represented in the GEIH.\n\n"
        "Generated with `icml plots --folder <delivery>`; no number is changed.\n",
        encoding="utf-8",
    )
    return index


def _csv_list(text: str | None) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip()) if text else ()


class PlotsExist(FileExistsError):
    """The output folder exists and ``force`` was not given."""


def _department_names(frames: Frames) -> pd.Series:
    return departments(frames).set_index("Code")["Department"]


def _forecast_targets(
    frames: Frames, wanted_codes: tuple[str, ...],
) -> list[tuple[str | None, str]]:
    targets: list[tuple[str | None, str]] = [(None, "National")]
    if wanted_codes:
        targets.extend(
            (str(row["Code"]), str(row["Department"]))
            for _, row in departments(frames).iterrows()
            if row["Code"] in wanted_codes
        )
    return targets


def render_delivery(
    folder: Path,
    output: Path | None = None,
    *,
    groups: tuple[str, ...] = GROUPS,
    universes: tuple[str, ...] = UNIVERSES,
    departments: tuple[str, ...] = (),
    dpi: int = 100,
    fmt: str = "png",
    force: bool = False,
    forecast_origin: Path | None = None,
    lab_forecasts: Path | None = None,
) -> tuple[Path, int]:
    """Draw the figures of ``folder`` and return the output folder and the count.

    Raises
    ------
    ValueError
        For an unknown group, universe or format.
    PlotsExist
        When ``output`` exists and ``force`` is false.
    """
    for value, allowed, what in ((groups, GROUPS, "groups"), (universes, UNIVERSES, "universes")):
        bad = [v for v in value if v not in allowed]
        if bad:
            raise ValueError(f"{what}: invalid values {bad}; use {list(allowed)}")
    if fmt not in FORMATS:
        raise ValueError(f"format: invalid value {fmt!r}; use {list(FORMATS)}")
    output = output or folder.parent / f"{folder.name}{PLOTS_SUFFIX}"
    if folder.resolve() in output.resolve().parents:
        raise ValueError("The output cannot be inside the source delivery.")
    sources = [folder, forecast_origin, lab_forecasts]
    if any(
        output.resolve() in (source.resolve(), *source.resolve().parents)
        for source in sources if source is not None
    ):
        raise ValueError("The output cannot contain a source delivery or CSV.")
    if output.exists() and not force:
        raise PlotsExist(f"{output} already exists. Use --force to replace it.")
    frames, meta = load_frames(folder)
    sectoral = pd.DataFrame()
    if "sectoral-informality" in groups:
        from icml.plots.sectoral import load_sectoral, plot_sectoral

        sectoral = load_sectoral(folder)
        if not sectoral.empty:
            sectoral = sectoral[sectoral["universe"].isin(universes)]
            if departments:
                sectoral = sectoral[sectoral["dep_code"].isin(departments)]
            if sectoral.empty and set(groups) == {"sectoral-informality"}:
                raise ValueError("No sectoral informality rows match the selected territories and universes.")
        elif set(groups) == {"sectoral-informality"}:
            raise ValueError("No sectoral informality supplement. Run icml update first.")
    forecasts = pd.DataFrame()
    if "forecasts" in groups:
        from icml.plots.forecast import error_rows, load_forecasts, plot_comparison

        forecast_origin = forecast_origin or folder
        source_frames, source_meta = (
            (frames, meta) if forecast_origin == folder
            else load_frames(forecast_origin)
        )
        if source_meta.cutoff > meta.cutoff:
            raise ValueError("Forecast origin comes after the observed data cutoff.")
        forecasts = load_forecasts(forecast_origin, source_meta.cutoff, lab_csv=lab_forecasts)
        if forecasts.empty and groups == ("forecasts",):
            raise ValueError("No forecast CSV found. Run icml forecast first.")
    if output.exists():
        shutil.rmtree(output)
    options = Options(tuple(groups), tuple(universes), tuple(departments), dpi, fmt)
    items = build_all(frames, output, meta, options)
    if not sectoral.empty:
        names = _department_names(frames)
        for (universe, code), data in sectoral.groupby(["universe", "dep_code"], sort=True):
            name = names.get(code, code)
            path = output / "sectoral_informality" / universe / f"{code}_{slug(name)}.{fmt}"
            plot_sectoral(data, path, meta, universe=universe, department=name, dpi=dpi)
            _record(options, path, "sectoral-informality", name, universe)
    if not forecasts.empty:
        for universe in universes:
            for code, name in _forecast_targets(source_frames, options.departments):
                path = output / "forecasts" / f"{universe}_{code or 'national'}.{fmt}"
                if plot_comparison(
                    forecasts, frames, source_frames, meta, source_meta.cutoff,
                    universe=universe, code=code, name=name, destination=path, dpi=dpi,
                ):
                    _record(options, path, "forecasts", name, universe)
        scoring = forecasts[forecasts["universe"].isin(universes)]
        scores = error_rows(scoring, frames, source_frames, source_meta.cutoff)
        if not scores.empty:
            score_path = output / "forecasts" / "forecast_errors.csv"
            score_path.parent.mkdir(parents=True, exist_ok=True)
            scores.to_csv(score_path, index=False, lineterminator="\n")
    if not items:
        raise ValueError("Nothing could be drawn with those options.")
    write_index(output, items, meta)
    return output, len(items)


def main(argv: list[str] | None = None) -> int:
    """Standalone entry point (``python -m icml.plots.delivery``)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--folder", type=Path, required=True, help="Delivery folder (the one with MANIFEST.json)")
    parser.add_argument("--output", type=Path, help=f"Destination; by default <folder>{PLOTS_SUFFIX}")
    parser.add_argument("--only", help=f"Comma-separated groups: {', '.join(GROUPS)}")
    parser.add_argument("--universe", help="censo, geih or both (default both)")
    parser.add_argument("--departments", help="Comma-separated DANE codes (default all)")
    parser.add_argument("--dpi", type=int, default=100)
    parser.add_argument("--format", choices=FORMATS, default="png")
    parser.add_argument("--force", action="store_true", help="Replace the output folder if it exists")
    parser.add_argument("--forecast-origin", type=Path, help="Earlier delivery with saved forecasts")
    parser.add_argument("--lab-forecasts", type=Path, help="Full-horizon Forecast Lab CSV")
    args = parser.parse_args(argv)
    try:
        output, count = render_delivery(
            args.folder, args.output,
            groups=_csv_list(args.only) or GROUPS,
            universes=_csv_list(args.universe) or UNIVERSES,
            departments=_csv_list(args.departments),
            dpi=args.dpi, fmt=args.format, force=args.force,
            forecast_origin=args.forecast_origin, lab_forecasts=args.lab_forecasts,
        )
    except PlotsExist as exc:
        print(exc, file=sys.stderr)
        return 2
    except ValueError as exc:
        parser.error(str(exc))
    print(f"{count} figures in {output} (open index.html)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
