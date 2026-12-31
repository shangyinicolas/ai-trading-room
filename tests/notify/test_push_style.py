"""The push style: labelled fields, a tickers line, and a link that is a word,
not a screenful of address."""

from datetime import UTC, datetime

from notify.models import TELEGRAM_SAFE_CHARS, NoticeKind, RichMessage, Section
from notify.render import (
    WakeStatus,
    render_news_wake,
)

NOW = datetime(2026, 12, 6, 14, 0, tzinfo=UTC)
LONG_URL = "https://news.example.com/rss/articles/" + "A1b2C3d4" * 40


def _message(**extra: object) -> RichMessage:
    return RichMessage(
        kind=NoticeKind.NEWS,
        emoji="📰",
        headline="Headline",
        **extra,  # pyright: ignore[reportArgumentType]
    )


def test_facts_are_labelled_lines_in_both_forms() -> None:
    message = _message(facts=(("Related", "NVDA TSM"),))
    assert "Related: NVDA TSM" in message.plain()
    assert "<b>Related:</b> NVDA TSM" in message.html()


def test_a_link_is_a_word_in_telegram_and_an_address_in_plain_text() -> None:
    message = _message(link=("Read it", LONG_URL))
    html = message.html()
    assert f'<a href="{LONG_URL}">Read it</a>' in html
    assert LONG_URL not in html.replace(f'href="{LONG_URL}"', "")
    assert f"Read it: {LONG_URL}" in message.plain()


def test_a_link_that_is_not_web_is_never_shown() -> None:
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "https://a b", ""):
        message = _message(link=("Read it", bad))
        assert "<a " not in message.html()
        assert "Read it" not in message.plain()


def test_a_quote_in_the_address_cannot_break_out_of_the_attribute() -> None:
    message = _message(link=("Read it", 'https://x.com/"><script>'))
    html = message.html()
    assert "<script>" not in html
    assert "&quot;" in html


def test_dynamic_text_in_facts_is_escaped() -> None:
    message = _message(facts=(("A<b>", "<i>x</i>"),))
    html = message.html()
    assert "<i>x</i>" not in html
    assert "&lt;i&gt;x&lt;/i&gt;" in html


def test_a_too_long_message_drops_the_link_before_any_section() -> None:
    long_line = "x" * 150
    sections = tuple(Section(heading=f"S{i}", lines=(long_line,) * 4) for i in range(6))
    message = _message(sections=sections, link=("Read it", LONG_URL))
    plain = message.plain()
    assert len(plain.encode("utf-16-le")) // 2 <= TELEGRAM_SAFE_CHARS
    assert LONG_URL not in plain
    assert "S0" in plain


def _wake(**extra: object) -> RichMessage:
    return render_news_wake(
        headline="Nvidia flags chip shipments",
        source="bloomberg",
        published_at=NOW,
        now=NOW,
        reason="Compliance review reaches Taiwan.",
        score=8,
        held_affected=["NVDA"],
        status=WakeStatus.STARTING,
        wakes_today=1,
        max_per_day=4,
        **extra,  # pyright: ignore[reportArgumentType]
    )


def test_a_news_alert_has_tickers_rating_and_a_source_link() -> None:
    message = _wake(
        tickers=["NVDA", "SOXL", "TSM"],
        direction="bearish",
        urgency="today",
        url=LONG_URL,
    )
    plain = message.plain()
    assert "Related: NVDA SOXL TSM" in plain
    assert "Rating: 8/10 · bearish · today" in plain
    assert f'<a href="{LONG_URL}">Read it</a>' in message.html()


def test_a_news_alert_in_english() -> None:
    message = _wake(
        tickers=["NVDA"], direction="neutral", urgency="watch", url=LONG_URL
    )
    plain = message.plain()
    assert "Related: NVDA" in plain
    assert "Rating: 8/10 · neutral · watch" in plain
    assert "Read it" in message.html()


def test_a_news_alert_without_the_new_fields_still_works() -> None:
    message = _wake()
    assert message.facts == ()
    assert message.link is None
    assert "Related" not in message.plain()


def test_more_than_eight_tickers_are_cut() -> None:
    message = _wake(tickers=[f"T{i}" for i in range(12)])
    assert "T7" in message.plain()
    assert "T8" not in message.plain()
