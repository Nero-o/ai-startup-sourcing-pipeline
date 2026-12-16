import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from startup_sourcing.enrich.base import EMPTY_DESCRIPTION_FLAG, ScoreCache, score_records
from startup_sourcing.enrich.kev import KevError, KevScorer
from startup_sourcing.enrich.llm import OUTPUT_SCHEMA, LLMScorer, LLMScorerError
from startup_sourcing.enrich.mock import MockScorer
from startup_sourcing.enrich.website import enrich_websites, extract_site_text
from startup_sourcing.models import Record, ThemeScores
from startup_sourcing.transform.normalize import normalize_record

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def rec(name="Acme", description="A satellite launch company", domain=None) -> Record:
    return normalize_record(
        Record(name=name, description=description, domain=domain, source="t", collected_at=NOW)
    )


class CountingScorer:
    name = "counting-v1"

    def __init__(self):
        self.calls: list[str] = []

    def score(self, description: str) -> ThemeScores:
        self.calls.append(description)
        return ThemeScores(defense=0.1, space=0.8, cybersecurity=0.3)


# --- MockScorer -------------------------------------------------------------


def test_mock_scorer_is_deterministic_and_themed():
    m = MockScorer()
    space = m.score("Orbital launch vehicles and satellite buses for low Earth orbit.")
    cyber = m.score("Zero trust identity security and malware threat detection.")
    defense = m.score("Tactical drone systems for the armed forces and military ISR.")
    assert space.top_theme == "space"
    assert cyber.top_theme == "cybersecurity"
    assert defense.top_theme == "defense"
    assert m.score("A bakery in Lisbon.") == ThemeScores(defense=0, space=0, cybersecurity=0)
    assert m.score("satellite") == m.score("satellite")


def test_mock_scorer_matches_whole_words_only():
    assert MockScorer().score("Workspace software").space == 0  # 'space' inside 'workspace'


# --- score_records + cache ---------------------------------------------------


def test_score_records_sets_fit_and_top_theme():
    out, stats = score_records([rec()], CountingScorer())
    assert out[0].fit_score == 0.8
    assert out[0].top_theme == "space"
    assert stats.scored == 1


def test_zero_scores_have_no_top_theme():
    out, _ = score_records([rec(description="A bakery in Lisbon.")], MockScorer())
    assert out[0].fit_score == 0
    assert out[0].top_theme is None


def test_empty_description_is_skipped_and_flagged():
    scorer = CountingScorer()
    out, stats = score_records([rec(description=None)], scorer)
    assert scorer.calls == []
    assert out[0].fit_score is None
    assert out[0].score_flag == EMPTY_DESCRIPTION_FLAG
    assert stats.skipped_empty == 1


def test_cache_prevents_rescoring_unchanged_descriptions(tmp_path):
    path = tmp_path / "scores.json"
    first = CountingScorer()
    cache = ScoreCache(path)
    score_records([rec(), rec(name="Other", description="Something else")], first, cache)
    cache.save()
    assert len(first.calls) == 2

    # Next run: one unchanged description (cache hit), one changed (re-scored).
    second = CountingScorer()
    _, stats = score_records([rec(), rec(description="Changed text")], second, ScoreCache(path))
    assert stats.cache_hits == 1
    assert second.calls == ["Changed text"]


def test_cache_key_includes_scorer_name():
    a = ScoreCache.key("mock-v1", "text")
    assert a != ScoreCache.key("kev:kev-latest:v1", "text")
    assert a == ScoreCache.key("mock-v1", "text")


# --- KevScorer (documented response shape; no live server) ------------------

KEV_RESPONSE = {
    "model": "kev-latest",
    "answers": {
        "defense": {"type": "noul", "noul": 0.12},
        "space": {"type": "noul", "noul": 0.91},
        "cybersecurity": {"type": "noul", "noul": 0.05},
    },
    "usage": {"input_tokens": 80, "output_tokens": 30},
    "latency_ms": 120,
}


