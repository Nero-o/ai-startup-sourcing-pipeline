"""Website enrichment: homepage <title> + meta description for records with a domain.

OpenCorporates gives no description and no domain (docs/source-notes.md), so
this step only runs for records that have a domain from somewhere else. It
reads `robots.txt` first and skips sites that disallow us.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.robotparser import RobotFileParser

import httpx

from startup_sourcing.models import Record

log = logging.getLogger(__name__)

USER_AGENT = "startup-sourcing-pipeline/0.1 (+https://github.com/)"


class _HeadParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title: str | None = None
        self.meta_description: str | None = None
        self._in_title = False
        self._title_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title" and self.title is None:
            self._in_title = True
        elif tag == "meta" and self.meta_description is None:
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("description", "og:description") and a.get("content", "").strip():
                self.meta_description = " ".join(a["content"].split())

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._in_title = False
            self.title = " ".join("".join(self._title_parts).split()) or None


def extract_site_text(html: str) -> str | None:
    """Pure: '<title>. <meta description>' from an HTML page, or None."""
    parser = _HeadParser()
    parser.feed(html)
    parts = [p for p in (parser.title, parser.meta_description) if p]
    return ". ".join(parts) or None


@dataclass(frozen=True)
class WebsiteStats:
    attempted: int
    enriched: int
    blocked_by_robots: int
    failed: int


class WebsiteFetcher:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=10.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        )

    def allowed(self, domain: str) -> bool:
        resp = self._client.get(f"https://{domain}/robots.txt")
        if resp.status_code >= 400:
            return resp.status_code not in (401, 403)  # no robots.txt => allowed
        rp = RobotFileParser()
        rp.parse(resp.text.splitlines())
        return rp.can_fetch(USER_AGENT, f"https://{domain}/")

    def homepage(self, domain: str) -> str:
        resp = self._client.get(f"https://{domain}/")
        resp.raise_for_status()
        return resp.text


def enrich_websites(
    records: Iterable[Record], fetcher: WebsiteFetcher
) -> tuple[list[Record], WebsiteStats]:
    """Put the site's own words first in `description` when a domain is known.

    One unreachable website must not sink a weekly run of hundreds of
    companies, so network errors on a single site are logged with the domain
    and counted in the stats (never silently dropped); the record keeps its
    original description.
    """
    out: list[Record] = []
    attempted = enriched = blocked = failed = 0
    for r in records:
        if not r.domain_normalized:
            out.append(r)
            continue
        attempted += 1
        try:
            if not fetcher.allowed(r.domain_normalized):
                blocked += 1
                log.info("robots.txt disallows %s; skipping", r.domain_normalized)
                out.append(r)
                continue
            site_text = extract_site_text(fetcher.homepage(r.domain_normalized))
        except httpx.HTTPError as exc:
            failed += 1
            log.warning("website enrichment failed for %s: %r", r.domain_normalized, exc)
            out.append(r)
            continue
        if site_text:
            enriched += 1
            desc = f"{site_text} {r.description}" if r.description else site_text
            out.append(r.model_copy(update={"description": desc}))
        else:
            out.append(r)
    return out, WebsiteStats(attempted, enriched, blocked, failed)
