"""Reading AKTA exports by channel name instead of column position.

An AKTA export is a tab-separated file with two header rows: the first names the
channel, the second gives its unit. Channels are stored in pairs - a volume
column in mL followed by the measurement - but this module never relies on that
position. Every channel is found by matching the header names and the units, so
an export with re-ordered or additional channels is read correctly, and a
missing channel produces a message that lists the channels the file does have.

Some exports carry an extra leading line (a run name or a blank row) before the
channel names, so the header rows are located, not assumed to be the first two.
"""

from __future__ import annotations

import codecs
from pathlib import Path

import pandas as pd

HEADER_PAIRS = 2
MAX_HEADER_SCAN = 8

# header_tokens must all appear in the name of the volume column; unit_tokens in
# the unit of the value column; exclude_tokens keep one channel from shadowing
# another (UV 280 must not pick up UV 280 Cut).
SERIES_RULES: dict[str, dict[str, list[str]]] = {
    "UV_280": {
        "header_tokens": ["uv", "280"],
        "exclude_tokens": ["cut"],
        "unit_tokens": ["mau"],
    },
    "UV_280_CUT": {
        "header_tokens": ["uv", "280", "cut"],
        "unit_tokens": ["mau"],
    },
    "Cond": {
        "header_tokens": ["cond"],
        "unit_tokens": ["ms/cm", "mscm", "ms / cm"],
    },
    "Conc_B": {
        "header_tokens": ["conc", "b"],
        "unit_tokens": ["%"],
    },
    "Fraction": {
        "header_tokens": ["fraction"],
        "unit_tokens": ["fraction"],
    },
}

CHANNEL_LABELS = {
    "UV_280": "UV 280",
    "UV_280_CUT": "UV 280 Cut",
    "Cond": "Conductivity",
    "Conc_B": "Conc B",
    "Fraction": "Fraction",
}


def normalize_text(value: object) -> str:
    text = "" if pd.isna(value) else str(value)
    return " ".join(text.strip().lower().split())


def _has_all(text: str, tokens: list[str]) -> bool:
    return all(normalize_text(token) in text for token in tokens)


def _has_any(text: str, tokens: list[str]) -> bool:
    return any(normalize_text(token) in text for token in tokens)


def detect_encoding(file_path: Path) -> str:
    with Path(file_path).open("rb") as stream:
        raw = stream.read(10000)

    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"

    # Even-length ASCII can decode as meaningless UTF-16. Without a BOM,
    # look for the encoded tabs of the header before assuming UTF-16.
    if b"\x00" in raw:
        for offset, encoding in ((0, "utf-16-le"), (1, "utf-16-be")):
            if raw[offset::2].count(b"\t") and raw[1 - offset::2].count(b"\x00"):
                return encoding
    try:
        codecs.getincrementaldecoder("utf-8")().decode(raw, final=False)
        return "utf-8"
    except UnicodeDecodeError:
        return "latin-1"


def read_table(file_path: Path) -> pd.DataFrame:
    """Every line of the export as one DataFrame row, cells as text.

    Lines are split by hand rather than by pandas: an export may open with a
    run name (a single field) and its rows need not all have the same width, and
    both of those make a fixed-width CSV parser give up.
    """
    path = Path(file_path)
    encoding = detect_encoding(path)

    try:
        content = path.read_text(encoding=encoding)
    except UnicodeDecodeError:
        if encoding != "utf-8":
            raise ValueError("Invalid or truncated text encoding in the export.") from None
        content = path.read_text(encoding="latin-1")

    content = content.replace("\x00", "")
    rows = [line.split("\t") for line in content.splitlines()]
    if not rows:
        return pd.DataFrame()
    width = max(len(row) for row in rows)
    padded = [row + [""] * (width - len(row)) for row in rows]
    return pd.DataFrame(padded, dtype=object)


def _rows(df: pd.DataFrame, header_row: int) -> tuple[list[str], list[str]]:
    names = [normalize_text(df.iloc[header_row, col]) for col in range(df.shape[1])]
    units = [normalize_text(df.iloc[header_row + 1, col]) for col in range(df.shape[1])]
    return names, units


def locate_channel(df: pd.DataFrame, series: str, header_row: int) -> dict | None:
    """One channel's volume / value pair under a given pair of header rows."""
    rule = SERIES_RULES[series]
    names, units = _rows(df, header_row)
    column_count = df.shape[1]

    volume_columns = [
        col
        for col in range(column_count)
        if units[col].strip("[]() ") == "ml"
        and _has_all(names[col], rule["header_tokens"])
        and not _has_any(names[col], rule.get("exclude_tokens", []))
    ]
    for vol_col in volume_columns:
        # An unnamed adjacent value is common. Never borrow an unrelated
        # channel solely because its units match (e.g. UV 214 versus UV 280).
        candidates = [
            col for col in range(column_count)
            if col != vol_col and _has_any(units[col], rule["unit_tokens"])
            and not _has_any(names[col], rule.get("exclude_tokens", []))
        ]
        same = [col for col in candidates if names[col] == names[vol_col]]
        named = [col for col in candidates if _has_all(names[col], rule["header_tokens"])]
        adjacent = vol_col + 1
        order = same or named
        if adjacent in candidates and (not names[adjacent] or adjacent in order):
            order = [adjacent]
        if len(order) != 1:
            continue
        for data_col in order:
            return {
                "vol_col": vol_col,
                "data_col": data_col,
                "volume_header": _cell(df, header_row, vol_col),
                "volume_unit": _cell(df, header_row + 1, vol_col),
                "value_header": _cell(df, header_row, data_col),
                "value_unit": _cell(df, header_row + 1, data_col),
            }
    return None


