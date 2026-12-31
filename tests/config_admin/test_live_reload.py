"""Saved settings reach the running objects: news monitor, prices, stock pool."""

import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
import yaml

from backend.config_admin.live import LiveConfig
from backend.news_control import NewsControl
from core.secrets import Secrets
from core.settings import load_example_settings
from meeting.costs import PricingConfig
from meeting.store import MeetingStore
from newswatch.assemble import assemble
from newswatch.models import Category
from newswatch.rules import WatchSets
from newswatch.service import NewsWatch
from newswatch.settings import NewsWatchSettings
from newswatch.store import NewsStore
from scheduler.settings import SchedulerSettings
from tests.newswatch.helpers import clock, make_item
from tests.newswatch.test_waker import Checker, Sender, Starter

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "config"


def _config_dir(tmp_path: Path, **local: dict[str, Any]) -> Path:
    config_dir = tmp_path / "config"
    (config_dir / "local").mkdir(parents=True)
    for example in CONFIG.glob("*.example.yaml"):
        shutil.copy(example, config_dir / example.name)
    for name, values in local.items():
        (config_dir / "local" / f"{name}.yaml").write_text(
            yaml.safe_dump(values), encoding="utf-8"
        )
    return config_dir


def _fed_item(n: int) -> Any:
    return make_item(
        f"FOMC raises the federal funds rate by {n} basis points",
        item_id=f"fed:{n}",
        source="fed",
        category=Category.MACRO,
        symbols=(),
        official=True,
    )


async def _watch() -> WatchSets:
    return WatchSets(holdings=frozenset({"ACME"}))


class _Dates:
    async def next_earnings(self, symbol: str) -> date | None:
        return None


@asynccontextmanager
async def _news(tmp_path: Path) -> AsyncIterator[tuple[NewsControl, Starter]]:
    """A news monitor with every source off, so items arrive only through
    ``on_items``; rules rate them (no model)."""
    path = tmp_path / "meetings.db"
    news = await NewsStore.open(path)
    meetings = await MeetingStore.open(path)
    starter = Starter()
    http = httpx.AsyncClient()

    def make(settings: NewsWatchSettings) -> NewsWatch:
        return assemble(
            settings=settings,
            secrets=Secrets.model_validate({}),
            client=http,
            clock=clock(),
            news_store=news,
            meeting_store=meetings,
            watch=_watch,
            llm=None,
            pricing=load_example_settings(PricingConfig, "pricing", CONFIG),
            shared_budget=lambda: cast(SchedulerSettings | None, None),
            notifier=Sender(),
            checker=Checker(),
            starter=starter,
            meeting_kinds=lambda: ("news",),
            dates=_Dates(),
            project_root=REPO,
        )

    quiet = NewsWatchSettings.model_validate(_quiet({}))
    control = NewsControl(make, make(quiet))
    try:
        yield control, starter
    finally:
        await control.close()
        await http.aclose()
        await news.close()
        await meetings.close()


def _quiet(waker: dict[str, Any]) -> dict[str, Any]:
    off = {"enabled": False}
    return {
        "sources": {
            name: off
            for name in (
                "alpaca",
                "fed",
                "white_house",
                "federal_register",
                "ustr",
                "sec_edgar",
                "bls",
            )
        },
        "earnings": off,
        "triage": {"batch_wait_s": 0},
        "waker": waker,
    }


def _live(config_dir: Path, control: NewsControl | None) -> tuple[LiveConfig, Any]:
    services = SimpleNamespace(news_control=control, newswatch=None)
    live = LiveConfig(config_dir, cast(Any, None), cast(Any, None), cast(Any, services))
    return live, services


def _rated(monitor: NewsWatch) -> int:
    return monitor.stats.rated_by_rules + monitor.stats.rated_by_model


async def _settled(monitor: NewsWatch, rated_before: int | None = None) -> None:
    """Wait until the monitor has handled what it was given, then give the
    waker time to finish. With ``rated_before`` it first waits for one more
    rated item. A fixed short pause after the queue emptied was a race: the
    queue is empty as soon as an item is taken, long before it is handled, so a
    busy machine failed the test."""
    import asyncio

    async with asyncio.timeout(15):
        while (  # noqa: ASYNC110
            rated_before is not None and _rated(monitor) <= rated_before
        ) or monitor._queue.qsize():  # pyright: ignore[reportPrivateUsage]
            await asyncio.sleep(0.01)
    await asyncio.sleep(2)


