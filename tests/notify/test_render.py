"""The rich push renderers: wording, escaping, limits, privacy."""

from datetime import UTC, datetime, timedelta

import pytest

from notify.models import TELEGRAM_SAFE_CHARS, NoticeKind, RichMessage, Section
from notify.render import (
    DataProblemLine,
    SymbolLine,
    WakeStatus,
    ago_text,
    clip_sentences,
    render_conclusion,
    render_data_lines,
    render_incomplete,
    render_news_wake,
    safe_message,
    when_text,
)

NOW = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
PUBLISHED = NOW - timedelta(seconds=20)


def wake(**changes: object) -> RichMessage:
    values: dict[str, object] = {
        "headline": "Fed cuts rates by 50bp, a surprise",
        "source": "fed",
        "published_at": PUBLISHED,
        "now": NOW,
        "reason": "The decision came a week early.",
        "score": 9,
        "held_affected": ["NVDA", "QQQ"],
        "status": WakeStatus.STARTING,
        "wakes_today": 2,
        "max_per_day": 6,
    }
    values.update(changes)
    return render_news_wake(**values)  # type: ignore[arg-type]


def test_news_wake_telegram_html() -> None:
    assert wake().html() == (
        "<b>🚨 Fed cuts rates by 50bp, a surprise</b>\n"
        "<i>Federal Reserve · just now</i>\n"
        "\n"
        "<b>🟢 A meeting is about to start</b>\n"
        "Wake 2 today · 4 left\n"
        "\n"
        "<b>Why this woke you</b>\n"
        "The decision came a week early.\n"
        "Touches your holdings: NVDA, QQQ."
    )


def test_news_wake_plain_text() -> None:
    message = wake()
    assert message.title == "🚨 Fed cuts rates by 50bp, a surprise"
    assert message.plain() == (
        "🚨 Fed cuts rates by 50bp, a surprise\n"
        "Federal Reserve · just now\n"
        "\n"
        "🟢 A meeting is about to start\n"
        "Wake 2 today · 4 left\n"
        "\n"
        "Why this woke you\n"
        "The decision came a week early.\n"
        "Touches your holdings: NVDA, QQQ."
    )


@pytest.mark.parametrize(
    ("status", "circle", "emoji", "words"),
    [
        (WakeStatus.STARTING, "🟢", "🚨", "A meeting is about to start"),
        (WakeStatus.QUEUED, "⚪", "📋", "noted for the next meeting"),
        (WakeStatus.DECIDING, "🟡", "⏳", "Deciding whether to hold a meeting"),
        (WakeStatus.NOTHING, "⚫", "📰", "No meeting was started this time"),
    ],
)
def test_each_wake_status_has_its_own_circle_icon_and_wording(
    status: WakeStatus, circle: str, emoji: str, words: str
) -> None:
    message = wake(status=status)
    assert message.emoji == emoji
    assert message.status.startswith(circle)
    assert words in message.status
    assert f"<b>{circle}" in message.html()
    # "about to start" is only ever used for STARTING.
    if status is not WakeStatus.STARTING:
        assert "about to start" not in message.plain()


def test_only_a_started_meeting_shows_the_wake_count() -> None:
    assert "Wake 2 today" in wake(status=WakeStatus.STARTING).plain()
    for status in (WakeStatus.QUEUED, WakeStatus.DECIDING, WakeStatus.NOTHING):
        assert "Wake 2" not in wake(status=status).plain()
        assert "4 left" not in wake(status=status).plain()


def test_a_decision_is_not_promised_for_a_slow_check() -> None:
    plain = wake(status=WakeStatus.DECIDING).plain()
    assert "If a meeting is held, its result comes as another message." in plain


def test_no_held_symbol_and_no_reason_says_only_the_score() -> None:
    message = wake(reason="", held_affected=[])
    assert "Rated 9 out of 10, above the wake line." in message.plain()
    assert "holdings" not in message.plain()