def _cell(df: pd.DataFrame, row: int, col: int) -> str:
    value = df.iloc[row, col]
    return "" if pd.isna(value) else str(value).strip()


def describe_table(df: pd.DataFrame, header_row: int) -> str:
    """A readable list of the channels in an export, for error messages."""
    names, units = _rows(df, header_row)
    rows = [
        f"  {index + 1:>2}: {name or '(unnamed)'!r:<30} unit {unit or '(none)'!r}"
        for index, (name, unit) in enumerate(zip(names, units))
    ]
    return "\n".join(rows) if rows else "  (no columns)"


def detect_channels(df: pd.DataFrame, series_names: list[str]) -> tuple[dict[str, dict], int]:
    """Find every requested channel; also return the index of its header row.

    The header rows are located by trying each of the first few rows: an export
    that starts with a run name or a blank line is handled the same way as one
    that starts with the channel names.
    """
    if not series_names:
        raise ValueError("No channels requested.")
    if df.shape[0] < HEADER_PAIRS + 1:
        raise ValueError(
            "The export needs two header rows (channel name, then unit) and at "
            f"least one data row; this file has {df.shape[0]} row(s)."
        )

    limit = min(MAX_HEADER_SCAN, df.shape[0] - HEADER_PAIRS)
    best: tuple[dict[str, dict], int, list[str]] | None = None

    for header_row in range(limit):
        found: dict[str, dict] = {}
        for series in series_names:
            mapping = locate_channel(df, series, header_row)
            if mapping is not None:
                found[series] = mapping
        if len(found) == len(series_names):
            return found, header_row
        if best is None or len(found) > len(best[0]):
            best = (found, header_row, [s for s in series_names if s not in found])

    found, header_row, missing = best  # type: ignore[misc]
    details = []
    for series in missing:
        rule = SERIES_RULES[series]
        wanted = " + ".join(repr(token) for token in rule["header_tokens"])
        units_wanted = " or ".join(repr(token) for token in rule["unit_tokens"])
        details.append(
            f"{CHANNEL_LABELS.get(series, series)}: expected a volume column (unit 'ml') "
            f"named with {wanted}, and a value column in {units_wanted}"
        )
    raise ValueError(
        "These channels are missing from the export:\n  "
        + "\n  ".join(details)
        + f"\nChannels found:\n{describe_table(df, header_row)}"
    )


def _numeric(cells: pd.Series) -> pd.Series:
    # A tab-delimited export can use either a period or a decimal comma.
    values = pd.to_numeric(cells.astype(str).str.replace(",", ".", regex=False), errors="coerce")
    return values.mask(values.isin([float("inf"), float("-inf")]))


def extract_series(df: pd.DataFrame, mapping: dict, series: str, header_row: int) -> pd.DataFrame:
    """The volume / value pair of one channel, starting at the first data row."""
    first = header_row + HEADER_PAIRS
    data = pd.DataFrame(
        {
            f"{series}_Volume": _numeric(df.iloc[first:, mapping["vol_col"]]),
            series: _numeric(df.iloc[first:, mapping["data_col"]]),
        }
    )
    return data.reset_index(drop=True)


def extract_fraction(df: pd.DataFrame, mapping: dict, header_row: int) -> pd.DataFrame:
    first = header_row + HEADER_PAIRS
    fractions = pd.DataFrame(
        {
            "Frac_Volume": _numeric(df.iloc[first:, mapping["vol_col"]]),
            "Frac": df.iloc[first:, mapping["data_col"]],
        }
    ).reset_index(drop=True)
    fractions = fractions.dropna(subset=["Frac", "Frac_Volume"])
    fractions = fractions[fractions["Frac"].astype(str).str.strip() != ""]
    return fractions.reset_index(drop=True)


def mapping_rows(mappings: dict[str, dict]) -> list[dict]:
    """Rows for the data report: where each channel was found."""
    rows = []
    for series, mapping in mappings.items():
        rows.append(
            {
                "Series": CHANNEL_LABELS.get(series, series),
                "Volume column": mapping["volume_header"],
                "Volume unit": mapping["volume_unit"],
                "Value column": mapping["value_header"],
                "Value unit": mapping["value_unit"],
                "Columns (1-based)": f'{mapping["vol_col"] + 1} / {mapping["data_col"] + 1}',
            }
        )
    return rows


def format_channels(mappings: dict[str, dict]) -> str:
    """One log line per channel: what was found and where, readable in the UI."""
    lines = ["Detected channels (by header name):"]
    for series, mapping in mappings.items():
        lines.append(
            f"  {CHANNEL_LABELS.get(series, series):<14} "
            f"{mapping['volume_header']!r} [{mapping['volume_unit']}] -> "
            f"{mapping['value_header']!r} [{mapping['value_unit']}]"
            f"  (columns {mapping['vol_col'] + 1}, {mapping['data_col'] + 1})"
        )
    return "\n".join(lines)
