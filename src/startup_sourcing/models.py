"""Data models shared by every stage.

One `Record` type flows through the whole pipeline. Each stage fills in more
of it (normalized keys in transform, scores in enrich) and returns a new copy;
nothing is mutated in place.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

Theme = Literal["defense", "space", "cybersecurity"]
THEMES: tuple[Theme, ...] = ("defense", "space", "cybersecurity")

Probability = float


class ThemeScores(BaseModel):
    """Probability that a company fits each thesis theme (independent, 0-1)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    defense: Probability = Field(ge=0, le=1)
    space: Probability = Field(ge=0, le=1)
    cybersecurity: Probability = Field(ge=0, le=1)

    @property
    def fit_score(self) -> float:
        return max(self.defense, self.space, self.cybersecurity)

    @property
    def top_theme(self) -> Theme:
        # Ties break in THEMES order so the result is deterministic.
        return max(THEMES, key=lambda t: getattr(self, t))


class Record(BaseModel):
    """A company as it moves through the pipeline."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # --- extracted ---
    name: str = Field(min_length=1)
    domain: str | None = None
    description: str | None = None
    url: str | None = None
    source: str = Field(min_length=1)
    collected_at: AwareDatetime

    # --- transform ---
    name_normalized: str | None = None
    domain_normalized: str | None = None

    # --- enrich ---
    scores: ThemeScores | None = None
    fit_score: float | None = Field(default=None, ge=0, le=1)
    top_theme: Theme | None = None
    score_flag: str | None = None  # e.g. "empty_description"

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is blank")
        return v.strip()

    @field_validator("url")
    @classmethod
    def _url_is_http(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not v.startswith(("http://", "https://")):
            raise ValueError(f"url must start with http:// or https://, got {v!r}")
        return v

    @field_validator("description", "domain")
    @classmethod
    def _empty_to_none(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @property
    def key(self) -> str:
        """Identity used for dedupe-aware upsert: normalized domain, else normalized name."""
        if self.domain_normalized:
            return f"domain:{self.domain_normalized}"
        if self.name_normalized:
            return f"name:{self.name_normalized}"
        raise ValueError(f"record {self.name!r} has not been normalized yet")


class Rejected(BaseModel):
    """A candidate that failed validation, kept with the reason."""

    model_config = ConfigDict(frozen=True)

    reason: str
    candidate: dict
    rejected_at: datetime
