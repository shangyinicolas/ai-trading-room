"""Key and balance problems are pushed once per cooldown, name the provider and
the fix, and never carry key text or raise."""

from datetime import UTC, datetime, timedelta

from core.clock import FixedClock
from meeting.config import RecoveryConfig
from meeting.recovery import Reason
from meeting.recovery_alerts import RecoveryAlerts
from notify.models import Notice, RichMessage
from notify.settings import NotifyPrefs

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[Notice | RichMessage] = []
        self.fail = fail

    async def send(self, notice: Notice | RichMessage) -> bool:
        if self.fail:
            raise RuntimeError("push down")
        self.sent.append(notice)
        return True


def _alerts(sender: Recorder, clock: FixedClock) -> RecoveryAlerts:
    return RecoveryAlerts(
        sender,
        NotifyPrefs(),
        clock,
        RecoveryConfig(alert_cooldown_minutes=60),
    )


async def test_auth_pushes_once_per_cooldown_and_again_after() -> None:
    clock = FixedClock(NOW)
    sender = Recorder()
    alerts = _alerts(sender, clock)
    await alerts.provider_failed("anthropic", Reason.AUTH)
    await alerts.provider_failed("anthropic", Reason.AUTH)
    assert len(sender.sent) == 1
    clock.set(NOW + timedelta(minutes=61))
    await alerts.provider_failed("anthropic", Reason.AUTH)
    assert len(sender.sent) == 2


async def test_another_provider_or_problem_pushes_on_its_own() -> None:
    sender = Recorder()
    alerts = _alerts(sender, FixedClock(NOW))
    await alerts.provider_failed("anthropic", Reason.AUTH)
    await alerts.provider_failed("openai", Reason.AUTH)
    await alerts.provider_failed("anthropic", Reason.QUOTA)
    assert len(sender.sent) == 3


async def test_the_message_names_the_provider_and_the_fix_only() -> None:
    sender = Recorder()
    await _alerts(sender, FixedClock(NOW)).provider_failed("anthropic", Reason.QUOTA)
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    text = message.plain()
    assert "anthropic is out of balance" in text
    assert "Top up at the provider's console" in text
    assert "sk-" not in text


async def test_a_rejected_key_names_the_provider() -> None:
    sender = Recorder()
    await _alerts(sender, FixedClock(NOW)).provider_failed("openai", Reason.AUTH)
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert "openai's key was rejected or is not set" in message.plain()


async def test_other_reasons_push_nothing() -> None:
    sender = Recorder()
    alerts = _alerts(sender, FixedClock(NOW))
    for reason in (Reason.TIMEOUT, Reason.RATE_LIMIT, Reason.PROVIDER_PAUSED):
        await alerts.provider_failed("anthropic", reason)
    assert sender.sent == []


async def test_a_failing_sender_never_raises() -> None:
    await _alerts(Recorder(fail=True), FixedClock(NOW)).provider_failed(
        "anthropic", Reason.AUTH
    )
