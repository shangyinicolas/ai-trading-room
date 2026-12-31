"""What a meeting concluded, in a form the finished-meeting push can use.

Built by the manager's close stage from the real final decisions and order
results in the meeting state, and from the model's closing summary and
follow-ups. Nothing here adds content: a missing piece stays missing.
"""

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

MAX_STEPS = 4
MAX_STEP_CHARS = 120


class SymbolOutcome(BaseModel):
    symbol: str
    rating: str | None = None
    """The final decision's rating; None when the user cancelled it."""
    target_weight_pct: str | None = None
    order_status: str | None = None
    """What the order step recorded ("filled", "queued", "none", ...)."""


class Absence(BaseModel):
    """A role that did not speak, with why; written by code from the events."""

    role: str
    symbol: str | None = None
    code: str = "unknown"
    """A ``meeting.recovery.Reason`` value; old events without one read as unknown."""
    attempts: int = 1


class Switch(BaseModel):
    """A role whose own model failed and a backup model answered; code-written."""

    role: str
    model: str


class Conclusion(BaseModel):
    summary: str = ""
    next_steps: list[str] = []
    """Model-written follow-ups from the meeting; code-computed lines such as the
    next meeting time are added at push time and never stored here."""
    symbols: list[SymbolOutcome] = []
    absences: list[Absence] = []
    """Who was missing and why, from the ABSENCE events; not model-written."""
    switches: list[Switch] = []
    """Roles a backup model answered for, from the speech events."""


def clean_steps(steps: list[str]) -> list[str]:
    """The model's follow-ups: bullets and blanks dropped, each cut short, no
    repeats, at most ``MAX_STEPS``."""
    cleaned: list[str] = []
    for step in steps:
        text = " ".join(step.split()).lstrip("-*\u00b7\u2022 ").strip()
        if len(text) > MAX_STEP_CHARS:
            text = text[: MAX_STEP_CHARS - 1].rstrip() + "\u2026"
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned[:MAX_STEPS]


def _field(data: Any, key: str) -> str | None:
    if isinstance(data, Mapping):
        value = data.get(key)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        return None if value is None else str(value)  # pyright: ignore[reportUnknownArgumentType]
    return None


def symbol_outcomes(work: Mapping[str, Mapping[str, Any]]) -> list[SymbolOutcome]:
    """One entry per symbol from ``state["work"]``: its ``final`` decision and
    its ``order`` result, exactly as the stages stored them."""
    return [
        SymbolOutcome(
            symbol=symbol,
            rating=_field(entry.get("final"), "rating"),
            target_weight_pct=_field(entry.get("final"), "target_weight_pct"),
            order_status=_field(entry.get("order"), "status"),
        )
        for symbol, entry in work.items()
    ]


def build_conclusion(
    summary: str | None,
    next_steps: list[str],
    work: Mapping[str, Mapping[str, Any]],
    absences: list[Absence] | None = None,
    switches: list[Switch] | None = None,
) -> Conclusion:
    return Conclusion(
        summary=(summary or "").strip(),
        next_steps=clean_steps(next_steps),
        symbols=symbol_outcomes(work),
        absences=absences or [],
        switches=switches or [],
    )
