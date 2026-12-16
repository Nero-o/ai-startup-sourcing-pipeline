"""Deterministic normalization of names and domains, plus record validation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from datetime import UTC, datetime
from urllib.parse import urlsplit

from pydantic import ValidationError

from startup_sourcing.models import Record, Rejected

# Legal-form suffixes stripped from the END of a name only ("Inc Labs" keeps "inc").
# Compared after dots are removed, so "S.A." -> "sa" and "L.L.C." -> "llc".
LEGAL_SUFFIXES: frozenset[str] = frozenset(
    {
        "inc",
        "incorporated",
        "llc",
        "ltd",
        "limited",
        "gmbh",
        "sa",
        "sas",
        "srl",
        "corp",
        "corporation",
        "co",
        "plc",
        "ag",
        "bv",
        "nv",
        "oy",
        "ab",
        "lp",
        "llp",
    }
)

_NON_WORD = re.compile(r"[^\w\s]")
_WHITESPACE = re.compile(r"\s+")


def normalize_name(name: str) -> str:
    """Lowercase, strip accents/punctuation/legal suffixes, collapse whitespace.

    >>> normalize_name("Orbital Dyn., Inc.")
    'orbital dyn'
    """
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("&", " and ")
    text = text.replace(".", "")  # join initials: "s.a." -> "sa"
    text = _NON_WORD.sub(" ", text).replace("_", " ")
    tokens = _WHITESPACE.sub(" ", text).strip().split(" ")

    # Drop trailing legal suffixes ("foo co ltd" -> "foo"), but never the whole name.
    while len(tokens) > 1 and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_domain(domain: str | None) -> str | None:
    """Reduce a domain or URL to its bare host.

    Lowercases, strips scheme, credentials, port, `www.`, path and trailing
    slash/dot. Returns None for empty input.

    >>> normalize_domain("HTTPS://www.Example.com/about/")
    'example.com'
    """
    if domain is None:
        return None
    raw = domain.strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "//" + raw  # make urlsplit treat it as a netloc
    host = (urlsplit(raw).hostname or "").rstrip(".").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def normalize_record(record: Record) -> Record:
    return record.model_copy(
        update={
            "name_normalized": normalize_name(record.name),
            "domain_normalized": normalize_domain(record.domain),
        }
    )


def normalize_records(records: Iterable[Record]) -> list[Record]:
    return [normalize_record(r) for r in records]


def validate_candidates(
    candidates: Iterable[dict], now: datetime | None = None
) -> tuple[list[Record], list[Rejected]]:
    """Turn raw candidate dicts into Records; anything invalid goes to `rejected`."""
    now = now or datetime.now(UTC)
    valid: list[Record] = []
    rejected: list[Rejected] = []
    for candidate in candidates:
        try:
            record = Record.model_validate(candidate)
        except ValidationError as exc:
            reason = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'record'}: {e['msg']}" for e in exc.errors()
            )
            rejected.append(Rejected(reason=reason, candidate=candidate, rejected_at=now))
            continue
        if not normalize_name(record.name):
            rejected.append(
                Rejected(
                    reason="name is empty after normalization", candidate=candidate, rejected_at=now
                )
            )
            continue
        valid.append(record)
    return valid, rejected
