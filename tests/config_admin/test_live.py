"""LiveConfig keeps the page's scheduler state true even when a reload fails."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from backend.config_admin.live import LiveConfig


class _BrokenScheduler:
    """Stops the loop, then fails, like a loop that raised while stopping."""

    def __init__(self) -> None:
        self.running = True

    async def apply(self, settings: Any) -> None:
        self.running = False
        raise RuntimeError("loop raised while stopping")


async def test_scheduler_state_is_updated_when_apply_fails(tmp_path: Path) -> None:
    scheduler = _BrokenScheduler()
    services = SimpleNamespace(lists=SimpleNamespace(scheduler_on=True))
    live = LiveConfig(
        tmp_path, cast(Any, None), cast(Any, scheduler), cast(Any, services)
    )
    with pytest.raises(RuntimeError):
        await live.reload("scheduler")
    assert services.lists.scheduler_on is False


async def test_meeting_reload_updates_the_provider_breaker(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from core.clock import FixedClock
    from meeting.breaker import ProviderBreakers
    from meeting.config import ProviderBreakerConfig

    breakers = ProviderBreakers(
        ProviderBreakerConfig(), FixedClock(datetime(2026, 11, 30, tzinfo=UTC))
    )
    meetings = SimpleNamespace(provider_breaker=ProviderBreakerConfig(failures=7))
    runner = SimpleNamespace(update_config=lambda **_: None)
    services = SimpleNamespace(reflector=None, breakers=breakers, recovery_alerts=None)
    live = LiveConfig(tmp_path, cast(Any, runner), cast(Any, None), cast(Any, services))
    live._load_meeting_configs = lambda: (None, meetings, None)  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    await live.reload("meeting")
    assert breakers.config.failures == 7


async def test_notify_reload_changes_the_push_settings_in_place(
    tmp_path: Path,
) -> None:
    from notify.settings import NotifyPrefs

    (tmp_path / "local").mkdir()
    prefs = NotifyPrefs()
    services = SimpleNamespace(notify_prefs=prefs)
    live = LiveConfig(tmp_path, cast(Any, None), cast(Any, None), cast(Any, services))
    (tmp_path / "local" / "notify.yaml").write_text(
        "telegram:\n  role_line_chars: 60\n", "utf-8"
    )
    await live.reload("notify")
    assert prefs.telegram.role_line_chars == 60
    (tmp_path / "local" / "notify.yaml").unlink()
    await live.reload("notify")
    assert prefs.telegram.role_line_chars == 140


async def test_meeting_reload_updates_the_alert_cooldown_and_the_runner(
    tmp_path: Path,
) -> None:
    from datetime import UTC, datetime

    from core.clock import FixedClock
    from meeting.config import ProviderBreakerConfig, RecoveryConfig
    from meeting.recovery_alerts import RecoveryAlerts
    from notify.settings import NotifyPrefs

    class Sink:
        async def send(self, notice: object) -> bool:
            return True

    alerts = RecoveryAlerts(
        Sink(),  # type: ignore[arg-type]
        NotifyPrefs(),
        FixedClock(datetime(2026, 12, 8, tzinfo=UTC)),
        RecoveryConfig(),
    )
    new = RecoveryConfig(alert_cooldown_minutes=5)
    meetings = SimpleNamespace(provider_breaker=ProviderBreakerConfig(), recovery=new)
    given: dict[str, Any] = {}
    runner = SimpleNamespace(update_config=lambda **kw: given.update(kw))
    services = SimpleNamespace(reflector=None, breakers=None, recovery_alerts=alerts)
    live = LiveConfig(tmp_path, cast(Any, runner), cast(Any, None), cast(Any, services))
    live._load_meeting_configs = lambda: (None, meetings, None)  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]
    await live.reload("meeting")
    assert alerts._config.alert_cooldown_minutes == 5  # pyright: ignore[reportPrivateUsage]
    assert given["meetings"].recovery.alert_cooldown_minutes == 5
