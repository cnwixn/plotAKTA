"""IMAC chromatogram figures: UV 280 against the Buffer B programme.

Channels are located by their header names and units (see akta_io.py), not by
column position, so a re-ordered export still plots. This module owns the
parameters and the drawing; webapp.py only fills the parameters in and calls it.

    python imac_analysis.py run.csv
    python imac_analysis.py run.csv -o figures --x-max 60 --uv-max 400
"""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path
from typing import Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import akta_io

# None gives a diagnostic overview. Final X_LIMITS starts at 0.0 mL;
# select the upper bound and ELUTION_WINDOW after image/data review.
X_LIMITS: Optional[tuple[float, float]] = None  # mL
UV_Y_LIMITS: Optional[tuple[float, float]] = None  # mAU
FRACTION_LABEL_Y = -0.065  # axes fraction, below the x-axis tick labels
ELUTION_WINDOW: Optional[tuple[float, float]] = None  # verified interval, mL
CONC_B_LIMITS: tuple[float, float] = (0.0, 100.0)  # B-buffer axis, percent

# Every drawing default lives here; the web interface shows the same values and
# can change them per figure.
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
    "uv_color": "#0000ff",
    "conc_b_color": "#ff0000",
    "fraction_color": "darkgreen",
}
STYLE: dict[str, object] = dict(STYLE_DEFAULTS)


