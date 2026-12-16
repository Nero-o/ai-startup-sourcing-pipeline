from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from startup_sourcing.models import Record, ThemeScores

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def test_theme_scores_fit_and_top_theme():
    s = ThemeScores(defense=0.2, space=0.9, cybersecurity=0.1)
    assert s.fit_score == 0.9
    assert s.top_theme == "space"


def test_theme_scores_tie_breaks_deterministically():
    s = ThemeScores(defense=0.5, space=0.5, cybersecurity=0.5)
    assert s.top_theme == "defense"


def test_record_rejects_blank_name_and_bad_url():
    with pytest.raises(ValidationError):
        Record(name="  ", source="x", collected_at=NOW)
    with pytest.raises(ValidationError):
        Record(name="Acme", url="ftp://acme", source="x", collected_at=NOW)


def test_record_requires_timezone():
    with pytest.raises(ValidationError):
        Record(name="Acme", source="x", collected_at=datetime(2026, 1, 1))


def test_record_empty_strings_become_none():
    r = Record(name="Acme", description="   ", domain="", source="x", collected_at=NOW)
    assert r.description is None
    assert r.domain is None