def test_wake_without_counts_omits_the_count_line() -> None:
    plain = wake(wakes_today=None, max_per_day=None).plain()
    assert "today" not in plain
    assert " left" not in plain


def test_the_remaining_count_never_goes_negative() -> None:
    assert "· 0 left" in wake(wakes_today=9, max_per_day=6).plain()


def test_heads_up_is_calendar_style_and_starts_no_meeting() -> None:
    message = wake(
        headline="CPI is out in 12 minutes",
        source="bls",
        heads_up=True,
        held_affected=[],
        reason="Inflation moves rate expectations.",
    )
    assert message.plain() == (
        "🗓 CPI is out in 12 minutes\n"
        "BLS · scheduled event\n"
        "\n"
        "🔵 A reminder only\n"
        "No meeting will be started.\n"
        "\n"
        "Why you are reminded\n"
        "Inflation moves rate expectations."
    )
    assert "woke" not in message.plain()


def test_an_unknown_source_is_shown_as_it_is() -> None:
    assert "weird_feed · just now" in wake(source="weird_feed").plain()


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (5, "just now"),
        (300, "5 min ago"),
        (7300, "2 h ago"),
        (200000, "2 d ago"),
        (-30, "just now"),
    ],
)
def test_ago_text(seconds: int, words: str) -> None:
    assert ago_text(NOW - timedelta(seconds=seconds), NOW) == words


def test_when_text_shows_new_york_and_utc() -> None:
    moment = datetime(2026, 12, 10, 13, 30, tzinfo=UTC)
    assert when_text(moment) == "Dec 10, 8:30 New York (UTC Dec 10, 13:30)"


# --- escaping and limits ---

HOSTILE = [
    "<script>alert(1)</script>",
    "AT&T <b>bold</b> & more",
    "He said \"buy\" and 'sell' <i>",
    "emoji \U0001f680\U0001f4a5 &amp; already escaped",
    "A" * 5000,
]


@pytest.mark.parametrize("text", HOSTILE)
def test_dynamic_text_is_escaped_in_the_html(text: str) -> None:
    message = wake(headline=text, reason=text, source=text)
    html = message.html()
    assert "<script>" not in html
    assert "<b>bold</b>" not in html
    # Every tag left in the text is one the renderer wrote itself.
    stripped = html
    for tag in ("<b>", "</b>", "<i>", "</i>"):
        stripped = stripped.replace(tag, "")
    assert "<" not in stripped
    assert ">" not in stripped
    assert "&" not in stripped.replace("&amp;", "").replace("&lt;", "").replace(
        "&gt;", ""
    )


def test_escaped_text_is_exact() -> None:
    message = wake(headline="AT&T <b>x</b>", reason="a < b", held_affected=[])
    assert message.html().startswith("<b>🚨 AT&amp;T &lt;b&gt;x&lt;/b&gt;</b>")
    assert "a &lt; b" in message.html()
    assert message.plain().startswith("🚨 AT&T <b>x</b>")


def test_a_huge_message_is_cut_well_under_the_telegram_limit() -> None:
    lines = tuple("L" * 390 for _ in range(40))
    message = RichMessage(
        kind=NoticeKind.NEWS,
        emoji="📰",
        headline="H" * 5000,
        subline="S" * 5000,
        sections=(Section(heading="Head", lines=lines),),
    )
    for text in (message.plain(), message.html()):
        assert len(text.encode("utf-16-le")) // 2 <= TELEGRAM_SAFE_CHARS + 200
        assert len(text) < 4096
    assert message.html().startswith("<b>")
    assert message.html().count("<b>") == message.html().count("</b>")


def test_emoji_heavy_text_is_counted_in_utf16_units() -> None:
    message = RichMessage(
        kind=NoticeKind.NEWS,
        emoji="📰",
        headline="h",
        sections=(
            Section(heading="x", lines=tuple("\U0001f680" * 200 for _ in range(30))),
        ),
    )
    assert len(message.html().encode("utf-16-le")) // 2 < 4096


