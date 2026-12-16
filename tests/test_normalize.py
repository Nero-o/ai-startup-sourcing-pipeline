from datetime import UTC, datetime

import pytest

from startup_sourcing.transform.normalize import (
    normalize_domain,
    normalize_name,
    validate_candidates,
)

NOW = datetime(2026, 12, 14, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Orbital Dyn., Inc.", "orbital dyn"),
        ("ORBITAL DYN INC", "orbital dyn"),
        ("Acme  Rockets   LLC", "acme rockets"),
        ("Müller Raumfahrt GmbH", "muller raumfahrt"),
        ("Satélites Ibéricos S.A.", "satelites ibericos"),
        ("Foo Co. Ltd.", "foo"),  # several trailing suffixes
        ("Inc Labs", "inc labs"),  # suffix word at the start is kept
        ("Ltd", "ltd"),  # never strips a name down to nothing
        ("Smith & Sons", "smith and sons"),
        ("  Deep\tSpace\nCo  ", "deep space"),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.Example.com/", "example.com"),
        ("http://example.com", "example.com"),
        ("WWW.EXAMPLE.COM", "example.com"),
        ("example.com/about/team", "example.com"),
        ("https://user:pw@sub.example.com:8443/x?y=1", "sub.example.com"),
        ("example.com.", "example.com"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_normalize_domain(raw, expected):
    assert normalize_domain(raw) == expected


def test_validate_candidates_splits_valid_and_rejected():
    candidates = [
        {"name": "Acme", "source": "test", "collected_at": NOW},
        {"name": "", "source": "test", "collected_at": NOW},
        {"name": "No Date", "source": "test"},
        {"name": "Bad Url", "url": "not-a-url", "source": "test", "collected_at": NOW},
        {"name": "...", "source": "test", "collected_at": NOW},
    ]
    valid, rejected = validate_candidates(candidates, now=NOW)
    assert [r.name for r in valid] == ["Acme"]
    assert len(rejected) == 4
    reasons = " | ".join(r.reason for r in rejected)
    assert "name" in reasons
    assert "collected_at" in reasons
    assert "url" in reasons
    assert "empty after normalization" in reasons
