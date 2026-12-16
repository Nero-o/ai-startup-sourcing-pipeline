"""Two-pass deduplication: exact domain, then fuzzy name.

Records must be normalized first (see `normalize.normalize_records`).
In every duplicate group the most recent record (by `collected_at`) is kept.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz import fuzz

from startup_sourcing.models import Record

DEFAULT_FUZZY_THRESHOLD = 80.0


@dataclass(frozen=True)
class DedupeStats:
    records_in: int
    domain_duplicates: int
    name_duplicates: int

    @property
    def records_out(self) -> int:
        return self.records_in - self.domain_duplicates - self.name_duplicates


def _newest_first(records: Iterable[Record]) -> list[Record]:
    # Most recent first. On a tie, prefer the record that carries more
    # information (a domain, a longer description); the remaining keys only
    # make the order, and so the kept record, fully deterministic.
    return sorted(
        records,
        key=lambda r: (
            r.collected_at,
            r.domain_normalized is not None,
            len(r.description or ""),
            r.name_normalized or "",
            r.name,
            r.domain_normalized or "",
            r.url or "",
            r.source,
        ),
        reverse=True,
    )


def _require_normalized(records: list[Record]) -> None:
    for r in records:
        if r.name_normalized is None:
            raise ValueError(f"record {r.name!r} is not normalized; run normalize first")


def dedupe_by_domain(records: list[Record]) -> list[Record]:
    """Pass 1: records with the same normalized domain are the same company."""
    _require_normalized(records)
    seen: set[str] = set()
    kept: list[Record] = []
    for r in _newest_first(records):
        if r.domain_normalized is None:
            kept.append(r)
        elif r.domain_normalized not in seen:
            seen.add(r.domain_normalized)
            kept.append(r)
    return kept


def _same_company(a: Record, b: Record, threshold: float) -> bool:
    # Two different known domains mean two different companies, however close the names.
    if a.domain_normalized and b.domain_normalized and a.domain_normalized != b.domain_normalized:
        return False
    score = fuzz.token_sort_ratio(a.name_normalized or "", b.name_normalized or "")
    return score >= threshold


def dedupe_by_name(
    records: list[Record], threshold: float = DEFAULT_FUZZY_THRESHOLD
) -> list[Record]:
    """Pass 2: fuzzy-match normalized names with rapidfuzz `token_sort_ratio`.

    Greedy clustering, newest record first: each record is compared only with
    the record kept for each existing group (never with other members), so
    groups cannot chain A~B~C into one when A and C are not alike.
    """
    _require_normalized(records)
    kept: list[Record] = []
    for r in _newest_first(records):
        if not any(_same_company(k, r, threshold) for k in kept):
            kept.append(r)
    return kept


def dedupe(
    records: list[Record], threshold: float = DEFAULT_FUZZY_THRESHOLD
) -> tuple[list[Record], DedupeStats]:
    after_domain = dedupe_by_domain(records)
    after_name = dedupe_by_name(after_domain, threshold)
    stats = DedupeStats(
        records_in=len(records),
        domain_duplicates=len(records) - len(after_domain),
        name_duplicates=len(after_domain) - len(after_name),
    )
    return after_name, stats
