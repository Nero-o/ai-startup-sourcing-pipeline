"""Wire the stages together: extract -> transform -> enrich -> load.

Every stage between the I/O edges is a pure `list[Record] -> list[Record]`
function; this module only orders them, persists each data layer, and logs
counts. Errors propagate: a failed run exits non-zero instead of publishing
partial results.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from startup_sourcing.enrich.base import ScoreCache, Scorer, score_records
from startup_sourcing.enrich.website import WebsiteFetcher, enrich_websites
from startup_sourcing.load.sheets import SheetClient, upsert
from startup_sourcing.models import Record
from startup_sourcing.sources.base import Source
from startup_sourcing.storage import layer_path, write_jsonl
from startup_sourcing.transform.dedupe import dedupe
from startup_sourcing.transform.normalize import normalize_records, validate_candidates

log = logging.getLogger(__name__)


@dataclass
class RunSummary:
    run_date: str
    raw_pages: int = 0
    candidates: int = 0
    rejected: int = 0
    domain_duplicates: int = 0
    name_duplicates: int = 0
    clean: int = 0
    websites_enriched: int = 0
    websites_failed: int = 0
    scored: int = 0
    score_cache_hits: int = 0
    unscored_empty_description: int = 0
    sheet_inserted: int | None = None
    sheet_updated: int | None = None
    sheet_total_rows: int | None = None
    files: dict[str, str] = field(default_factory=dict)


@dataclass
class RunResult:
    records: list[Record]
    summary: RunSummary


def run(
    *,
    source: Source,
    scorer: Scorer,
    sheet: SheetClient | None,
    data_dir: Path,
    fuzzy_threshold: float = 80,
    website_fetcher: WebsiteFetcher | None = None,
    run_date: date | None = None,
    now: datetime | None = None,
    write_raw: bool = True,
) -> RunResult:
    now = now or datetime.now(UTC)
    run_date = run_date or now.date()
    summary = RunSummary(run_date=run_date.isoformat())

    # --- Extract: save raw pages untouched before any parsing ---------------
    pages = source.fetch()
    summary.raw_pages = len(pages)
    if write_raw:
        path = layer_path(data_dir, "raw", run_date)
        write_jsonl(path, pages)
        summary.files["raw"] = str(path)
    candidates = source.parse(pages)
    summary.candidates = len(candidates)
    log.info("extract: %d raw pages -> %d candidates", len(pages), len(candidates))

    # --- Transform -----------------------------------------------------------
    valid, rejected = validate_candidates(candidates, now=now)
    summary.rejected = len(rejected)
    if rejected:
        path = layer_path(data_dir, "rejected", run_date)
        write_jsonl(path, rejected)
        summary.files["rejected"] = str(path)
    records, dd = dedupe(normalize_records(valid), threshold=fuzzy_threshold)
    summary.domain_duplicates = dd.domain_duplicates
    summary.name_duplicates = dd.name_duplicates
    summary.clean = len(records)
    path = layer_path(data_dir, "clean", run_date)
    write_jsonl(path, records)
    summary.files["clean"] = str(path)
    log.info(
        "transform: in=%d rejected=%d duplicates=%d (domain=%d, name=%d) out=%d",
        len(candidates),
        len(rejected),
        dd.domain_duplicates + dd.name_duplicates,
        dd.domain_duplicates,
        dd.name_duplicates,
        len(records),
    )

    # --- Enrich --------------------------------------------------------------
    if website_fetcher is not None:
        records, ws = enrich_websites(records, website_fetcher)
        summary.websites_enriched = ws.enriched
        summary.websites_failed = ws.failed
        log.info(
            "website: attempted=%d enriched=%d robots_blocked=%d failed=%d",
            ws.attempted,
            ws.enriched,
            ws.blocked_by_robots,
            ws.failed,
        )
    cache = ScoreCache(data_dir / "cache" / "scores.json")
    records, ss = score_records(records, scorer, cache)
    cache.save()
    summary.scored = ss.scored
    summary.score_cache_hits = ss.cache_hits
    summary.unscored_empty_description = ss.skipped_empty
    path = layer_path(data_dir, "scored", run_date)
    write_jsonl(path, records)
    summary.files["scored"] = str(path)
    log.info(
        "score[%s]: scored=%d cache_hits=%d skipped_empty=%d",
        scorer.name,
        ss.scored,
        ss.cache_hits,
        ss.skipped_empty,
    )

    # --- Load ----------------------------------------------------------------
    if sheet is not None:
        ls = upsert(sheet, records)
        summary.sheet_inserted = ls.inserted
        summary.sheet_updated = ls.updated
        summary.sheet_total_rows = ls.total_rows
        log.info(
            "load: inserted=%d updated=%d total_rows=%d", ls.inserted, ls.updated, ls.total_rows
        )
    else:
        log.info("load: skipped (no sheet)")

    log.info("summary: %s", asdict(summary))
    return RunResult(records=records, summary=summary)
