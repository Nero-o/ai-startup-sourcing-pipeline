"""The Scorer interface, the score cache, and the scoring stage.

Scoring is the only non-deterministic step in the pipeline, so it sits behind
one small interface. Tests and CI use `MockScorer`; production uses Kev or an
LLM, chosen by the SCORER setting.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from startup_sourcing.models import Record, ThemeScores

log = logging.getLogger(__name__)

EMPTY_DESCRIPTION_FLAG = "empty_description"


class Scorer(Protocol):
    #: Stable id, part of the cache key. Change it whenever the scorer's
    #: behaviour changes (model, prompt, keywords) so old scores are not reused.
    name: str

    def score(self, description: str) -> ThemeScores: ...


class ScoreCache:
    """JSON file of `hash(scorer name + description) -> ThemeScores`."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self._data: dict[str, dict] = {}
        if path is not None and path.exists():
            self._data = json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def key(scorer_name: str, description: str) -> str:
        return hashlib.sha256(f"{scorer_name}\n{description}".encode()).hexdigest()

    def get(self, scorer_name: str, description: str) -> ThemeScores | None:
        hit = self._data.get(self.key(scorer_name, description))
        return ThemeScores.model_validate(hit) if hit is not None else None

    def put(self, scorer_name: str, description: str, scores: ThemeScores) -> None:
        self._data[self.key(scorer_name, description)] = scores.model_dump()

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=0, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

    def __len__(self) -> int:
        return len(self._data)


@dataclass(frozen=True)
class ScoreStats:
    scored: int
    cache_hits: int
    skipped_empty: int


def score_records(
    records: Iterable[Record], scorer: Scorer, cache: ScoreCache | None = None
) -> tuple[list[Record], ScoreStats]:
    """Attach ThemeScores, fit_score and top_theme to every record.

    Records with no description are not sent to the scorer: their score stays
    null and they get `score_flag="empty_description"`.
    """
    cache = cache if cache is not None else ScoreCache()
    out: list[Record] = []
    scored = hits = skipped = 0
    for record in records:
        if not record.description:
            skipped += 1
            out.append(
                record.model_copy(
                    update={
                        "scores": None,
                        "fit_score": None,
                        "top_theme": None,
                        "score_flag": EMPTY_DESCRIPTION_FLAG,
                    }
                )
            )
            continue
        scores = cache.get(scorer.name, record.description)
        if scores is not None:
            hits += 1
        else:
            scores = scorer.score(record.description)
            cache.put(scorer.name, record.description, scores)
            scored += 1
        out.append(
            record.model_copy(
                update={
                    "scores": scores,
                    "fit_score": round(scores.fit_score, 4),
                    # No theme is "top" when nothing matched at all.
                    "top_theme": scores.top_theme if scores.fit_score > 0 else None,
                    "score_flag": None,
                }
            )
        )
    return out, ScoreStats(scored=scored, cache_hits=hits, skipped_empty=skipped)
