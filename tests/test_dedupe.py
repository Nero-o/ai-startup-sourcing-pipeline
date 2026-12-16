from datetime import UTC, datetime, timedelta

import pytest

from startup_sourcing.models import Record
from startup_sourcing.transform.dedupe import dedupe, dedupe_by_name
from startup_sourcing.transform.normalize import normalize_records

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def rec(name: str, domain: str | None = None, days: int = 0, source: str = "test") -> Record:
    return Record(name=name, domain=domain, source=source, collected_at=T0 + timedelta(days=days))


def run(*records: Record, threshold: float = 80) -> list[Record]:
    out, _ = dedupe(normalize_records(records), threshold=threshold)
    return out


def test_spelling_variants_of_one_name_collapse():
    out = run(rec("Orbital Dyn., Inc."), rec("ORBITAL DYN INC", days=1))
    assert len(out) == 1


def test_same_domain_different_names_collapse():
    out = run(
        rec("Orbital Dynamics", "https://www.orbitaldyn.space/"),
        rec("OD Aerospace Holdings", "orbitaldyn.space", days=2),
    )
    assert len(out) == 1
    assert out[0].name == "OD Aerospace Holdings"  # most recent wins


def test_keeps_most_recent_record_in_group():
    out = run(
        rec("Kestrel Defense", days=0),
        rec("Kestrel Defence", days=5),
        rec("KESTREL DEFENSE LTD", days=3),
    )
    assert len(out) == 1
    assert out[0].name == "Kestrel Defence"


def test_tie_on_time_keeps_the_more_informative_record():
    sparse = Record(name="ORBITAL DYN", source="t", collected_at=T0)
    rich = Record(name="Orbital Dyn", description="Satellite buses.", source="t", collected_at=T0)
    out = run(sparse, rich)
    assert out == normalize_records([rich])
    out = run(rich, sparse)
    assert out == normalize_records([rich])


def test_near_miss_different_companies_do_not_collapse():
    # token_sort_ratio("nova defense systems", "nova data systems") ~ 75.7: just under 80.
    out = run(rec("Nova Defense Systems"), rec("Nova Data Systems"))
    assert len(out) == 2


def test_clearly_different_companies_with_shared_word_do_not_collapse():
    out = run(rec("Hermes Space Ltd"), rec("Hermes Security Ltd"))
    assert len(out) == 2


def test_threshold_false_positive_is_documented():
    # Known trade-off (see README): "astra space" vs "astro space" scores ~90.9,
    # so at the default threshold two possibly different companies merge when
    # neither has a domain to tell them apart...
    assert len(run(rec("Astra Space"), rec("Astro Space"))) == 1
    # ...a stricter threshold keeps them apart, at the cost of missing real typos...
    assert len(run(rec("Astra Space"), rec("Astro Space"), threshold=95)) == 2
    # ...and when both domains are known and differ, they are never merged.
    assert len(run(rec("Astra Space", "astra.space"), rec("Astro Space", "astro.io"))) == 2


def test_no_transitive_chaining():
    # b ~ a and b ~ c, but a !~ c. Greedy clustering compares only with each
    # group's kept record, so the newest (a) cannot pull in c through b.
    a, b, c = "alpha orbital", "alpha orbital labs", "alpha orbital labs group"
    from rapidfuzz import fuzz

    assert fuzz.token_sort_ratio(a, c) < 80 <= fuzz.token_sort_ratio(a, b)
    out = run(rec(a, days=2), rec(b, days=1), rec(c, days=0))
    assert sorted(r.name for r in out) == [a, c]


def test_stats_count_each_pass():
    records = normalize_records(
        [
            rec("A Corp", "a.com"),
            rec("A Corporation", "a.com", days=1),  # domain dup
            rec("Orbital Dyn Inc"),
            rec("Orbital Dyn., Inc.", days=1),  # name dup
            rec("Zeta Cyber"),
        ]
    )
    out, stats = dedupe(records)
    assert (stats.records_in, stats.domain_duplicates, stats.name_duplicates) == (5, 1, 1)
    assert stats.records_out == len(out) == 3


def test_output_is_deterministic_regardless_of_input_order():
    records = normalize_records([rec("Orbital Dyn"), rec("ORBITAL DYN INC"), rec("Zeta")])
    forward, _ = dedupe(records)
    backward, _ = dedupe(list(reversed(records)))
    assert forward == backward


def test_requires_normalized_records():
    with pytest.raises(ValueError, match="normalize"):
        dedupe_by_name([rec("Unnormalized")])