def apply_style(**values) -> dict:
    """Update the drawing defaults; unknown keys are an error, not a typo."""
    unknown = set(values) - set(STYLE_DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown figure setting(s): {', '.join(sorted(unknown))}.")
    for key, value in values.items():
        if value is not None:
            STYLE[key] = value
    return dict(STYLE)


def checked_limits(limits: tuple[float, float], name: str) -> tuple[float, float]:
    from math import isfinite

    low, high = map(float, limits)
    if not (isfinite(low) and isfinite(high) and low < high):
        raise ValueError(f"{name} must contain two finite increasing bounds.")
    return low, high


def resolve_limits(limits, automatic, name):
    """Fill a missing bound from the automatic one, then validate the pair."""
    if limits is None:
        return automatic
    low, high = limits
    if low is None:
        low = automatic[0]
    if high is None:
        high = automatic[1]
    return checked_limits((low, high), name)


def local_uv_limits(values: pd.Series) -> tuple[float, float]:
    from math import isfinite

    values = values.dropna()
    values = values[values.map(isfinite)]
    if values.empty:
        raise ValueError("No finite UV samples inside the selected display/scaling window.")
    low = min(float(values.min()), 0.0)
    high = max(float(values.max()), 0.0)
    span = high - low
    padding = 0.08 * (span if span > 0 else max(abs(high), 1.0))
    return low - padding, high + padding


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


def compute_imac_axis_limits(
    processed_data: pd.DataFrame,
    fraction_df: pd.DataFrame,
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    uv = processed_data[["UV_280_Volume", "UV_280"]].dropna()
    uv = uv[uv["UV_280_Volume"] >= 0]
    if uv.empty:
        raise ValueError("No valid non-negative-volume UV samples.")
    uv_max = float(uv["UV_280_Volume"].max())
    automatic_x = (0.0, uv_max)
    if X_LIMITS is None and not fraction_df.empty:
        uv_max = max(uv_max, float(fraction_df["Frac_Volume"].max()))
        automatic_x = (0.0, uv_max + max(uv_max * 0.03, 0.5))
    x_limits = resolve_limits(X_LIMITS, automatic_x, "X_LIMITS")
    if uv[uv["UV_280_Volume"].between(*x_limits)].empty:
        raise ValueError("X_LIMITS contains no UV samples.")
    scale_window = x_limits
    if ELUTION_WINDOW is not None:
        scale_window = checked_limits(ELUTION_WINDOW, "ELUTION_WINDOW")
        if scale_window[0] < x_limits[0] or scale_window[1] > x_limits[1]:
            raise ValueError("ELUTION_WINDOW must lie within X_LIMITS.")
    selected = uv[uv["UV_280_Volume"].between(*scale_window)]["UV_280"]
    automatic_y = local_uv_limits(selected)
    y_limits = resolve_limits(UV_Y_LIMITS, automatic_y, "UV_Y_LIMITS")
    return x_limits, y_limits, checked_limits(CONC_B_LIMITS, "CONC_B_LIMITS")


def add_fraction_markers(ax: plt.Axes, fraction_df: pd.DataFrame, show_labels: bool = False, x_limits=None) -> None:
    if x_limits is not None:
        fraction_df = fraction_df[fraction_df["Frac_Volume"].between(*x_limits)]
    colour = str(STYLE["fraction_color"])
    for volume in fraction_df["Frac_Volume"]:
        ax.axvline(
            x=volume,
            color=colour,
            linestyle="-",
            alpha=0.8,
            ymin=0.005,
            ymax=0.01,
            clip_on=False,
        )

    if show_labels:
        for _, row in fraction_df.iterrows():
            volume = row["Frac_Volume"]
            label = str(row["Frac"])
            if label.endswith(".1") or label.endswith(".7"):
                ax.text(
                    volume,
                    FRACTION_LABEL_Y,
                    label,
                    transform=ax.get_xaxis_transform(),
                    rotation=45,
                    verticalalignment="top",
                    horizontalalignment="center",
                    fontsize=float(STYLE["tick_size"]) * 0.7,
                    color=colour,
                    bbox={
                        "facecolor": "white",
                        "alpha": 0,
                        "pad": 1,
                        "edgecolor": "none",
                        "boxstyle": "round",
                    },
                )


def export_dataframe_outputs(
    file_path: Path,
    output_dir: Path,
    raw_df: pd.DataFrame,
    processed_data: pd.DataFrame,
    fraction_df: pd.DataFrame,
    detected_mapping: dict[str, dict],
) -> list[str]:
    html_report = Path(output_dir) / f"{file_path.stem}_data_report.html"
    raw_head20 = raw_df.head(20).copy()
    raw_head20.insert(0, "Row", range(1, len(raw_head20) + 1))
    processed_head20 = processed_data.head(20)
    channels_df = pd.DataFrame(akta_io.mapping_rows(detected_mapping))
    fraction_mapping_df = (
        pd.DataFrame([detected_mapping["Fraction"]])
        if "Fraction" in detected_mapping
        else pd.DataFrame([{"note": "this export has no Fraction channel"}])
    )
    channel_summary = ", ".join(
        f"{akta_io.CHANNEL_LABELS.get(key, key)} #{value['vol_col'] + 1}"
        for key, value in detected_mapping.items()
    )

    report_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{escape(file_path.stem)} Data Report</title>
  <style>
    body {{
      font-family: Arial, sans-serif;
      margin: 24px;
      line-height: 1.4;
    }}
    h1, h2 {{
      margin-bottom: 12px;
    }}
    .meta {{
      margin-bottom: 24px;
      padding: 12px 16px;
      background: #f5f5f5;
      border-radius: 8px;
    }}
    .table-wrap {{
      overflow-x: auto;
      margin-bottom: 32px;
    }}
    table {{
      border-collapse: collapse;
      width: 100%;
      font-size: 12px;
    }}
    th, td {{
      border: 1px solid #d0d0d0;
      padding: 6px 8px;
      text-align: right;
      white-space: nowrap;
    }}
    th {{
      background: #efefef;
    }}
    td:first-child, th:first-child {{
      text-align: left;
    }}
  </style>
</head>
<body>
  <h1>{escape(file_path.stem)} Data Report</h1>
  <div class="meta">
    <div><strong>Source CSV:</strong> {escape(file_path.name)}</div>
    <div><strong>Processed rows:</strong> {len(processed_data)}</div>
    <div><strong>Fraction rows:</strong> {len(fraction_df)}</div>
    <div><strong>Channels detected by header name:</strong> {escape(channel_summary)}</div>
  </div>
  <h2>Detected channels</h2>
  <div class="table-wrap">
    {channels_df.to_html(index=False, classes="dataframe", border=0)}
  </div>
  <h2>Fraction channel</h2>
  <div class="table-wrap">
    {fraction_mapping_df.to_html(index=False, classes="dataframe", border=0)}
  </div>
  <h2>Raw header rows and first data rows</h2>
  <div class="table-wrap">
    {raw_head20.to_html(index=False, classes="dataframe", border=0)}
  </div>
  <h2>Processed Data Head 20</h2>
  <div class="table-wrap">
    {processed_head20.to_html(index=False, classes="dataframe", border=0)}
  </div>
  <h2>Fraction Data</h2>
  <div class="table-wrap">
    {fraction_df.to_html(index=False, classes="dataframe", border=0)}
  </div>
</body>
</html>
"""
    html_report.write_text(report_html, encoding="utf-8")

    return [html_report.name]


def plot_imac_figure(
    processed_data: pd.DataFrame,
    fraction_df: pd.DataFrame,
    output_path: Path,
    show_labels: bool = False,
) -> None:
    fig, ax1 = plt.subplots(figsize=(float(STYLE["width"]), float(STYLE["height"])))
    x_limits, y1_limits, y2_limits = compute_imac_axis_limits(processed_data, fraction_df)

    ax1.set_ylabel("UV 280 (mAU)", color="black")
    ax1.plot(
        processed_data["UV_280_Volume"],
        processed_data["UV_280"],
        color=str(STYLE["uv_color"]),
        label="UV 280 (mAU)",
    )
    ax1.tick_params(axis="y", labelcolor="black")

    ax2 = ax1.twinx()
    ax2.set_ylabel("Conc B (%)", color="black")
    ax2.plot(
        processed_data["Conc_B_Volume"],
        processed_data["Conc_B"],
        color=str(STYLE["conc_b_color"]),
        label="Conc B (%)",
    )
    ax2.tick_params(axis="y", labelcolor="black")

    add_fraction_markers(ax1, fraction_df, show_labels, x_limits)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(
        lines1 + lines2,
        labels1 + labels2,
        loc="lower left",
        bbox_to_anchor=(0.0, 1.02),
        borderaxespad=0,
        framealpha=0.5,
        frameon=True,
        edgecolor="black",
    )

    if STYLE["grid"]:
        ax1.grid(axis="y", linestyle="--", alpha=0.7)
    ax1.grid(axis="x", visible=False)
    ax1.set_xlim(*x_limits)
    ax1.set_ylim(*y1_limits)
    ax2.set_ylim(*y2_limits)

    ax1.set_xlabel("Volume (mL)", labelpad=42)
    plt.subplots_adjust(bottom=0.34)

    fig.savefig(output_path, dpi=int(STYLE["dpi"]), bbox_inches="tight")
    plt.close(fig)


def log_message(message: str, log_lines: list[str]) -> None:
    print(message)
    log_lines.append(message)


def analyse_file(file_path: Path, log_lines: list[str], output_dir: Optional[Path] = None) -> None:
    out_dir = Path(output_dir) if output_dir else file_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    log_message(f"Processing: {file_path.name}", log_lines)
    raw_df = akta_io.read_table(file_path)
    detected_mapping, header_row = akta_io.detect_channels(raw_df, ["UV_280", "Cond", "Conc_B"])
    fraction_mapping = akta_io.locate_channel(raw_df, "Fraction", header_row)
    channels = dict(detected_mapping)
    if fraction_mapping is not None:
        channels["Fraction"] = fraction_mapping

    processed_data = pd.DataFrame()
    for series in detected_mapping:
        data = akta_io.extract_series(raw_df, detected_mapping[series], series, header_row)
        processed_data[f"{series}_Volume"] = data[f"{series}_Volume"]
        processed_data[series] = data[series]
    processed_data = processed_data.dropna(how="all").reset_index(drop=True)

    if fraction_mapping is not None:
        fraction_df = akta_io.extract_fraction(raw_df, fraction_mapping, header_row)
    else:
        fraction_df = pd.DataFrame(columns=["Frac_Volume", "Frac"])

    exported_files = export_dataframe_outputs(
        file_path,
        out_dir,
        raw_df,
        processed_data,
        fraction_df,
        channels,
    )
    log_message(f"Header row: {header_row + 1} (names), {header_row + 2} (units)", log_lines)
    log_message(akta_io.format_channels(channels), log_lines)

    x_range, y_range, _ = compute_imac_axis_limits(processed_data, fraction_df)
    log_message(f"Display x (mL): {x_range}; UV y (mAU): {y_range}; elution window (mL): {ELUTION_WINDOW}", log_lines)
    style_plot()
    plot_imac_figure(processed_data, fraction_df, out_dir / f"{file_path.stem}.jpg", show_labels=False)
    plot_imac_figure(processed_data, fraction_df, out_dir / f"{file_path.stem}_noted.jpg", show_labels=True)

    log_message(f"Saved: {file_path.stem}.jpg", log_lines)
    log_message(f"Saved: {file_path.stem}_noted.jpg", log_lines)
    for exported_file in exported_files:
        log_message(f"Saved: {exported_file}", log_lines)


def main(target_dir: Optional[str] = None, files: Optional[list[str]] = None) -> None:
    if files:
        csv_files = [Path(item).expanduser().resolve() for item in files]
        directory = csv_files[0].parent
    else:
        directory = Path(target_dir) if target_dir else Path(__file__).resolve().parent
        csv_files = sorted(directory.glob("*.csv"))
    log_lines: list[str] = []
    log_path = directory / "log.md"

    try:
        if not csv_files:
            raise FileNotFoundError(f"No csv files were found in {directory}.")

        log_message(f"Detected {len(csv_files)} csv files.", log_lines)
        for csv_file in csv_files:
            analyse_file(csv_file, log_lines)

        log_message("All processing completed.", log_lines)
    except Exception as error:
        log_message(f"ERROR: {type(error).__name__}: {error}", log_lines)
        raise
    finally:
        if directory.is_dir():
            log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Plot an AKTA IMAC run exported as a tab-separated CSV."
    )
    parser.add_argument("csv", nargs="?", help="CSV to plot; without it every CSV beside this script is used")
    parser.add_argument("-o", "--outdir", help="output folder (default: the CSV folder)")
    parser.add_argument("--x-min", type=float, help="volume axis start in mL")
    parser.add_argument("--x-max", type=float, help="volume axis end in mL")
    parser.add_argument("--uv-min", type=float, help="UV axis minimum in mAU")
    parser.add_argument("--uv-max", type=float, help="UV axis maximum in mAU")
    parser.add_argument("--elution-min", type=float, help="elution window start in mL (UV scaling)")
    parser.add_argument("--elution-max", type=float, help="elution window end in mL (UV scaling)")
    parser.add_argument("--b-min", type=float, help="B-buffer axis minimum in percent")
    parser.add_argument("--b-max", type=float, help="B-buffer axis maximum in percent")
    parser.add_argument("--fraction-label-y", type=float, help="fraction label offset in axes fraction")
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


def _pair(low, high, name):
    """One-sided bounds are allowed; the missing side stays automatic."""
    if low is None and high is None:
        return None
    return (low, high)


def _window(low, high, name):
    if low is None and high is None:
        return None
    if low is None or high is None:
        raise SystemExit(f"{name}: give both bounds or neither.")
    return checked_limits((low, high), name)


def cli(argv=None):
    global X_LIMITS, UV_Y_LIMITS, FRACTION_LABEL_Y, ELUTION_WINDOW, CONC_B_LIMITS
    args = build_parser().parse_args(argv)

    X_LIMITS = _pair(args.x_min, args.x_max, "Volume range")
    UV_Y_LIMITS = _pair(args.uv_min, args.uv_max, "UV range")
    ELUTION_WINDOW = _window(args.elution_min, args.elution_max, "Elution window")
    if ELUTION_WINDOW is not None and X_LIMITS is not None and (
        ELUTION_WINDOW[0] < X_LIMITS[0] or ELUTION_WINDOW[1] > X_LIMITS[1]
    ):
        raise SystemExit("The elution window must lie inside the volume range.")
    if args.b_min is not None or args.b_max is not None:
        CONC_B_LIMITS = _window(args.b_min, args.b_max, "Conc B range")
    if args.fraction_label_y is not None:
        FRACTION_LABEL_Y = args.fraction_label_y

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

    if args.csv:
        csv_path = Path(args.csv).expanduser().resolve()
        if not csv_path.is_file():
            raise SystemExit(f"CSV not found: {csv_path}")
        out_dir = Path(args.outdir).expanduser().resolve() if args.outdir else csv_path.parent
        log_lines = []
        try:
            analyse_file(csv_path, log_lines, out_dir)
            log_message("All processing completed.", log_lines)
        finally:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "log.md").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    else:
        main(args.outdir)


if __name__ == "__main__":
    cli()