# --- conclusion ---

STARTED_NEXT = datetime(2026, 12, 11, 13, 30, tzinfo=UTC)
CPI = ("Consumer Price Index", datetime(2026, 12, 10, 13, 30, tzinfo=UTC))
HOLDS = [
    SymbolLine("NVDA", "hold", "0.10", "none"),
    SymbolLine("QQQ", "hold", "0.20", "none"),
]


def conclusion(**changes: object) -> RichMessage:
    values: dict[str, object] = {
        "kind": "news",
        "duration_min": 4,
        "summary": "The cut is good news, but the price already moved.",
        "symbols": HOLDS,
        "model_steps": ["Watch the NVDA support near 900"],
        "next_meeting": datetime(2026, 12, 11, 13, 30, tzinfo=UTC),
        "next_release": CPI,
        "queued_symbols": [],
    }
    values.update(changes)
    return render_conclusion(**values)  # type: ignore[arg-type]


def test_conclusion_plain_text() -> None:
    assert conclusion().plain() == (
        "✅ Meeting result: no change, keep holding\n"
        "News meeting · took 4 min\n"
        "\n"
        "⚪ No change\n"
        "\n"
        "In one line\n"
        "The cut is good news, but the price already moved.\n"
        "\n"
        "Symbols\n"
        "NVDA Hold · no order\n"
        "QQQ Hold · no order\n"
        "\n"
        "Next\n"
        "· Watch the NVDA support near 900\n"
        "· Next scheduled meeting: Dec 11, 8:30 New York (UTC Dec 11, 13:30)\n"
        "· Next key data: Dec 10, 8:30 New York (UTC Dec 10, 13:30) "
        "Consumer Price Index"
    )


def test_conclusion_html_marks_the_headline_and_headings() -> None:
    html = conclusion().html()
    assert html.startswith(
        "<b>✅ Meeting result: no change, keep holding</b>\n"
        "<i>News meeting · took 4 min</i>\n"
        "\n"
        "<b>⚪ No change</b>"
    )
    assert "<b>In one line</b>" in html
    assert "<b>Symbols</b>" in html
    assert "<b>Next</b>" in html


def test_a_buy_with_a_queued_order_is_named_and_weighted() -> None:
    message = conclusion(
        symbols=[SymbolLine("NVDA", "buy", "0.125", "queued"), HOLDS[1]],
        queued_symbols=["NVDA"],
        model_steps=[],
    )
    text = message.plain()
    assert message.headline == "Meeting result: NVDA Buy"
    assert "NVDA Buy · order queued for the open · target weight 12.5%" in text
    assert "· Queued orders go out at the open: NVDA" in text


def test_a_buy_without_an_order_never_claims_one() -> None:
    text = conclusion(
        symbols=[SymbolLine("NVDA", "buy", "0.10", "none")], model_steps=[]
    ).plain()
    assert "NVDA Buy · no order · target weight 10%" in text
    assert "order placed" not in text
    assert "order filled" not in text


@pytest.mark.parametrize(
    ("status", "word"),
    [
        ("filled", "order filled"),
        ("submitted", "order placed"),
        ("rejected", "order rejected"),
        ("error", "order error"),
        ("uncertain", "order unconfirmed, check by hand"),
        ("mystery", "mystery"),
    ],
)
def test_order_status_words(status: str, word: str) -> None:
    line = SymbolLine("NVDA", "sell", "0", status)
    assert word in conclusion(symbols=[line]).plain()


def test_a_cancelled_decision_shows_no_rating() -> None:
    message = conclusion(symbols=[SymbolLine("NVDA", None, None, "none")])
    assert "NVDA · no order" in message.plain()
    assert message.headline == "Meeting result: meeting over"


