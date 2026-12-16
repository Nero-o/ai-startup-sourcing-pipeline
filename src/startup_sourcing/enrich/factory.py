"""Pick the scorer named by the SCORER setting."""

from __future__ import annotations

from startup_sourcing.config import Settings
from startup_sourcing.enrich.base import Scorer


def build_scorer(settings: Settings) -> Scorer:
    if settings.scorer == "mock":
        from startup_sourcing.enrich.mock import MockScorer

        return MockScorer()
    if settings.scorer == "kev":
        from startup_sourcing.enrich.kev import KevScorer

        return KevScorer(base_url=settings.kev_base_url, api_key=settings.kev_api_key)
    if settings.scorer == "llm":
        from startup_sourcing.enrich.llm import LLMScorer

        if not settings.anthropic_api_key:
            raise ValueError("SCORER=llm needs ANTHROPIC_API_KEY")
        import anthropic

        return LLMScorer(
            model=settings.llm_model,
            client=anthropic.Anthropic(api_key=settings.anthropic_api_key),
        )
    raise ValueError(f"unknown scorer {settings.scorer!r}")
