"""The consideration list for the web page."""

import logging
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from core.clock import Clock
from core.settings import UniverseSettings
from meeting.broker_gateway import BrokerGateway, BrokerGatewayError
from meeting.store import MeetingStore
from universe.consideration import (
    SEED_SOURCE,
    check_undo,
    current_list,
    undoable,
)
from universe.seed import SeedData, build_seed

logger = logging.getLogger(__name__)
_CHANGES_SHOWN = 50


class ListEntryOut(BaseModel):
    symbol: str
    kind: Literal["etf", "stock", "other"]
    sector: str | None
    reason: str
    held: bool


class ListChangeOut(BaseModel):
    change_id: int
    symbol: str
    action: Literal["add", "remove"]
    reason: str
    source: str
    created_at: datetime
    undoable: bool


class WatchlistOut(BaseModel):
    entries: list[ListEntryOut]
    changes: list[ListChangeOut]
    """Newest first, the latest 50."""
    breadth: float | None
    """Breadth score at the last generation since the backend started."""
    seeded_at: datetime | None
    scheduler_on: bool


class SeedFailedError(Exception):
    """No symbol had data, so no list was generated."""


class ListService:
    def __init__(
        self,
        *,
        store: MeetingStore,
        universe: UniverseSettings,
        market: SeedData,
        readonly: BrokerGateway,
        clock: Clock,
        scheduler_on: bool,
    ) -> None:
        self.store = store
        self.universe = universe
        self.market = market
        self.readonly = readonly
        self.clock = clock
        self.scheduler_on = scheduler_on
        self.breadth: float | None = None

    def _kind(self, symbol: str) -> Literal["etf", "stock", "other"]:
        if symbol in self.universe.etfs:
            return "etf"
        if symbol in self.universe.stocks or symbol in self.universe.dynamic_entries():
            return "stock"
        return "other"

    async def _held(self) -> set[str]:
        try:
            account = await self.readonly.get_account()
        except BrokerGatewayError as error:
            logger.warning("no account for the list view: %s", error)
            return set()
        return {p.symbol for p in account.positions}

    async def view(self) -> WatchlistOut:
        changes = await self.store.list_changes()
        held = await self._held()
        seeds = [c for c in changes if c.source == SEED_SOURCE]
        return WatchlistOut(
            entries=[
                ListEntryOut(
                    symbol=e.symbol,
                    kind=self._kind(e.symbol),
                    sector=self.universe.sector_of(e.symbol),
                    reason=e.reason,
                    held=e.symbol in held,
                )
                for e in current_list(changes)
            ],
            changes=[
                ListChangeOut(
                    change_id=c.change_id,
                    symbol=c.symbol,
                    action=c.action.value,
                    reason=c.reason,
                    source=c.source,
                    created_at=c.created_at,
                    undoable=undoable(changes, c.change_id),
                )
                for c in reversed(changes[-_CHANGES_SHOWN:])
            ],
            breadth=self.breadth,
            seeded_at=seeds[-1].created_at if seeds else None,
            scheduler_on=self.scheduler_on,
        )

    async def seed(self) -> WatchlistOut:
        result = await build_seed(self.universe, self.market)
        if not result.entries:
            raise SeedFailedError("no symbol had market data")
        self.breadth = result.breadth
        await self.store.seed_list(result.entries, self.clock.now())
        if result.missing:
            logger.info("generated the list without: %s", ", ".join(result.missing))
        return await self.view()

    async def seed_if_missing(self) -> None:
        """Generate the list on first start; a failure only logs."""
        if await self.store.has_list():
            return
        try:
            await self.seed()
            logger.info("generated the consideration list")
        except Exception as error:
            logger.warning("could not generate the consideration list: %s", error)

    async def undo(self, change_id: int) -> WatchlistOut:
        """Undo one change; UndoRefusedError says why it cannot be undone."""
        changes = await self.store.list_changes()
        symbol, action = check_undo(changes, change_id, self.universe.list_pool())
        await self.store.add_list_change(
            symbol,
            action,
            "undone by hand",
            f"undo:{change_id}",
            self.clock.now(),
        )
        return await self.view()
