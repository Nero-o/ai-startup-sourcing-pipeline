from datetime import UTC, datetime, timedelta

import pytest

from startup_sourcing.load.sheets import HEADER, SheetHeaderMismatch, merge_rows, upsert
from startup_sourcing.models import Record
from startup_sourcing.transform.normalize import normalize_record
from tests.fakes import InMemorySheet

T0 = datetime(2026, 12, 7, tzinfo=UTC)


def rec(name, fit=None, domain=None, days=0, theme="space") -> Record:
    return normalize_record(
        Record(
            name=name,
            domain=domain,
            description="d",
            source="t",
            collected_at=T0 + timedelta(days=days),
            fit_score=fit,
            top_theme=theme if fit is not None else None,
        )
    )


def test_first_run_writes_header_formats_and_sorts():
    sheet = InMemorySheet()
    stats = upsert(sheet, [rec("Low", 0.2), rec("High", 0.9), rec("Unscored")])
    assert sheet.rows[0] == HEADER
    assert [r[0] for r in sheet.rows[1:]] == ["High", "Low", "Unscored"]
    assert sheet.format_calls == 1
    assert (stats.inserted, stats.updated, stats.total_rows, stats.formatted) == (3, 0, 3, True)


def test_second_run_is_idempotent_and_does_not_reformat():
    sheet = InMemorySheet()
    records = [rec("Orbital Dynamics Ltd", 0.8), rec("Nova", 0.5, domain="nova.io")]
    upsert(sheet, records)
    snapshot = [list(r) for r in sheet.rows]
    stats = upsert(sheet, records)
    assert sheet.rows == snapshot
    assert sheet.format_calls == 1
    assert (stats.inserted, stats.updated) == (0, 2)


def test_upsert_updates_by_domain_then_by_normalized_name():
    sheet = InMemorySheet()
    upsert(
        sheet, [rec("Nova Inc", 0.5, domain="https://www.nova.io/"), rec("ORBITAL DYN INC", 0.4)]
    )
    upsert(
        sheet,
        [
            rec("Nova Aerospace", 0.7, domain="nova.io", days=7),  # new name, same domain
            rec("Orbital Dyn., Inc.", 0.6, days=7),  # same normalized name
            rec("Brand New", 0.1, days=7),
        ],
    )
    names = [r[0] for r in sheet.rows[1:]]
    assert names == ["Nova Aerospace", "Orbital Dyn., Inc.", "Brand New"]


def test_rows_not_in_this_run_are_kept():
    sheet = InMemorySheet()
    upsert(sheet, [rec("Old Co", 0.3)])
    upsert(sheet, [rec("New Co", 0.6)])
    assert {r[0] for r in sheet.rows[1:]} == {"Old Co", "New Co"}


def test_refuses_to_overwrite_a_foreign_sheet():
    sheet = InMemorySheet([["Company", "Owner"], ["x", "y"]])
    with pytest.raises(SheetHeaderMismatch):
        upsert(sheet, [rec("A", 0.1)])
    assert sheet.write_calls == 0


def test_merge_rows_parses_existing_scores_and_skips_blank_lines():
    existing = [["B", "0.5", "space", "", "", "", "", "t"], ["", "", ""], ["A", "0.75"]]
    result = merge_rows(existing, [])
    assert [r[0] for r in result.rows] == ["A", "B"]
    assert result.rows[0][1] == 0.75
    assert len(result.rows[0]) == len(HEADER)