def test_review_rating_asks_for_review() -> None:
    message = conclusion(symbols=[SymbolLine("NVDA", "review", "0", None)])
    assert message.headline == "Meeting result: needs review: NVDA"


def test_many_moving_symbols_are_abbreviated_in_the_headline() -> None:
    lines = [SymbolLine(s, "buy", "0.1", None) for s in ("A", "B", "C", "D")]
    assert conclusion(symbols=lines).headline == "Meeting result: A Buy, B Buy, C Buy…"


def test_missing_pieces_stay_missing() -> None:
    message = conclusion(
        summary="",
        symbols=[],
        model_steps=[],
        next_meeting=None,
        next_release=None,
        duration_min=None,
    )
    assert (
        message.plain()
        == "✅ Meeting result: meeting over\nNews meeting\n\n⚪ No change"
    )
    assert message.sections == ()


@pytest.mark.parametrize(
    ("symbols", "status"),
    [
        (HOLDS, "⚪ No change"),
        ([SymbolLine("NVDA", "buy", "0.1", "submitted")], "🟢 Positions adjusted"),
        ([SymbolLine("NVDA", "review", "0", None)], "🟡 Needs review"),
        (
            [SymbolLine("NVDA", "buy", "0.1", "rejected")],
            "🔴 An order had a problem, please check",
        ),
        (
            [SymbolLine("NVDA", "hold", "0", "uncertain")],
            "🔴 An order had a problem, please check",
        ),
    ],
)
def test_the_conclusion_status_line_has_a_circle_for_each_outcome(
    symbols: list[SymbolLine], status: str
) -> None:
    assert conclusion(symbols=symbols).status == status


def test_short_meeting_and_unknown_kind() -> None:
    message = conclusion(kind="custom", duration_min=0)
    assert message.subline == "custom · took under 1 min"


def test_model_steps_come_before_computed_lines_and_are_capped() -> None:
    message = conclusion(model_steps=["x" * 500], next_release=None)
    steps = message.sections[-1].lines
    assert steps[0].startswith("· xxx")
    assert len(steps[0]) <= 122
    assert steps[1].startswith("· Next scheduled meeting")


def test_the_conclusion_shows_no_money() -> None:
    text = conclusion(symbols=[SymbolLine("NVDA", "buy", "0.12", "filled")]).plain()
    for word in ("$", "USD", "equity", "cash", "cost", "profit"):
        assert word not in text


@pytest.mark.parametrize("reason", ["timeout", "failed", "interrupted"])
def test_incomplete_is_short_and_honest(reason: str) -> None:
    message = render_incomplete(kind="premarket", reason=reason)
    assert message.headline == "Meeting did not finish"
    assert message.subline == "Pre-market meeting"
    assert message.status == "🔴 No conclusion reached"
    assert "conclusion" in message.plain() or "time limit" in message.plain()
    assert len(message.plain()) < 260


# --- summary clipping ---


def test_a_short_summary_is_kept_whole() -> None:
    assert clip_sentences("  one\n two  ", 50) == "one two"


def test_a_long_summary_is_cut_at_a_sentence_end() -> None:
    text = "First sentence is here. " * 3 + "Tail " * 100
    assert clip_sentences(text, 60) == "First sentence is here. First sentence is here."


def test_without_sentences_it_cuts_at_a_word() -> None:
    cut = clip_sentences("word " * 100, 33)
    assert cut.endswith("…")
    assert not cut.endswith(" …")
    assert len(cut) <= 34


def test_without_any_break_it_cuts_hard() -> None:
    assert clip_sentences("x" * 100, 10) == "x" * 9 + "…"


# --- defensive building ---


def test_safe_message_falls_back_when_building_raises() -> None:
    sentinel = wake()

    def boom() -> RichMessage:
        raise ValueError("bad data")

    assert safe_message(boom, lambda: sentinel) is sentinel
    assert safe_message(lambda: wake(), lambda: sentinel) is not sentinel


