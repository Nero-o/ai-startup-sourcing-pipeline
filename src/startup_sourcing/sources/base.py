"""The Source interface: any company data provider the pipeline can extract from.

Fetching and parsing are split on purpose. `fetch()` does network I/O and
returns raw pages exactly as received (they are written to `data/raw/` before
anything else happens). `parse()` is a pure function from those pages to
candidate dicts, so it can be tested offline and any raw file can be replayed.
"""

from __future__ import annotations

from typing import Any, Protocol, TypedDict


class RawPage(TypedDict):
    """One API response, wrapped with enough context to replay it.

    `body` is the response JSON, untouched. `request.params` never contains
    credentials.
    """

    source: str
    request: dict[str, Any]
    fetched_at: str  # ISO 8601, UTC
    status: int
    body: Any


class Source(Protocol):
    name: str

    def fetch(self) -> list[RawPage]:
        """Call the provider and return every raw page."""
        ...

    def parse(self, pages: list[RawPage]) -> list[dict[str, Any]]:
        """Pure: raw pages -> candidate dicts with the Record extract fields.

        Candidates are not validated here; transform does that and routes
        failures to `data/rejected/`.
        """
        ...