async def test_a_news_threshold_change_applies_to_new_items_without_a_restart(
    tmp_path: Path,
) -> None:
    config_dir = _config_dir(tmp_path, newswatch=_quiet({"threshold": 9}))
    async with _news(tmp_path) as (control, starter):
        first = control.monitor
        first.start()
        # Threshold 8 (the default) wakes the room for a rate decision.
        await first.on_items([_fed_item(50)])
        await _settled(first, 0)
        assert [s[2] for s in starter.started] == ["news:fed:50"]

        live, services = _live(config_dir, control)
        await live.reload("newswatch")

        assert services.newswatch is control.monitor
        assert control.monitor is not first
        assert control.monitor.settings.waker.threshold == 9
        # The rule score of a high-impact official item is 8: below 9 now.
        await control.monitor.on_items([_fed_item(75)])
        await _settled(control.monitor)
        assert [s[2] for s in starter.started] == ["news:fed:50"]
        assert control.monitor.stats.received == 2  # counters carried over


async def test_a_failing_rebuild_keeps_the_old_monitor_running(tmp_path: Path) -> None:
    config_dir = _config_dir(tmp_path, newswatch=_quiet({}))
    async with _news(tmp_path) as (control, _):
        control.monitor.start()
        old = control.monitor

        def broken(_: NewsWatchSettings) -> NewsWatch:
            raise RuntimeError("cannot build")

        control._build = broken  # pyright: ignore[reportPrivateUsage]
        live, _services = _live(config_dir, control)
        with pytest.raises(RuntimeError):
            await live.reload("newswatch")
        assert control.monitor is old
        assert old.running


async def test_reload_without_a_running_monitor_does_nothing(tmp_path: Path) -> None:
    live, services = _live(_config_dir(tmp_path, newswatch=_quiet({})), None)
    await live.reload("newswatch")
    assert services.newswatch is None


def _recorder() -> tuple[list[dict[str, Any]], Callable[..., None]]:
    calls: list[dict[str, Any]] = []

    def record(**kwargs: Any) -> None:
        calls.append(kwargs)

    return calls, record


async def test_new_prices_reach_the_runner_reflector_router_and_news(
    tmp_path: Path,
) -> None:
    pricing = yaml.safe_load((CONFIG / "pricing.example.yaml").read_text("utf-8"))
    pricing["models"]["claude-haiku-5-5"]["input_per_mtok_usd"] = "0.20"
    config_dir = _config_dir(tmp_path, pricing=pricing)
    runner_calls, runner_update = _recorder()
    reflector_calls, reflector_update = _recorder()
    routed: list[PricingConfig] = []
    rebuilt: list[NewsWatchSettings] = []

    class _Control:
        monitor = "new monitor"

        async def rebuild(self, settings: NewsWatchSettings) -> None:
            rebuilt.append(settings)

    services = SimpleNamespace(
        roles="roles",
        meetings="meetings",
        reflector=SimpleNamespace(update_config=reflector_update),
        llm_router=SimpleNamespace(update_pricing=routed.append),
        news_control=_Control(),
        newswatch=None,
        pricing=None,
    )
    runner = SimpleNamespace(update_config=runner_update)
    live = LiveConfig(
        config_dir, cast(Any, runner), cast(Any, None), cast(Any, services)
    )
    await live.reload("pricing")
    new = services.pricing
    assert new is not None
    assert str(new.models["claude-haiku-5-5"].input_per_mtok_usd) == "0.20"
    assert runner_calls == [{"pricing": new}]
    assert reflector_calls[0]["pricing"] is new
    assert routed == [new]
    # newswatch.yaml is missing here, so the monitor is left alone.
    assert rebuilt == []


async def test_a_new_stock_pool_reaches_meetings_lists_and_the_scheduler(
    tmp_path: Path,
) -> None:
    pool = yaml.safe_load((CONFIG / "universe.example.yaml").read_text("utf-8"))
    pool["stocks"]["ZZZZ"] = {"sector": "XLK"}
    config_dir = _config_dir(tmp_path, universe=pool)
    runner_calls, runner_update = _recorder()
    seen: list[Any] = []
    services = SimpleNamespace(
        lists=SimpleNamespace(universe=None), universe=None, news_control=None
    )
    live = LiveConfig(
        config_dir,
        cast(Any, SimpleNamespace(update_config=runner_update)),
        cast(Any, SimpleNamespace(update_universe=seen.append)),
        cast(Any, services),
    )
    await live.reload("universe")
    assert "ZZZZ" in services.universe.stocks
    assert services.lists.universe is services.universe
    assert runner_calls == [{"universe": services.universe}]
    assert seen == [services.universe]
