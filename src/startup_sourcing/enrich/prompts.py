"""Theme definitions shared by the model-based scorers, so Kev and the LLM ask the same thing."""

from __future__ import annotations

from startup_sourcing.models import Theme

THEME_QUESTIONS: dict[Theme, str] = {
    "defense": (
        "Does this company build products or services for defense, military or "
        "national-security customers?"
    ),
    "space": (
        "Does this company work in the space industry: satellites, launch, spacecraft, "
        "in-orbit services or space-derived data?"
    ),
    "cybersecurity": (
        "Does this company build cybersecurity products or services: protecting systems, "
        "networks, identities or data from attack?"
    ),
}
