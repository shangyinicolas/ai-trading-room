"""LLM spending split by model and by role, read-only for the growth page, so
two models on the same seat can be compared (cost per meeting, not per call)."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from backend.auth import Session
from backend.services import AppServices
from core.clock import NEW_YORK
from meeting.store import LlmUsageRow

type CostWindow = Literal["today", "week", "month", "all"]


class ModelCostOut(BaseModel):
    model: str
    provider: str | None
    """Who serves it, from pricing.yaml; None when it is no longer priced."""
    calls: int
    meetings: int
    """Meetings in which at least one role used this model."""
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: str
    cost_aud: str
    per_meeting_usd: str
    """cost_usd divided by meetings."""


class RoleModelCostOut(BaseModel):
    model: str
    provider: str | None
    calls: int
    meetings: int
    cost_usd: str
    per_meeting_usd: str
    """What this role cost per meeting on this model: the number to compare."""


class RoleCostOut(BaseModel):
    role_id: str
    display_name: str
    current_model: str | None
    """The model the role is set to now; None for a removed role."""
    cost_usd: str
    models: list[RoleModelCostOut]
    """Most expensive first."""


class CostsOut(BaseModel):
    window: CostWindow
    since: datetime | None
    """Start of the window (New York midnight); None for all time."""
    total_usd: str
    total_aud: str
    meetings: int
    models: list[ModelCostOut]
    """Most expensive first."""
    roles: list[RoleCostOut]
    """Most expensive first."""
    daily_budget_usd: str | None
    monthly_budget_usd: str | None
    today_usd: str
    month_usd: str


def _ny_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=NEW_YORK)


def window_start(window: CostWindow, today: date) -> datetime | None:
    """New York midnight that opens ``window``: today, the last 7 days counting
    today, this calendar month, or None for everything."""
    if window == "today":
        return _ny_midnight(today)
    if window == "week":
        return _ny_midnight(today - timedelta(days=6))
    if window == "month":
        return _ny_midnight(today.replace(day=1))
    return None


def _per(total: Decimal, count: int) -> str:
    return str((total / count).quantize(Decimal("0.0001")) if count else Decimal(0))


def _sum_usd(rows: list[LlmUsageRow]) -> Decimal:
    return sum((r.cost_usd for r in rows), Decimal(0))


def build_costs(
    window: CostWindow,
    since: datetime | None,
    rows: list[LlmUsageRow],
    *,
    providers: dict[str, str],
    roles: dict[str, tuple[str, str | None]],
    today_rows: list[LlmUsageRow],
    month_rows: list[LlmUsageRow],
    daily_budget: Decimal | None,
    monthly_budget: Decimal | None,
) -> CostsOut:
    """Group ``rows`` by model and by role and model. ``roles`` maps a role id
    to its display name and current model."""
    by_model: dict[str, list[LlmUsageRow]] = defaultdict(list)
    by_role: dict[str, dict[str, list[LlmUsageRow]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in rows:
        by_model[row.model].append(row)
        by_role[row.role_id][row.model].append(row)

    models: list[ModelCostOut] = []
    for model, group in by_model.items():
        usd = _sum_usd(group)
        meetings = len({r.meeting_id for r in group})
        models.append(
            ModelCostOut(
                model=model,
                provider=providers.get(model),
                calls=len(group),
                meetings=meetings,
                input_tokens=sum(r.input_tokens for r in group),
                output_tokens=sum(r.output_tokens for r in group),
                cache_read_tokens=sum(r.cache_read_tokens for r in group),
                cost_usd=str(usd),
                cost_aud=str(sum((r.cost_aud for r in group), Decimal(0))),
                per_meeting_usd=_per(usd, meetings),
            )
        )
    models.sort(key=lambda m: Decimal(m.cost_usd), reverse=True)

    role_out: list[RoleCostOut] = []
    for role_id, per_model in by_role.items():
        entries: list[RoleModelCostOut] = []
        for model, group in per_model.items():
            usd = _sum_usd(group)
            meetings = len({r.meeting_id for r in group})
            entries.append(
                RoleModelCostOut(
                    model=model,
                    provider=providers.get(model),
                    calls=len(group),
                    meetings=meetings,
                    cost_usd=str(usd),
                    per_meeting_usd=_per(usd, meetings),
                )
            )
        entries.sort(key=lambda e: Decimal(e.cost_usd), reverse=True)
        name, current = roles.get(role_id, (role_id, None))
        role_out.append(
            RoleCostOut(
                role_id=role_id,
                display_name=name,
                current_model=current,
                cost_usd=str(sum((Decimal(e.cost_usd) for e in entries), Decimal(0))),
                models=entries,
            )
        )
    role_out.sort(key=lambda r: Decimal(r.cost_usd), reverse=True)

    return CostsOut(
        window=window,
        since=since,
        total_usd=str(_sum_usd(rows)),
        total_aud=str(sum((r.cost_aud for r in rows), Decimal(0))),
        meetings=len({r.meeting_id for r in rows}),
        models=models,
        roles=role_out,
        daily_budget_usd=None if daily_budget is None else str(daily_budget),
        monthly_budget_usd=None if monthly_budget is None else str(monthly_budget),
        today_usd=str(_sum_usd(today_rows)),
        month_usd=str(_sum_usd(month_rows)),
    )


def costs_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/costs")
    async def costs(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        _: Session,
        window: Annotated[CostWindow, Query()] = "week",
    ) -> CostsOut:
        services: AppServices = request.app.state.services
        today = services.lists.clock.now().astimezone(NEW_YORK).date()
        since = window_start(window, today)
        store = services.store
        rows = await store.llm_usage_since(since)
        today_rows = await store.llm_usage_since(window_start("today", today))
        month_rows = await store.llm_usage_since(window_start("month", today))
        pricing = services.pricing
        providers = (
            {name: price.provider for name, price in pricing.models.items()}
            if pricing is not None
            else {}
        )
        roles = {
            role.id: (role.display_name, role.model) for role in services.roles.roles
        }
        budget = services.budget
        return build_costs(
            window,
            since,
            rows,
            providers=providers,
            roles=roles,
            today_rows=today_rows,
            month_rows=month_rows,
            daily_budget=None if budget is None else budget.daily_budget_usd,
            monthly_budget=None if budget is None else budget.monthly_budget_usd,
        )

    return router
