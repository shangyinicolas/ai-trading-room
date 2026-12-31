"""Analyst reports whose every claim cites a real tool result.

A claim survives only if it cites at least one call made in this report's
data gathering and every cited call returned usable data. Everything else is
dropped in code, never left to the model's honesty.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from meeting.toolbox import ToolOutcome


class Claim(BaseModel):
    text: str
    sources: list[str]
    """call_id values of the tool results this claim rests on."""
    stance: Literal["bullish", "neutral", "bearish"] = "neutral"
    """Whether this claim argues for buying, against it, or neither; the room
    shows it as an arrow beside the claim."""


class AnalystReport(BaseModel):
    view: Literal["bullish", "neutral", "bearish"]
    claims: list[Claim]
    data_gaps: list[str]
    """What the analyst needed but could not get; never filled from memory."""


@dataclass(frozen=True)
class VerifiedReport:
    view: str
    claims: tuple[Claim, ...]
    dropped: tuple[Claim, ...]
    data_gaps: tuple[str, ...]


def _bare(source: str) -> str:
    """A call id without the brackets the prompts show it in. Models copy the
    example "[role@stage#0-1]" whole into the sources, brackets included, which
    names a real call but would not match it."""
    return source.strip().removeprefix("[").removesuffix("]").strip()


def verify_report(
    report: AnalystReport, outcomes: Sequence[ToolOutcome]
) -> VerifiedReport:
    usable = {o.call_id for o in outcomes if o.is_usable}
    kept: list[Claim] = []
    dropped: list[Claim] = []
    for claim in report.claims:
        sources = [_bare(source) for source in claim.sources]
        if sources and all(source in usable for source in sources):
            kept.append(Claim(text=claim.text, sources=sources, stance=claim.stance))
        else:
            dropped.append(claim)
    return VerifiedReport(
        view=report.view,
        claims=tuple(kept),
        dropped=tuple(dropped),
        data_gaps=tuple(report.data_gaps),
    )


def render(report: VerifiedReport) -> str:
    lines = [f"View: {report.view}."]
    lines += [f"- {c.text} [{', '.join(c.sources)}]" for c in report.claims]
    if report.data_gaps:
        lines.append("Missing data: " + "; ".join(report.data_gaps))
    return "\n".join(lines)


def tool_results_text(outcomes: Sequence[ToolOutcome]) -> str:
    """The gathered data as the model sees it when writing its report."""
    if not outcomes:
        return "No tool results."
    return "\n".join(
        f"[{o.call_id}] {o.server}.{o.tool}({o.arguments}): {o.result}"
        for o in outcomes
    )
