import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

FIXTURES = Path(__file__).parent / "fixtures"
FIXED_NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
FIXED_TODAY = date(2026, 12, 14)


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def opencorporates_transport(calls: list[httpx.Request] | None = None) -> httpx.MockTransport:
    """Serve the two recorded-shape search pages for keyword 'space'; empty results otherwise."""
    pages = {
        1: load_fixture("opencorporates_search_page1.json"),
        2: load_fixture("opencorporates_search_page2.json"),
    }
    empty = {"api_version": "0.4", "results": {"page": 1, "total_pages": 0, "companies": []}}

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if request.url.params.get("q") != "space":
            return httpx.Response(200, json=empty)
        return httpx.Response(200, json=pages[int(request.url.params["page"])])

    return httpx.MockTransport(handler)


@pytest.fixture
def oc_pages():
    return [
        load_fixture("opencorporates_search_page1.json"),
        load_fixture("opencorporates_search_page2.json"),
    ]
