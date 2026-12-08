"""Small multiples of the experimental departmental sectoral estimates."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from icml.delivery.builder import sha256_file
from icml.plots.delivery import Meta, UNIVERSE_LABEL, _heading, _mpl, spans
from icml.sectoral.formality import FILENAME, PRODUCT_ID, SECTORS

LABELS = dict(zip(SECTORS, (
    "Agriculture and fishing", "Mining and quarrying", "Manufacturing",
    "Electricity, gas and water", "Construction", "Trade, transport and hospitality",
    "Information and communication", "Finance and insurance", "Real estate",
    "Professional and administrative", "Government, education and health",
    "Other services", "No sector information (SIN_MAPEO)",
), strict=True))
COLORS = {"informality_rate": "#D55E00", "formality_rate": "#0072B2"}


def load_sectoral(folder: Path) -> pd.DataFrame:
    """Read only the versioned supplement of this delivery, not the active CSV."""
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    entry = manifest.get("supplemental_outputs", {}).get(PRODUCT_ID)
    if entry is None:
        return pd.DataFrame()
    expected = f"experimental/{FILENAME}"
    path = folder / expected
    if entry.get("path") != expected or not path.is_file() or sha256_file(path) != entry.get("sha256"):
        raise ValueError("Missing or altered sectoral informality supplement. Run icml verify.")
    data = pd.read_csv(path, dtype={"dep_code": str, "sector_code": str})
    data["dep_code"] = data["dep_code"].str.zfill(2)
    data["Date"] = pd.to_datetime(data["period"], format="%Y-%m")
    return data


def plot_sectoral(
    data: pd.DataFrame, path: Path, meta: Meta, *, universe: str, department: str, dpi: int,
) -> None:
    """One territory, 13 small multiples; zero-employment rates remain gaps."""
    plt, mdates, PercentFormatter, _ = _mpl()
    fig, axes = plt.subplots(4, 4, figsize=(15, 11), sharex=True, sharey=True, layout="constrained")
    fig.supylabel("Share of employment in each sector", fontsize=9)
    first, last = data["Date"].min(), data["Date"].max()
    try:
        for ax, code in zip(axes.flat[:len(SECTORS)], SECTORS, strict=True):
            rows = data.loc[data["sector_code"].eq(code)].sort_values("Date")
            for flag, color in (("retropolated", "#959595"), ("provisional", "#DFA600")):
                for start, end in spans(rows[flag], rows["Date"]):
                    ax.axvspan(start, end + pd.offsets.MonthBegin(), color=color, alpha=0.15, linewidth=0)
            for column, color in COLORS.items():
                ax.plot(rows["Date"], rows[column].where(rows["employed"].gt(0)), color=color, lw=1.15)
            ax.set_title(f"{code} · {LABELS[code]}" if code != "SIN_MAPEO" else LABELS[code], fontsize=9)
            ax.set_xlim(first, last + pd.offsets.MonthBegin())
            ax.set_ylim(0, 1)
            ax.set_yticks([0, .25, .5, .75, 1])
            ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
            ax.xaxis.set_major_locator(mdates.YearLocator(10))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
            ax.tick_params(axis="x", labelbottom=True)
            current = rows.loc[rows["Date"].eq(last), ["employed", "formal", "informal"]]
            if not current.empty:
                employed, formal, informal = current.iloc[0]
                ax.set_xlabel(f"{last:%Y-%m} · {employed:,.0f} total | {formal:,.0f} F | {informal:,.0f} I", fontsize=7)
        for ax in axes.flat[len(SECTORS):]:
            ax.set_visible(False)
        labels = [("informality_rate", "Informal (I)"), ("formality_rate", "Formal (F)")]
        key_ax = axes.flat[len(SECTORS)]
        key_ax.set_visible(True)
        key_ax.set_axis_off()
        key_ax.legend(handles=[plt.Line2D([], [], color=COLORS[key], label=label) for key, label in labels],
                      loc="center left", title="Monthly rates", fontsize=10)
        notes = [
            "Experimental ICML estimates, not official statistics · 12 analytical groups plus the unclassified residual",
            "Grey: backcast · Gold: provisional · Gaps: no employed people in the sector · Latest-month counts in people",
        ]
        if data["extrapolated_territory"].any():
            notes.append("Extrapolated territory: not in the sectoral training sample.")
        _heading(fig, f"Sectoral formality and informality · {department} · {UNIVERSE_LABEL[universe]}", meta, *notes)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=dpi)
    finally:
        plt.close(fig)
