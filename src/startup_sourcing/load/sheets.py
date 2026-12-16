"""Load: upsert scored records into a Google Sheet.

The sheet is an output, never the source of truth. Each run reads what is
there, merges the new records in by key (normalized domain, else normalized
name), sorts by fit score and writes the table back. Running the same input
twice produces the same sheet.

The merge is a pure function (`merge_rows`), so it is tested without Google.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from startup_sourcing.models import Record
from startup_sourcing.transform.normalize import normalize_domain, normalize_name

log = logging.getLogger(__name__)

HEADER = [
    "Name",
    "Fit Score",
    "Top Theme",
    "Domain",
    "URL",
    "Description",
    "Collected At",
    "Source",
]
COLUMN_WIDTHS_PX = [220, 80, 110, 160, 260, 480, 170, 110]
_COL = {name: i for i, name in enumerate(HEADER)}

Row = list[Any]


# --- pure upsert --------------------------------------------------------------


def record_to_row(r: Record) -> Row:
    return [
        r.name,
        r.fit_score if r.fit_score is not None else "",
        r.top_theme or "",
        r.domain_normalized or "",
        r.url or "",
        r.description or "",
        r.collected_at.isoformat(),
        r.source,
    ]


def row_key(row: Sequence[Any]) -> str:
    """Same identity rule as `Record.key`, computed from a sheet row."""
    domain = normalize_domain(str(row[_COL["Domain"]]))
    if domain:
        return f"domain:{domain}"
    return f"name:{normalize_name(str(row[_COL['Name']]))}"


def _clean_existing(row: Sequence[Any]) -> Row:
    """Pad short rows and turn the score text Sheets gives back into a number."""
    out = [*row, *[""] * (len(HEADER) - len(row))][: len(HEADER)]
    score = out[_COL["Fit Score"]]
    if isinstance(score, str) and score.strip():
        out[_COL["Fit Score"]] = float(score)
    return out


def _sort_key(row: Row) -> tuple:
    score = row[_COL["Fit Score"]]
    has_score = isinstance(score, int | float)
    return (not has_score, -(score if has_score else 0), str(row[_COL["Name"]]).casefold())


@dataclass(frozen=True)
class MergeResult:
    rows: list[Row]
    inserted: int
    updated: int


def merge_rows(existing: Iterable[Sequence[Any]], records: Iterable[Record]) -> MergeResult:
    """Upsert `records` into `existing` rows (header excluded) and sort.

    A record replaces the row with the same key; rows not in this run are kept.
    """
    by_key: dict[str, Row] = {}
    for row in existing:
        if not any(str(c).strip() for c in row):
            continue  # ignore blank lines
        clean = _clean_existing(row)  # Sheets drops trailing empty cells; pad first
        by_key[row_key(clean)] = clean
    inserted = updated = 0
    for r in records:
        key = r.key
        if key in by_key:
            updated += 1
        else:
            inserted += 1
        by_key[key] = record_to_row(r)
    rows = sorted(by_key.values(), key=_sort_key)
    return MergeResult(rows=rows, inserted=inserted, updated=updated)


# --- sheet I/O ------------------------------------------------------------------


class SheetClient(Protocol):
    def read_all(self) -> list[list[Any]]: ...

    def write_all(self, rows: list[list[Any]]) -> None:
        """Replace the whole table (header included) with `rows`."""
        ...

    def apply_formatting(self) -> None: ...


@dataclass(frozen=True)
class LoadStats:
    inserted: int
    updated: int
    total_rows: int
    formatted: bool


class SheetHeaderMismatch(RuntimeError):
    pass


def upsert(client: SheetClient, records: Iterable[Record]) -> LoadStats:
    values = client.read_all()
    first_run = not values or not any(str(c).strip() for c in values[0])
    if not first_run and [str(c) for c in values[0]] != HEADER:
        raise SheetHeaderMismatch(
            f"sheet header is {values[0]!r}, expected {HEADER!r}; refusing to overwrite. "
            "Point GOOGLE_WORKSHEET at an empty or pipeline-owned tab."
        )
    merged = merge_rows(values[1:] if values else [], records)
    client.write_all([HEADER, *merged.rows])
    if first_run:
        client.apply_formatting()
    return LoadStats(merged.inserted, merged.updated, len(merged.rows), first_run)


class GoogleSheetClient:
    """gspread-backed SheetClient using a service account."""

    def __init__(self, service_account_file: Path, sheet_id: str, worksheet: str):
        import gspread

        if not service_account_file.exists():
            raise FileNotFoundError(f"service account file not found: {service_account_file}")
        gc = gspread.service_account(filename=str(service_account_file))
        self._spreadsheet = gc.open_by_key(sheet_id)
        try:
            self._ws = self._spreadsheet.worksheet(worksheet)
        except gspread.WorksheetNotFound:
            log.info("creating worksheet %r", worksheet)
            self._ws = self._spreadsheet.add_worksheet(worksheet, rows=1000, cols=len(HEADER))

    def read_all(self) -> list[list[Any]]:
        return self._ws.get_all_values()

    def write_all(self, rows: list[list[Any]]) -> None:
        old_row_count = len(self._ws.get_all_values())
        needed = len(rows)
        if self._ws.row_count < needed:
            self._ws.add_rows(needed - self._ws.row_count)
        # RAW: company names like "=HYPERLINK(...)" are stored as text, never run as formulas.
        self._ws.update(rows, "A1", value_input_option="RAW")
        if old_row_count > needed:  # overwrite first, then trim: the table is never empty
            self._ws.batch_clear([f"A{needed + 1}:H{old_row_count}"])

    def apply_formatting(self) -> None:
        self._ws.format("A1:H1", {"textFormat": {"bold": True}})
        self._ws.freeze(rows=1)
        self._ws.format("B2:B", {"numberFormat": {"type": "NUMBER", "pattern": "0.00"}})
        sheet_id = self._ws.id
        self._spreadsheet.batch_update(
            {
                "requests": [
                    {
                        "updateDimensionProperties": {
                            "range": {
                                "sheetId": sheet_id,
                                "dimension": "COLUMNS",
                                "startIndex": i,
                                "endIndex": i + 1,
                            },
                            "properties": {"pixelSize": width},
                            "fields": "pixelSize",
                        }
                    }
                    for i, width in enumerate(COLUMN_WIDTHS_PX)
                ]
            }
        )
