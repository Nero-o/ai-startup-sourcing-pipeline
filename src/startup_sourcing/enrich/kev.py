"""Kev scorer: an open decision model that returns probabilities for typed questions.

Integration notes (see docs/source-notes.md section 5):

- Talks to a Kev server over HTTP (`POST {KEV_BASE_URL}/v1/systemone`), so this
  package never imports torch. Run the server locally
  (`uv run --extra serve python -m kev.serve --run jaredpalmer/kev-4b --port 8009`
  in a clone of github.com/jaredpalmer/kev) or deploy it on Modal.
- Each theme is a `noul` (yes/no) question; the answer's `noul` field is the
  probability of "yes". Three independent probabilities map straight onto
  ThemeScores.
- VERIFIED against the Kev README (Kev 1.0, read 2026-12-16). NOT VERIFIED
  against a live Kev server: the tests use the documented response shape.
"""

from __future__ import annotations

from typing import Any

import httpx

from startup_sourcing.enrich.prompts import THEME_QUESTIONS
from startup_sourcing.models import THEMES, ThemeScores


class KevError(RuntimeError):
    pass


class KevScorer:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        model: str = "kev-latest",
        client: httpx.Client | None = None,
        timeout: float = 60.0,  # a Modal endpoint can take ~35s to cold-start
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = f"kev:{model}:v1"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.Client(timeout=timeout)
        self._headers = headers

    def build_request(self, description: str) -> dict[str, Any]:
        return {
            "state": description,
            "model": self.model,
            "questions": {
                theme: {"type": "noul", "instructions": THEME_QUESTIONS[theme]} for theme in THEMES
            },
        }

    def score(self, description: str) -> ThemeScores:
        response = self._client.post(
            f"{self.base_url}/v1/systemone",
            json=self.build_request(description),
            headers=self._headers,
        )
        if not response.is_success:
            raise KevError(f"Kev returned HTTP {response.status_code}: {response.text[:300]}")
        answers = response.json().get("answers") or {}
        try:
            probs = {theme: float(answers[theme]["noul"]) for theme in THEMES}
        except (KeyError, TypeError, ValueError) as exc:
            raise KevError(f"unexpected Kev response shape: {response.text[:300]}") from exc
        return ThemeScores(**probs)
