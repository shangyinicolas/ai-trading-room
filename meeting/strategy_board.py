"""The strategy library's ranking, for roles that use the strategy-library
skill."""

import logging
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from meeting.context import MeetingContext
from strategylab.models import Status, StrategyLabSnapshot, StrategyRecord, WindowStats

logger = logging.getLogger(__name__)

SKILL = "strategy-library"
MARKET_TZ = ZoneInfo("America/New_York")

HEADER = (
    "Strategy library ranking (shadow ledger computed {when} New York time; "
    "paper only, an equal share of each pool symbol, open to open after costs):"
)
GUIDANCE = (
    "Trial strategies show backtest numbers only, which are a reference, not a "
    "record. Demoted strategies are shown for comparison; do not lean on them."
)
_STATUS = {
    Status.ACTIVE: "active",
    Status.TRIAL: "trial, backtest only",
    Status.DEMOTED: "demoted, reference only",
}


async def _snapshot(ctx: MeetingContext) -> StrategyLabSnapshot | None:
    if ctx.strategy_lab_loaded:
        return ctx.strategy_lab
    ctx.strategy_lab_loaded = True
    try:
        latest = await ctx.store.latest_strategy_snapshot()
    except Exception:
        logger.warning("strategy snapshot could not be read", exc_info=True)
        return None
    if latest is None:
        return None
    try:
        ctx.strategy_lab = StrategyLabSnapshot.model_validate(latest[1])
    except ValidationError:
        logger.warning("strategy snapshot is unreadable; briefing skips it")
    return ctx.strategy_lab


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:+.1f}%"


def _numbers(window: WindowStats) -> str:
    hit = "n/a" if window.hit_rate is None else f"{window.hit_rate * 100:.0f}%"
    return (
        f"{window.days} sessions, return {_pct(window.total_return)} vs pool "
        f"{_pct(window.pool_return)}, max drawdown {_pct(window.max_drawdown)}, "
        f"beat SPY over 5 sessions {hit} of {window.matured} entries"
    )


def _line(record: StrategyRecord) -> str:
    window = record.live if record.ranked_on == "live" else record.backtest
    return (
        f"{record.rank}. {record.info.id} ({record.info.style}, "
        f"{_STATUS[record.status]}): {record.ranked_on} {_numbers(window)}"
    )


async def strategy_board_line(ctx: MeetingContext, role_id: str) -> str:
    """The ranking as one prompt block; empty unless the role has the skill
    and a readable snapshot exists."""
    try:
        skills = ctx.roles.get(role_id).skills
    except KeyError:
        return ""
    if SKILL not in skills:
        return ""
    snapshot = await _snapshot(ctx)
    if snapshot is None or not snapshot.strategies:
        return ""
    when = snapshot.computed_at.astimezone(MARKET_TZ).strftime("%Y-%m-%d %H:%M")
    lines = [_line(record) for record in snapshot.strategies]
    return "\n".join([HEADER.format(when=when), *lines, GUIDANCE])
