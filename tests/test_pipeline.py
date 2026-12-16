"""End to end, offline: fake source (recorded-shape fixtures) + MockScorer + in-memory sheet."""

from datetime import timedelta

from startup_sourcing import pipeline
from startup_sourcing.cli import main
from startup_sourcing.enrich.mock import MockScorer
from startup_sourcing.load.sheets import HEADER
from startup_sourcing.sources.opencorporates import parse_pages
from startup_sourcing.storage import read_jsonl
from tests.conftest import FIXED_NOW, load_fixture
from tests.fakes import InMemorySheet


class FakeSource:
    """Returns the fixture pages as if they had just been fetched."""

    name = "fake"

    def __init__(self, fetched_at=FIXED_NOW):
        self.fetched_at = fetched_at.isoformat()

    def fetch(self):
        return [
            {
                "source": "opencorporates",
                "request": {"url": "fixture", "params": {"q": "space", "page": n}},
                "fetched_at": self.fetched_at,
                "status": 200,
                "body": load_fixture(f"opencorporates_search_page{n}.json"),
            }
            for n in (1, 2)
        ]

    def parse(self, pages):
        return parse_pages(pages)


def run_once(tmp_path, sheet, now=FIXED_NOW):
    return pipeline.run(
        source=FakeSource(fetched_at=now),
        scorer=MockScorer(),
        sheet=sheet,
        data_dir=tmp_path,
        now=now,
    )


def test_end_to_end_offline(tmp_path):
    sheet = InMemorySheet()
    result = run_once(tmp_path, sheet)
    s = result.summary

    assert (s.raw_pages, s.candidates, s.rejected) == (2, 6, 1)  # one blank name
    assert s.name_duplicates == 1  # ORBITAL DYNAMICS LTD == Orbital Dynamics Ltd.
    assert s.clean == 4  # Nova Defense / Nova Data stay apart
    assert s.scored == 4 and s.score_cache_hits == 0

    names = {r.name_normalized for r in result.records}
    assert names == {
        "orbital dynamics",
        "sentinel space security",
        "nova defense systems",
        "nova data systems",
    }

    # Data layers are on disk and inspectable.
    for layer in ("raw", "clean", "scored", "rejected"):
        assert (tmp_path / layer / f"{layer}_20261214.jsonl").exists()
    rejected = read_jsonl(tmp_path / "rejected" / "rejected_20261214.jsonl")
    assert "name" in rejected[0]["reason"]

    # The sheet has a header, one row per company, best fit first.
    assert sheet.rows[0] == HEADER
    assert len(sheet.rows) == 1 + 4
    scores = [float(r[1]) for r in sheet.rows[1:] if r[1]]
    assert scores == sorted(scores, reverse=True)
    assert sheet.rows[1][2] in ("space", "defense", "cybersecurity")


def test_running_twice_keeps_the_same_rows(tmp_path):
    sheet = InMemorySheet()
    run_once(tmp_path, sheet)
    first = [list(r) for r in sheet.rows]

    second = run_once(tmp_path, sheet)
    assert len(sheet.rows) == len(first)
    assert sheet.rows == first
    assert second.summary.score_cache_hits == 4  # nothing re-scored
    assert second.summary.sheet_inserted == 0


def test_a_week_later_updates_rows_in_place(tmp_path):
    sheet = InMemorySheet()
    run_once(tmp_path, sheet)
    run_once(tmp_path, sheet, now=FIXED_NOW + timedelta(days=7))
    assert len(sheet.rows) == 1 + 4
    assert all(r[6].startswith("2026-12-21") for r in sheet.rows[1:])


def test_cli_replay_dry_run(tmp_path, monkeypatch, capsys):
    raw = tmp_path / "raw_20261214.jsonl"
    from startup_sourcing.storage import write_jsonl

    write_jsonl(raw, FakeSource().fetch())
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SCORER", "mock")
    monkeypatch.setenv("WEBSITE_ENRICHMENT", "false")
    monkeypatch.chdir(tmp_path)  # make sure no local .env is picked up

    assert main(["run", "--replay", str(raw), "--dry-run", "--top", "3"]) == 0
    out = capsys.readouterr().out
    assert "Top 3 of 4" in out
    assert '"clean": 4' in out
    assert not (tmp_path / "data" / "raw").exists()  # replay never rewrites raw
