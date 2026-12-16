"""In-memory stand-ins for the network edges, used by the tests."""

from __future__ import annotations

from typing import Any


class InMemorySheet:
    """Behaves like a Google Sheet: values come back as strings, as gspread returns them."""

    def __init__(self, rows: list[list[Any]] | None = None):
        self.rows: list[list[str]] = [[str(c) for c in r] for r in (rows or [])]
        self.format_calls = 0
        self.write_calls = 0

    def read_all(self) -> list[list[Any]]:
        return [list(r) for r in self.rows]

    def write_all(self, rows: list[list[Any]]) -> None:
        self.write_calls += 1
        self.rows = [["" if c is None else str(c) for c in r] for r in rows]

    def apply_formatting(self) -> None:
        self.format_calls += 1
