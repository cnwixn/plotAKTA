"""Generate the synthetic AKTA exports in this folder.

The data are invented - a smooth B-buffer gradient, a flow-through peak, one
elution peak, baseline noise and a fraction series - so the repository never
carries anyone's real run. Regenerate with:

    python examples/make_examples.py
"""

from __future__ import annotations

import math
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent

IMAC_CHANNELS = [
    ("UV 1_280", "ml"),
    ("UV 1_280", "mAU"),
    ("Cond", "ml"),
    ("Cond", "mS/cm"),
    ("Conc B", "ml"),
    ("Conc B", "%"),
    ("Fraction", "ml"),
    ("Fraction", "Fraction"),
]

SEC_CHANNELS = [
    ("UV 1_214", "ml"),
    ("UV 1_214", "mAU"),
    ("UV 1_280", "ml"),
    ("UV 1_280", "mAU"),
    ("Cond", "ml"),
    ("Cond", "mS/cm"),
    ("Conc B", "ml"),
    ("Conc B", "%"),
    ("Fraction", "ml"),
    ("Fraction", "Fraction"),
    ("UV 1_280 Cut", "ml"),
    ("UV 1_280 Cut", "mAU"),
]


def gaussian(x: float, centre: float, width: float, height: float) -> float:
    return height * math.exp(-((x - centre) ** 2) / (2 * width**2))


def build_rows(kind: str, seed: int, peak_at: float, peak_high: float, total_volume: float):
    random.seed(seed)
    step = 0.2
    rows = []
    steps = int(total_volume / step)
    fraction_number = 1
    for index in range(steps + 1):
        volume = round(index * step, 2)

        if kind == "imac":
            gradient = min(100.0, volume / total_volume * 100.0)
            flow_through = gaussian(volume, 6.0, 1.6, 12.0)
        else:
            gradient = 0.0
            flow_through = gaussian(volume, 7.5, 1.1, 9.0)

        elution = gaussian(volume, peak_at, 1.4, peak_high)
        shoulder = gaussian(volume, peak_at + 3.2, 1.0, peak_high * 0.18)
        baseline = 0.9 + 0.06 * volume / 10
        noise = random.uniform(-0.35, 0.35)
        uv = max(0.0, baseline + flow_through + elution + shoulder + noise)

        conductivity = 12.0 + (gradient * 0.22 if kind == "imac" else 0.0)
        fraction_label = ""
        if volume >= peak_at - 4 and volume <= peak_at + 6:
            if index % 5 == 0:
                fraction_label = f"{fraction_number}.{1 + (index % 3)}"
                fraction_number += 1

        cut = uv * 0.0
        if kind == "sec":
            cut = gaussian(volume, peak_at, 0.9, peak_high * 0.75)

        if kind == "imac":
            rows.append(
                [
                    volume,
                    round(uv, 2),
                    volume,
                    round(conductivity, 2),
                    volume,
                    round(gradient, 1),
                    "" if not fraction_label else volume,
                    fraction_label,
                ]
            )
        else:
            rows.append(
                [
                    volume,
                    0.0,
                    volume,
                    round(uv, 2),
                    volume,
                    round(conductivity, 2),
                    volume,
                    round(gradient, 1),
                    "" if not fraction_label else volume,
                    fraction_label,
                    volume,
                    round(cut, 2),
                ]
            )
    return rows


def write_csv(name: str, channels, rows) -> Path:
    path = HERE / name
    lines = ["\t".join(name_ for name_, _ in channels), "\t".join(unit for _, unit in channels)]
    for row in rows:
        lines.append("\t".join(str(cell) for cell in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> None:
    imac_runs = [
        ("imac_run_a.csv", 11, 26.0, 210.0, 70.0),
        ("imac_run_b.csv", 23, 27.5, 150.0, 70.0),
        ("imac_run_c.csv", 37, 30.0, 265.0, 70.0),
    ]
    for name, seed, peak_at, peak_high, total in imac_runs:
        rows = build_rows("imac", seed, peak_at, peak_high, total)
        print("wrote", write_csv(name, IMAC_CHANNELS, rows))

    sec_runs = [
        ("sec_run_a.csv", 53, 13.5, 120.0, 26.0),
        ("sec_run_b.csv", 59, 12.2, 88.0, 26.0),
        ("sec_run_c.csv", 61, 15.0, 160.0, 26.0),
    ]
    for name, seed, peak_at, peak_high, total in sec_runs:
        rows = build_rows("sec", seed, peak_at, peak_high, total)
        print("wrote", write_csv(name, SEC_CHANNELS, rows))


if __name__ == "__main__":
    main()
