"""Overlay several AKTA runs in one figure: UV 280 of every run in its own colour.

Useful to compare repeats, columns or loading amounts side by side. The channels
are located by header name (akta_io.py), so each run may come from a slightly
different export layout. Two figures are written: the clean overlay and an
annotated one with the fraction numbers of every run under the axis.

    python overlay_analysis.py run1.csv run2.csv run3.csv -o figures
    python overlay_analysis.py runs/*.csv --normalise --x-max 30
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import akta_io

# Colour-blind friendly enough, and distinguishable when printed in greyscale.
PALETTE = [
    "#1f77b4",
    "#d62728",
    "#2ca02c",
    "#ff7f0e",
    "#7b4fa8",
    "#8c564b",
    "#e377c2",
    "#17becf",
    "#6b7a1f",
    "#555555",
]

STYLE_DEFAULTS: dict[str, object] = {
    "font_family": "Arial",
    "font_size": 26.0,
    "tick_size": 20.0,
    "legend_size": 20.0,
    "line_width": 3.5,
    "dpi": 300,
    "width": 12.0,
    "height": 10.0,
    "grid": True,
}
STYLE: dict[str, object] = dict(STYLE_DEFAULTS)

X_LIMITS: Optional[tuple[float, float]] = None
UV_Y_LIMITS: Optional[tuple[float, float]] = None
NORMALISE = False
FRACTION_LABEL_Y = -0.065


def apply_style(**values) -> dict:
    unknown = set(values) - set(STYLE_DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown figure setting(s): {', '.join(sorted(unknown))}.")
    for key, value in values.items():
        if value is not None:
            STYLE[key] = value
    return dict(STYLE)


def style_plot() -> None:
    plt.rcParams.update(
        {
            "font.family": STYLE["font_family"],
            "font.weight": "bold",
            "axes.labelweight": "bold",
            "font.size": STYLE["font_size"],
            "axes.labelsize": STYLE["font_size"],
            "xtick.labelsize": STYLE["tick_size"],
            "ytick.labelsize": STYLE["tick_size"],
            "legend.fontsize": STYLE["legend_size"],
            "lines.linewidth": STYLE["line_width"],
        }
    )


def load_trace(file_path: Path) -> tuple[str, pd.DataFrame, pd.DataFrame]:
    """One run: its UV 280 trace and its fraction channel (empty when absent)."""
    path = Path(file_path)
    frame = akta_io.read_table(path)
    mapping, header_row = akta_io.detect_channels(frame, ["UV_280"])
    trace = akta_io.extract_series(frame, mapping["UV_280"], "UV_280", header_row).dropna()
    if trace.empty:
        raise ValueError(f"{path.name}: the UV 280 channel has no numeric samples.")

    fraction_mapping = akta_io.locate_channel(frame, "Fraction", header_row)
    if fraction_mapping is not None:
        fractions = akta_io.extract_fraction(frame, fraction_mapping, header_row)
    else:
        fractions = pd.DataFrame(columns=["Frac_Volume", "Frac"])
    return path.stem, trace, fractions


def _limits(traces: list[tuple[str, pd.DataFrame, pd.DataFrame]]) -> tuple[tuple[float, float], tuple[float, float]]:
    from math import isfinite

    volumes = pd.concat([trace["UV_280_Volume"] for _, trace, _ in traces], ignore_index=True)
    values = pd.concat([trace["UV_280"] for _, trace, _ in traces], ignore_index=True)
    volumes = volumes[volumes.map(isfinite)]
    values = values[values.map(isfinite)]
    if volumes.empty:
        raise ValueError("No finite UV samples to plot.")

    if X_LIMITS is not None:
        x_low, x_high = X_LIMITS
        x_low = float(volumes.min()) if x_low is None else x_low
        x_high = float(volumes.max()) if x_high is None else x_high
    else:
        x_low, x_high = 0.0, float(volumes.max())
    if not x_low < x_high:
        raise ValueError("The volume range must contain two increasing bounds.")

    if NORMALISE:
        y_low, y_high = 0.0, 1.05
        if UV_Y_LIMITS is not None and UV_Y_LIMITS[0] is not None:
            y_low = float(UV_Y_LIMITS[0])
        if UV_Y_LIMITS is not None and UV_Y_LIMITS[1] is not None:
            y_high = float(UV_Y_LIMITS[1])
    else:
        y_low = min(float(values.min()), 0.0)
        y_high = max(float(values.max()), 0.0)
        span = y_high - y_low
        padding = 0.08 * (span if span > 0 else max(abs(y_high), 1.0))
        y_low, y_high = y_low - padding, y_high + padding
        if UV_Y_LIMITS is not None:
            y_low = y_low if UV_Y_LIMITS[0] is None else float(UV_Y_LIMITS[0])
            y_high = y_high if UV_Y_LIMITS[1] is None else float(UV_Y_LIMITS[1])
    if not y_low < y_high:
        raise ValueError("The UV range must contain two increasing bounds.")
    return (x_low, x_high), (y_low, y_high)


def _colour(index: int, colours: Optional[list[str]]) -> str:
    if colours and index < len(colours):
        return colours[index]
    return PALETTE[index % len(PALETTE)]


def add_fraction_marks(
    ax: plt.Axes,
    fractions: pd.DataFrame,
    index: int,
    colour: str,
    show_labels: bool,
    x_limits: tuple[float, float],
) -> None:
    """Each run keeps its own row of ticks, so the runs stay distinguishable."""
    if fractions.empty:
        return
    inside = fractions[fractions["Frac_Volume"].between(*x_limits)]
    band_bottom = 0.004 + 0.008 * index
    band_top = band_bottom + 0.006
    for volume in inside["Frac_Volume"]:
        ax.axvline(
            x=volume,
            color=colour,
            linestyle="-",
            alpha=0.85,
            ymin=band_bottom,
            ymax=band_top,
            clip_on=False,
        )

    if not show_labels:
        return
    label_y = FRACTION_LABEL_Y - 0.045 * index
    for _, row in inside.iterrows():
        label = str(row["Frac"])
        if not (label.endswith(".1") or label.endswith(".7")):
            continue
        ax.text(
            row["Frac_Volume"],
            label_y,
            label,
            transform=ax.get_xaxis_transform(),
            rotation=45,
            verticalalignment="top",
            horizontalalignment="center",
            fontsize=float(STYLE["tick_size"]) * 0.45,
            color=colour,
        )


def plot_overlay(
    traces: list[tuple[str, pd.DataFrame, pd.DataFrame]],
    output_path: Path,
    labels: Optional[list[str]] = None,
    colours: Optional[list[str]] = None,
    show_labels: bool = False,
) -> None:
    x_limits, y_limits = _limits(traces)
    fig, ax = plt.subplots(figsize=(float(STYLE["width"]), float(STYLE["height"])))

    for index, (stem, trace, fractions) in enumerate(traces):
        label = labels[index] if labels and index < len(labels) else stem
        colour = _colour(index, colours)
        values = trace["UV_280"]
        if NORMALISE:
            peak = float(values.abs().max())
            if peak > 0:
                values = values / peak
        ax.plot(trace["UV_280_Volume"], values, color=colour, label=label)
        add_fraction_marks(ax, fractions, index, colour, show_labels, x_limits)

    columns = 1 if len(traces) <= 4 else 2
    ax.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.02),
        ncol=columns,
        borderaxespad=0,
        framealpha=0.5,
        frameon=True,
        edgecolor="black",
    )
    if STYLE["grid"]:
        ax.grid(axis="y", linestyle="--", alpha=0.7)
    ax.grid(axis="x", visible=False)
    ax.set_xlim(*x_limits)
    ax.set_ylim(*y_limits)
    # Annotated overlays stack one row of fraction labels per run, so the axis
    # label moves down to keep clear of them.
    label_pad = 42 if not show_labels else 42 + 16 * max(0, len(traces) - 1)
    ax.set_xlabel("Volume (mL)", labelpad=label_pad)
    ax.set_ylabel("UV 280, normalised" if NORMALISE else "UV 280 (mAU)")
    plt.subplots_adjust(bottom=0.34)

    fig.savefig(output_path, dpi=int(STYLE["dpi"]), bbox_inches="tight")
    plt.close(fig)


def summarise(
    traces: list[tuple[str, pd.DataFrame, pd.DataFrame]],
    labels: Optional[list[str]] = None,
) -> list[str]:
    lines = []
    for index, (stem, trace, fractions) in enumerate(traces):
        label = labels[index] if labels and index < len(labels) else stem
        peak_index = trace["UV_280"].astype(float).idxmax()
        peak = float(trace.loc[peak_index, "UV_280"])
        volume = float(trace.loc[peak_index, "UV_280_Volume"])
        line = f"{label}: peak UV {peak:.2f} mAU at {volume:.2f} mL"
        if not fractions.empty:
            line += f", {len(fractions)} fractions"
        lines.append(line)
    return lines


def build_parser():
    parser = argparse.ArgumentParser(
        description="Overlay the UV 280 trace of several AKTA exports in one figure."
    )
    parser.add_argument("csv", nargs="+", help="AKTA CSV exports to overlay, in drawing order")
    parser.add_argument("-o", "--outdir", help="output folder (default: folder of the first CSV)")
    parser.add_argument("--out", help="output file name (default: overlay.jpg)")
    parser.add_argument("--labels", help="comma separated legend labels, in file order")
    parser.add_argument("--colors", help="comma separated hex colours, in file order")
    parser.add_argument("--normalise", action="store_true", help="scale each trace to its own maximum")
    parser.add_argument("--x-min", type=float, help="volume axis start in mL")
    parser.add_argument("--x-max", type=float, help="volume axis end in mL")
    parser.add_argument("--uv-min", type=float, help="UV axis minimum in mAU")
    parser.add_argument("--uv-max", type=float, help="UV axis maximum in mAU")
    parser.add_argument("--dpi", type=int, help="figure resolution (default: 300)")
    parser.add_argument("--width", type=float, help="figure width in inches (default: 12)")
    parser.add_argument("--height", type=float, help="figure height in inches (default: 10)")
    parser.add_argument("--font-family", help="font family (default: Arial)")
    parser.add_argument("--font-size", type=float, help="axis label size in points (default: 26)")
    parser.add_argument("--tick-size", type=float, help="tick label size in points (default: 20)")
    parser.add_argument("--legend-size", type=float, help="legend text size in points (default: 20)")
    parser.add_argument("--line-width", type=float, help="plot line width (default: 3.5)")
    parser.add_argument("--no-grid", action="store_true", help="draw the figure without the horizontal grid")
    return parser


def _split(text: Optional[str]) -> Optional[list[str]]:
    if not text:
        return None
    parts = [part.strip() for part in text.split(",")]
    return [part for part in parts if part] or None


def cli(argv=None):
    global X_LIMITS, UV_Y_LIMITS, NORMALISE
    args = build_parser().parse_args(argv)

    X_LIMITS = None if args.x_min is None and args.x_max is None else (args.x_min, args.x_max)
    UV_Y_LIMITS = None if args.uv_min is None and args.uv_max is None else (args.uv_min, args.uv_max)
    NORMALISE = bool(args.normalise)

    apply_style(
        font_family=args.font_family,
        font_size=args.font_size,
        tick_size=args.tick_size,
        legend_size=args.legend_size,
        line_width=args.line_width,
        dpi=args.dpi,
        width=args.width,
        height=args.height,
        grid=False if args.no_grid else None,
    )

    paths = [Path(item).expanduser().resolve() for item in args.csv]
    for path in paths:
        if not path.is_file():
            raise SystemExit(f"CSV not found: {path}")

    traces = [load_trace(path) for path in paths]
    out_dir = Path(args.outdir).expanduser().resolve() if args.outdir else paths[0].parent
    out_dir.mkdir(parents=True, exist_ok=True)
    base = Path(args.out or "overlay.jpg")
    clean = out_dir / base.name
    noted = out_dir / f"{base.stem}_noted{base.suffix}"

    labels = _split(args.labels)
    colours = _split(args.colors)
    style_plot()
    plot_overlay(traces, clean, labels, colours, show_labels=False)
    plot_overlay(traces, noted, labels, colours, show_labels=True)

    lines = [f"Overlaid {len(traces)} runs."] + summarise(traces, labels) + [
        f"Saved: {clean.name}",
        f"Saved: {noted.name}",
    ]
    for line in lines:
        print(line)
    (out_dir / "overlay_log.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cli()
