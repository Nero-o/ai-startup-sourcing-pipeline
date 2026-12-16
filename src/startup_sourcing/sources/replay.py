"""Replay a raw JSONL file from `data/raw/` as if it were a live source.

Lets any past run be re-processed offline: same raw input, current transform,
scoring and load code.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from startup_sourcing.sources import opencorporates
from startup_sourcing.sources.base import RawPage
from startup_sourcing.storage import read_jsonl

PARSERS: dict[str, Callable[[list[RawPage]], list[dict[str, Any]]]] = {
    opencorporates.SOURCE_NAME: opencorporates.parse_pages,
}


class ReplaySource:
    name = "replay"

    def __init__(self, path: Path):
        self.path = path

    def fetch(self) -> list[RawPage]:
        return read_jsonl(self.path)

    def parse(self, pages: list[RawPage]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for source in dict.fromkeys(p["source"] for p in pages):
            if source not in PARSERS:
                raise ValueError(f"no parser registered for raw source {source!r}")
            out.extend(PARSERS[source]([p for p in pages if p["source"] == source]))
        return out
