"""Deterministic keyword scorer for tests, CI and offline demos. No network."""

from __future__ import annotations

import math
import re

from startup_sourcing.models import THEMES, Theme, ThemeScores

KEYWORDS: dict[Theme, tuple[str, ...]] = {
    "defense": (
        "defense",
        "defence",
        "military",
        "missile",
        "munition",
        "tactical",
        "drone",
        "national security",
        "armed forces",
        "isr",
        "guided",
    ),
    "space": (
        "space",
        "spacecraft",
        "satellite",
        "orbital",
        "orbit",
        "launch",
        "aerospace",
        "rocket",
        "lunar",
        "in-orbit",
        "space vehicle",
    ),
    "cybersecurity": (
        "cyber",
        "cybersecurity",
        "security",
        "infosec",
        "encryption",
        "threat",
        "zero trust",
        "malware",
        "siem",
        "identity",
    ),
}


def _count(text: str, keyword: str) -> int:
    return len(re.findall(rf"\b{re.escape(keyword)}\b", text))


class MockScorer:
    """Probability per theme = 1 - exp(-hits / 2): 0 hits -> 0, 1 -> 0.39, 3 -> 0.78."""

    name = "mock-v1"

    def score(self, description: str) -> ThemeScores:
        text = description.casefold()
        probs = {}
        for theme in THEMES:
            hits = sum(_count(text, kw) for kw in KEYWORDS[theme])
            probs[theme] = round(1 - math.exp(-hits / 2), 4)
        return ThemeScores(**probs)