def kev_with(handler) -> KevScorer:
    return KevScorer(
        "http://kev.test/", api_key="k", client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_kev_request_shape_and_parsing():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=KEV_RESPONSE)

    scores = kev_with(handler).score("Satellite constellation operator")
    assert scores == ThemeScores(defense=0.12, space=0.91, cybersecurity=0.05)
    assert seen["url"] == "http://kev.test/v1/systemone"
    assert seen["auth"] == "Bearer k"
    body = seen["body"]
    assert body["state"] == "Satellite constellation operator"
    assert set(body["questions"]) == {"defense", "space", "cybersecurity"}
    assert all(q["type"] == "noul" for q in body["questions"].values())


def test_kev_errors_are_raised():
    with pytest.raises(KevError, match="422"):
        kev_with(lambda r: httpx.Response(422, json={"detail": "too long"})).score("x")
    with pytest.raises(KevError, match="shape"):
        kev_with(lambda r: httpx.Response(200, json={"answers": {}})).score("x")


# --- LLMScorer (fake client; no network) -------------------------------------


class FakeAnthropic:
    def __init__(self, text: str | None, stop_reason: str = "end_turn"):
        self.kwargs = None
        content = [] if text is None else [SimpleNamespace(type="text", text=text)]
        self._response = SimpleNamespace(stop_reason=stop_reason, content=content)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return self._response


def test_llm_scorer_requests_strict_json_and_parses_it():
    fake = FakeAnthropic('{"defense": 0.2, "space": 0.7, "cybersecurity": 0.1}')
    scores = LLMScorer(model="claude-opus-5-5", client=fake).score("Launch services")
    assert scores.top_theme == "space"
    fmt = fake.kwargs["output_config"]["format"]
    assert fmt == {"type": "json_schema", "schema": OUTPUT_SCHEMA}
    assert "Launch services" in fake.kwargs["messages"][0]["content"]


@pytest.mark.parametrize(
    ("text", "stop"),
    [
        ('{"defense": 2, "space": 0, "cybersecurity": 0}', "end_turn"),  # out of range
        ("not json", "end_turn"),
        (None, "end_turn"),
        ("{}", "refusal"),
        ("{}", "max_tokens"),
    ],
)
def test_llm_scorer_fails_loudly(text, stop):
    with pytest.raises(LLMScorerError):
        LLMScorer(client=FakeAnthropic(text, stop)).score("x")


# --- website enrichment --------------------------------------------------------


def test_extract_site_text():
    html = """<html><head><title>
      Acme Orbital | Satellites </title>
      <meta name="description" content="We build  small satellites.">
      </head><body><title>ignored</title></body></html>"""
    assert extract_site_text(html) == "Acme Orbital | Satellites. We build small satellites."
    assert extract_site_text("<html></html>") is None


class FakeFetcher:
    def __init__(self, allowed=True, html="<title>Acme</title>", error=None):
        self._allowed, self._html, self._error = allowed, html, error

    def allowed(self, domain):
        if self._error:
            raise self._error
        return self._allowed

    def homepage(self, domain):
        return self._html


def test_enrich_websites_only_touches_records_with_domain():
    records = [rec(domain="acme.space", description="Registry text."), rec(name="NoDomain")]
    out, stats = enrich_websites(records, FakeFetcher())
    assert out[0].description == "Acme Registry text."
    assert out[1] == records[1]
    assert (stats.attempted, stats.enriched) == (1, 1)


def test_enrich_websites_respects_robots_and_counts_failures():
    r = rec(domain="acme.space")
    out, stats = enrich_websites([r], FakeFetcher(allowed=False))
    assert out == [r] and stats.blocked_by_robots == 1
    out, stats = enrich_websites([r], FakeFetcher(error=httpx.ConnectError("down")))
    assert out == [r] and stats.failed == 1
