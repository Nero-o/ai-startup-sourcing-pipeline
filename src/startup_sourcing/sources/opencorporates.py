"""OpenCorporates company search as a `Source`.

What the API gives us (see docs/source-notes.md): name, registry ids, status,
dates, legal form, sometimes industry codes. It gives **no description and no
website/domain**, so `parse()` writes a short factual description from the
registry fields and leaves `domain` empty.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx

from startup_sourcing.models import Theme
from startup_sourcing.sources.base import RawPage
from startup_sourcing.sources.http import get_json

log = logging.getLogger(__name__)

SOURCE_NAME = "opencorporates"
OFFICIAL_BASE_URL = "https://api.opencorporates.com/v0.4"
PER_PAGE = 100  # API maximum

# OpenCorporates has no sector filter that works across jurisdictions, so we
# search company names for theme keywords. Kept short: each keyword costs
# up to MAX_PAGES API calls.
THEME_KEYWORDS: dict[Theme, tuple[str, ...]] = {
    "space": ("space", "orbital", "satellite", "aerospace"),
    "defense": ("defense", "defence", "tactical", "drone"),
    "cybersecurity": ("cyber", "cybersecurity", "infosec", "security"),
}


class OpenCorporatesSource:
    name = SOURCE_NAME

    def __init__(
        self,
        *,
        theme: Theme,
        api_token: str | None = None,
        rapidapi_key: str | None = None,
        rapidapi_host: str | None = None,
        max_pages: int = 2,
        max_company_age_years: int = 6,
        client: httpx.Client | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ):
        if rapidapi_key and rapidapi_host:
            # UNVERIFIED: assumes the RapidAPI listing proxies the official
            # v0.4 API one-to-one. See docs/source-notes.md section 2.
            self._base_url = f"https://{rapidapi_host}"
            self._headers = {"X-RapidAPI-Key": rapidapi_key, "X-RapidAPI-Host": rapidapi_host}
            self._auth_params: dict[str, str] = {}
        elif api_token:
            self._base_url = OFFICIAL_BASE_URL
            self._headers = {}
            self._auth_params = {"api_token": api_token}
        else:
            raise ValueError(
                "OpenCorporates needs OPENCORPORATES_API_TOKEN, or RAPIDAPI_KEY and RAPIDAPI_HOST"
            )
        self.theme = theme
        self.max_pages = max_pages
        self.max_company_age_years = max_company_age_years
        self._client = client or httpx.Client(timeout=30.0)
        self._today = today
        self._now = now
        self._sleep = sleep

    def _search_params(self, keyword: str, page: int) -> dict[str, Any]:
        today = self._today()
        since = today.replace(year=today.year - self.max_company_age_years)
        return {
            "q": keyword,
            "page": page,
            "per_page": PER_PAGE,
            "inactive": "false",
            "incorporation_date": f"{since.isoformat()}:",
            "order": "score",
        }

    def fetch(self) -> list[RawPage]:
        url = f"{self._base_url}/companies/search"
        pages: list[RawPage] = []
        for keyword in THEME_KEYWORDS[self.theme]:
            page = 1
            while page <= self.max_pages:
                params = self._search_params(keyword, page)
                kwargs: dict[str, Any] = {}
                if self._sleep is not None:
                    kwargs["sleep"] = self._sleep
                status, body = get_json(
                    self._client,
                    url,
                    params={**params, **self._auth_params},
                    headers=self._headers,
                    # OpenCorporates signals rate limiting with 403, not 429.
                    extra_retry_status=frozenset({403}),
                    **kwargs,
                )
                pages.append(
                    RawPage(
                        source=SOURCE_NAME,
                        request={"url": url, "params": params},  # no credentials
                        fetched_at=self._now().isoformat(),
                        status=status,
                        body=body,
                    )
                )
                total_pages = int((body.get("results") or {}).get("total_pages") or 0)
                log.info("opencorporates q=%r page %d/%d", keyword, page, total_pages)
                if page >= total_pages:
                    break
                page += 1
        return pages

    def parse(self, pages: list[RawPage]) -> list[dict[str, Any]]:
        return parse_pages(pages)


def parse_pages(pages: list[RawPage]) -> list[dict[str, Any]]:
    """Pure: OpenCorporates raw pages -> candidate dicts."""
    candidates: list[dict[str, Any]] = []
    for raw in pages:
        results = (raw["body"] or {}).get("results") or {}
        for item in results.get("companies") or []:
            company = (item or {}).get("company") or {}
            candidates.append(
                {
                    "name": company.get("name") or "",
                    "domain": None,  # not provided by OpenCorporates
                    "description": describe_company(company),
                    "url": company.get("opencorporates_url"),
                    "source": raw["source"],
                    "collected_at": raw["fetched_at"],
                }
            )
    return candidates


def _industry_descriptions(company: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for entry in company.get("industry_codes") or []:
        code = (entry or {}).get("industry_code") or entry or {}
        desc = (code.get("description") or "").strip()
        if desc and desc not in out:
            out.append(desc)
    return out


def describe_company(company: dict[str, Any]) -> str | None:
    """Build a short factual description from registry fields.

    This is a stand-in for a real company description, which the registry
    does not have. Returns None when there is nothing beyond the name.
    """
    name = (company.get("name") or "").strip().rstrip(".")
    parts: list[str] = []
    registered = []
    if company.get("company_type"):
        registered.append(str(company["company_type"]))
    if company.get("jurisdiction_code"):
        registered.append(f"registered in {company['jurisdiction_code']}")
    if company.get("incorporation_date"):
        registered.append(f"incorporated {company['incorporation_date']}")
    if registered:
        parts.append(", ".join(registered) + ".")
    industries = _industry_descriptions(company)
    if industries:
        parts.append("Industry: " + "; ".join(industries) + ".")
    if not parts:
        return None
    return f"{name}. " + " ".join(parts) if name else " ".join(parts)
