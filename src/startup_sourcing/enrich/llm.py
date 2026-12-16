"""LLM scorer (fallback): asks Claude for strict JSON with one probability per theme.

Uses structured outputs (`output_config.format`), so the reply is guaranteed to
be JSON matching the schema; pydantic then checks the 0-1 range.
"""

from __future__ import annotations

import json
from typing import Any

from startup_sourcing.enrich.prompts import THEME_QUESTIONS
from startup_sourcing.models import THEMES, ThemeScores

PROMPT_VERSION = "v1"

SYSTEM_PROMPT = (
    "You classify companies for a venture investor whose thesis covers defense, space "
    "and cybersecurity. For each theme, give the probability (0 to 1) that the company "
    "fits it, judging only from the description. The themes are independent: a company "
    "can fit several or none. Registry-style descriptions are often thin; when the text "
    "gives no evidence for a theme, give a low probability rather than guessing.\n\n"
    + "\n".join(f"- {theme}: {THEME_QUESTIONS[theme]}" for theme in THEMES)
)

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {theme: {"type": "number"} for theme in THEMES},
    "required": list(THEMES),
    "additionalProperties": False,
}


class LLMScorerError(RuntimeError):
    pass


class LLMScorer:
    def __init__(self, model: str = "claude-opus-5-5", client: Any | None = None):
        if client is None:
            try:
                import anthropic
            except ImportError as exc:  # optional dependency
                raise LLMScorerError(
                    "SCORER=llm needs the 'llm' extra: uv sync --extra llm"
                ) from exc
            client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
        self._client = client
        self.model = model
        self.name = f"llm:{model}:{PROMPT_VERSION}"

    def score(self, description: str) -> ThemeScores:
        response = self._client.beta.messages.create(
            model=self.model,
            max_tokens=4000,
            # Classification is simple: low effort keeps cost and latency down.
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
            # If the model declines, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": f"Company description:\n{description}"}],
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            raise LLMScorerError(f"model stopped with {response.stop_reason!r}")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise LLMScorerError("model returned no text block")
        try:
            return ThemeScores.model_validate(json.loads(text))
        except ValueError as exc:
            raise LLMScorerError(f"invalid scores from model: {text[:300]}") from exc
