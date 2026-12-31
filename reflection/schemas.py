"""What the coach answers; every answer is validated, never parsed from text."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mistake(_Answer):
    role_id: str
    meeting_id: str
    what: str
    """What went wrong."""
    question: str
    """What the coach asks the role in the interview."""


class Findings(_Answer):
    headline: str
    """The "aha" in one sentence."""
    summary: str
    mistakes: list[Mistake] = []


class FollowUp(_Answer):
    question: str | None = None
    """One more question for the role, or None when the answer was enough."""


class LessonOp(_Answer):
    action: Literal["add", "replace", "remove", "confirm"]
    role_id: str
    lesson_id: int | None = None
    """The lesson to replace, remove or confirm."""
    text: str | None = None
    """The lesson in one English sentence (add and replace)."""
    basis: Literal["process", "outcome"] = "outcome"
    """process: a mistake visible in the record without knowing what the price
    did later; outcome: anything else (add and replace)."""


class SymbolLessonOp(_Answer):
    action: Literal["add", "replace", "remove", "confirm"]
    symbol: str
    lesson_id: int | None = None
    """The lesson to replace, remove or confirm."""
    text: str | None = None
    """The lesson in one English sentence (add and replace)."""


ProposalKind = Literal["prompt", "model", "add_role", "remove_role"]


class ProposalIn(_Answer):
    kind: ProposalKind
    role_id: str
    reason: str
    """Why."""
    prompt_text: str | None = None
    """The full new prompt (prompt, add_role), in English."""
    model: str | None = None
    """The new model (model, add_role)."""
    display_name: str | None = None
    description: str | None = None


class Verdict(_Answer):
    headline: str
    summary: str
    lessons: list[LessonOp] = []
    symbol_lessons: list[SymbolLessonOp] = []
    proposals: list[ProposalIn] = []
