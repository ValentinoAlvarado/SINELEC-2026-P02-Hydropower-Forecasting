"""Parse COES SICOES meter HTML while preserving unverified interval semantics."""
from __future__ import annotations
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
import pandas as pd

class SICOESHTMLParseError(ValueError):
    """Raised when the response table cannot be identified unambiguously."""

_TIME = re.compile(r"^\s*(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[-–]\s*(?:[01]?\d|2[0-3]):[0-5]\d)?\s*$")
_ALIASES = {
    "measurement_date": {"fecha", "fecha medicion", "fecha de medicion", "medifecha"},
    "measurement_point": {"punto de medicion", "punto medicion", "medidor", "punto", "ptomedicodi"},
    "company": {"empresa", "razon social"},
    "central": {"central"},
    "unit": {"unidad", "unidad de generacion", "unidad generadora"},
    "total_energy_active_mwh": {"total energia activa (mwh)", "total energia activa", "energia activa total (mwh)"},
}

def _norm(value: object) -> str:
    text = str(value).strip().casefold()
    text = text.replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
    return re.sub(r"\s+", " ", text)

def parse_localized_number(raw: object):
    """Parse COES localized numbers without destroying grouping/decimal marks.

    When both separators occur, the rightmost separator is treated as the
    decimal mark and the other as a grouping mark. A comma-only value uses
    decimal-comma convention. A dot-only value retains decimal-point convention.
    """
    if raw is None or pd.isna(raw):
        return pd.NA
    value = str(raw).strip().replace("\u00a0", "").replace(" ", "")
    if not value:
        return pd.NA
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        value = value.replace(",", ".")
    return pd.to_numeric(value, errors="coerce")


def _parse_localized_number(raw: object):
    """Backward-compatible alias for the shared localized-number parser."""
    return parse_localized_number(raw)

class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._table = False
        self._row = None
        self._cell = None
        self._tag = ""

    def handle_starttag(self, tag, attrs):
        tag = tag.casefold()
        if tag == "table":
            self._table = True
            self.tables.append([])
        elif self._table and tag == "tr":
            self._row = []
        elif self._table and tag in {"th", "td"} and self._row is not None:
            self._cell = []
            self._tag = tag
        elif self._cell is not None and tag == "br":
            self._cell.append(" ")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        tag = tag.casefold()
        if tag in {"th", "td"} and self._cell is not None and self._row is not None:
            self._row.append((self._tag, " ".join("".join(self._cell).split())))
            self._cell = None
            self._tag = ""
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.tables[-1].append(self._row)
            self._row = None
        elif tag == "table":
            self._table = False
            self._row = None
            self._cell = None

def _read_text(source):
    if isinstance(source, Path):
        return source.read_text(encoding="utf-8", errors="replace")
    candidate = str(source)
    if "<" not in candidate and Path(candidate).is_file():
        return Path(candidate).read_text(encoding="utf-8", errors="replace")
    return candidate

def is_empty_measurement_page(source: str | Path, *, expected_intervals: int = 96) -> bool:
    """Return True only for a recognized 96-slot table with aggregate footer but no meter rows.

    A login/error page or unknown table is not considered an empty terminal page.
    This is a portal pagination terminator observation, not a row-count proof.
    """
    parser = _TableParser()
    parser.feed(_read_text(source))
    candidates = []
    for table in parser.tables:
        header_index = next(
            (i for i, row in enumerate(table) if any(tag == "th" for tag, _ in row)),
            None,
        )
        if header_index is None:
            continue
        headers = [value for _, value in table[header_index]]
        interval_indexes = [i for i, name in enumerate(headers) if _TIME.match(name)]
        if len(interval_indexes) != expected_intervals:
            continue
        rows = [
            [value for _, value in row]
            for row in table[header_index + 1:]
            if any(tag == "td" for tag, _ in row)
        ]
        has_meter_data = False
        for row in rows:
            first_cell = _norm(row[0]) if row else ""
            if first_cell.startswith("total "):
                continue
            if any(str(value).strip() for value in row):
                has_meter_data = True
                break
        candidates.append(not has_meter_data)
    return len(candidates) == 1 and candidates[0]


def parse_sicoes_meter_html(source: str | Path, *, expected_intervals: int = 96) -> pd.DataFrame:
    """Return one record per displayed interval; values remain semantically raw."""
    parser = _TableParser()
    parser.feed(_read_text(source))
    candidates = []
    for table in parser.tables:
        header_index = next((i for i, row in enumerate(table) if any(tag == "th" for tag, _ in row)), None)
        if header_index is None:
            continue
        headers = [value for _, value in table[header_index]]
        rows = [[value for _, value in row] for row in table[header_index + 1:] if any(tag == "td" for tag, _ in row)]
        indexes = [i for i, name in enumerate(headers) if _TIME.match(name)]
        if len(indexes) == expected_intervals and rows:
            candidates.append((headers, rows, indexes))
    if len(candidates) != 1:
        raise SICOESHTMLParseError(f"Expected exactly one table with {expected_intervals} time columns; found {len(candidates)}")
    headers, rows, interval_indexes = candidates[0]
    normalized = [_norm(name) for name in headers]
    positions = {}
    for field, aliases in _ALIASES.items():
        matches = [i for i, name in enumerate(normalized) if name in aliases]
        if matches:
            positions[field] = matches[0]
    missing = {"measurement_date", "measurement_point"} - positions.keys()
    if missing:
        raise SICOESHTMLParseError(f"Required identity columns not found: {sorted(missing)}")
    records = []
    for row_number, row in enumerate(rows, start=1):
        # SICOES appends aggregate footer rows (TOTAL ENERGÍA, TOTAL
        # POTENCIA MÁXIMA/MÍNIMA) with colspan cells. They are not meter
        # observations and therefore must be excluded before width checks.
        first_cell = _norm(row[0]) if row else ""
        if first_cell.startswith("total "):
            continue
        if len(row) != len(headers):
            raise SICOESHTMLParseError(f"Data row {row_number} has {len(row)} cells; header has {len(headers)}")
        base = {field: row[index] for field, index in positions.items()}
        point_header = headers[positions["measurement_point"]].strip()
        point_header_normalized = normalized[positions["measurement_point"]]
        base["measurement_point_source_header"] = point_header
        base["measurement_point_identifier_type"] = (
            "EXPLICIT_PTOMEDICODI_HEADER"
            if point_header_normalized == "ptomedicodi"
            else "PORTAL_POINT_LABEL_IDENTIFIER_UNVERIFIED"
        )
        for index in interval_indexes:
            raw = row[index].strip()
            value = _parse_localized_number(raw)
            records.append({**base, "interval_label": headers[index].strip(),
                "raw_interval_value": value, "raw_interval_text": raw,
                "source_row_number": row_number, "source_column_number": index + 1})
    result = pd.DataFrame.from_records(records)
    if result.empty:
        raise SICOESHTMLParseError("The identified SICOES table contains no data rows")
    return result

def parse_sicoes_meter_pages(paths: Iterable[str | Path]) -> pd.DataFrame:
    """Parse preserved pages and retain page/file provenance."""
    frames = []
    for page_number, path in enumerate(paths, start=1):
        frame = parse_sicoes_meter_html(Path(path))
        frame.insert(0, "source_page_number", page_number)
        frame.insert(1, "source_file", Path(path).name)
        frames.append(frame)
    if not frames:
        raise SICOESHTMLParseError("No HTML page paths were supplied")
    return pd.concat(frames, ignore_index=True)