def test_a_first_sentence_a_little_over_the_limit_is_finished_when_stretched() -> None:
    sentence = "The trend is not repaired and volume is thin, so no entry for now."
    text = sentence + " There is more to say" * 20
    assert len(sentence) > 40
    assert clip_sentences(text, 40, stretch=2.0) == sentence
    assert clip_sentences(text, 40).endswith("…")


def test_stretching_never_goes_past_the_stretched_limit() -> None:
    text = "a very long line without any full stop " * 30
    cut = clip_sentences(text, 40, stretch=1.5)
    assert len(cut) <= 61


def test_many_symbols_fold_the_plain_holds_into_one_line() -> None:
    holds = [SymbolLine(s, "hold", "0", "none") for s in ("A", "B", "C", "D", "E", "F")]
    text = conclusion(
        symbols=[SymbolLine("NVDA", "buy", "0.10", "queued"), *holds],
        queued_symbols=["NVDA"],
        model_steps=[],
    ).plain()
    assert "7 symbols analysed" in text
    assert "NVDA Buy" in text
    assert "holding 6: A, B, C, D, E, F" in text
    assert "A Hold" not in text


def test_a_hold_with_an_order_problem_stays_on_its_own_line() -> None:
    holds = [SymbolLine(s, "hold", "0", "none") for s in ("A", "B", "C", "D")]
    text = conclusion(
        symbols=[*holds, SymbolLine("E", "hold", "0", "error")], model_steps=[]
    ).plain()
    assert "holding 4: A, B, C, D" in text
    assert "E Hold" in text


def test_few_symbols_keep_one_line_each() -> None:
    text = conclusion(symbols=HOLDS, model_steps=[]).plain()
    assert "analysed" not in text
    assert "NVDA Hold" in text


def test_data_lines_are_fixed_words_around_the_detail() -> None:
    problems = [
        DataProblemLine(None, "breadth", "missing", "no market-data server"),
        DataProblemLine("NVDA", "bars", "stale", "last daily bar 2026-12-12"),
        DataProblemLine("NVDA", "bars", "stale", "last daily bar 2026-12-12"),
        DataProblemLine("NVDA", "odd source", "missing", "x"),
    ]
    assert render_data_lines(problems) == [
        "breadth missing",
        "NVDA bars stale (last daily bar 2026-12-12)",
        "NVDA odd source missing",
    ]
    assert render_data_lines([]) == []


def test_conclusion_data_section_only_when_there_are_lines() -> None:
    with_lines = conclusion(data_lines=["NVDA bars stale (x)"]).plain()
    assert "Data problems\nNVDA bars stale (x)" in with_lines
    assert "Data problems" not in conclusion().plain()


def test_a_missing_item_never_shows_its_raw_error_text() -> None:
    raw = "failed: HTTPError 500 at https://host/secret?token=abc " + "x" * 200
    problem = DataProblemLine("NVDA", "news", "missing", raw)
    assert render_data_lines([problem]) == ["NVDA news missing"]


def test_a_stale_detail_is_clipped_and_an_unknown_source_keeps_its_id() -> None:
    long = DataProblemLine("NVDA", "bars", "stale", "d" * 200)
    (line,) = render_data_lines([long])
    assert line == "NVDA bars stale (" + "d" * 80 + ")"
    assert render_data_lines([DataProblemLine(None, "odd", "stale", "y")]) == [
        "odd stale (y)"
    ]


def test_the_data_servers_item_shows_its_clipped_detail() -> None:
    down = DataProblemLine(None, "data servers", "missing", "not running: news, social")
    assert render_data_lines([down]) == [
        "data servers missing (not running: news, social)"
    ]
    long = DataProblemLine(None, "data servers", "missing", "n" * 200)
    (line,) = render_data_lines([long])
    assert line.endswith("(" + "n" * 80 + ")")
