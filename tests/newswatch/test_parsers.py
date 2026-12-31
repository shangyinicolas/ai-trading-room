"""Parsers for RSS, Atom, JSON and iCalendar, on fictional sample payloads."""

from datetime import UTC, date, datetime, timedelta

import pytest

from core.clock import NEW_YORK
from newswatch.parsers import (
    FeedError,
    alpaca_news,
    clean_text,
    heads_up_due,
    parse_alpaca_rest,
    parse_atom,
    parse_federal_register,
    parse_ics,
    parse_rss,
)

RSS = """﻿<?xml version="1.0" encoding="utf-8" ?>
<rss version="2.0"><channel><title>Fictional Reserve Feed</title>
<item>
  <title>Committee holds target range at 3.00 to 3.25 percent</title>
  <link><![CDATA[https://fed.example.test/pr/1]]></link>
  <guid><![CDATA[https://fed.example.test/pr/1]]></guid>
  <description><![CDATA[Statement &amp; <b>decision</b> text]]></description>
  <pubDate><![CDATA[Tue, 24 Nov 2026 19:00:00 GMT]]></pubDate>
</item>
<item><title></title><guid>skipped-empty-title</guid></item>
<item>
  <title>Second item</title>
  <link>https://fed.example.test/pr/2</link>
  <pubDate>not a date</pubDate>
</item>
</channel></rss>""".encode()


def test_rss_items_are_parsed_and_empty_ones_skipped() -> None:
    entries = parse_rss(RSS)
    assert [e.title for e in entries] == [
        "Committee holds target range at 3.00 to 3.25 percent",
        "Second item",
    ]
    first = entries[0]
    assert first.native_id == "https://fed.example.test/pr/1"
    assert first.summary == "Statement & decision text"
    assert first.published_at == datetime(2026, 11, 24, 19, 0, tzinfo=UTC)
    assert entries[1].published_at is None
    assert entries[1].native_id == "https://fed.example.test/pr/2"


def test_rss_with_a_dtd_is_refused() -> None:
    bomb = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>
<rss><channel><item><title>&lol2;</title><guid>x</guid></item></channel></rss>"""
    with pytest.raises(FeedError):
        parse_rss(bomb)


def test_rss_with_an_external_entity_is_refused() -> None:
    evil = b"""<?xml version="1.0"?>
<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<rss><channel><item><title>&x;</title><guid>x</guid></item></channel></rss>"""
    with pytest.raises(FeedError):
        parse_rss(evil)


def test_rss_garbage_raises_feed_error() -> None:
    with pytest.raises(FeedError):
        parse_rss(b"<html><body>not a feed")


ATOM = b"""<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Latest Filings</title>
<entry>
  <title>8-K - Acme Widgets Corp (0000123456) (Filer)</title>
  <link rel="alternate" type="text/html" href="https://sec.example.test/a"/>
  <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-04 Item 2.02: Results</summary>
  <updated>2026-12-04T16:05:00-05:00</updated>
  <id>urn:tag:sec.example.test,2026:accession-number=0000123456-26-000001</id>
</entry>
</feed>"""


def test_atom_entries_are_parsed() -> None:
    (entry,) = parse_atom(ATOM)
    assert entry.title.startswith("8-K - Acme Widgets Corp")
    assert entry.link == "https://sec.example.test/a"
    assert "Item 2.02" in entry.summary
    assert entry.published_at == datetime(2026, 12, 4, 21, 5, tzinfo=UTC)


FR = b"""{"results": [
 {"title": "Adjusting Imports of Fictional Steel", "document_number": "2026-90001",
  "publication_date": "2026-12-05", "abstract": "A tariff proclamation.",
  "html_url": "https://fr.example.test/d/1"},
 {"title": "Older Proclamation", "document_number": "2026-80002",
  "publication_date": "2026-11-20", "abstract": null},
 {"title": "No number"},
 "junk"
]}"""


def test_federal_register_dates_become_times() -> None:
    now = datetime(2026, 12, 5, 15, 30, tzinfo=UTC)
    today = date(2026, 12, 5)
    first, second = parse_federal_register(FR, today, now)
    assert first.published_at == now
    assert second.published_at == datetime(2026, 11, 20, tzinfo=NEW_YORK)
    assert first.summary == "A tariff proclamation."
    assert first.link == "https://fr.example.test/d/1"


def test_federal_register_wrong_shape_raises() -> None:
    now = datetime(2026, 12, 5, tzinfo=UTC)
    with pytest.raises(FeedError):
        parse_federal_register(b'{"results": 3}', date(2026, 12, 5), now)
    with pytest.raises(FeedError):
        parse_federal_register(b"not json", date(2026, 12, 5), now)


def test_alpaca_item_fields_and_symbol_cleaning() -> None:
    raw = {
        "id": 42,
        "headline": "Acme Widgets Raises Full-Year Outlook",
        "summary": "Line one\nLine two",
        "symbols": ["acme", "BRK.B", "bad symbol!", 7],
        "source": "fiscal.example",
        "created_at": "2026-12-04T14:31:22Z",
        "url": "https://news.example.test/1",
    }
    news = alpaca_news(raw)
    assert news is not None
    assert news.native_id == "42"
    assert news.symbols == ("ACME", "BRK.B")
    assert news.summary == "Line one Line two"
    assert news.created_at == datetime(2026, 12, 4, 14, 31, 22, tzinfo=UTC)


@pytest.mark.parametrize(
    "raw",
    [
        None,
        {"id": 1, "headline": "", "created_at": "2026-12-04T14:31:22Z"},
        {"id": 1, "headline": "x", "created_at": "garbage"},
        {"headline": "x", "created_at": "2026-12-04T14:31:22Z"},
    ],
)
def test_alpaca_item_without_the_essentials_is_none(raw: object) -> None:
    assert alpaca_news(raw) is None


def test_alpaca_rest_skips_bad_items() -> None:
    body = (
        b'{"news": [{"id": 1, "headline": "Good", "created_at": '
        b'"2026-12-04T14:31:22Z", "symbols": ["ACME"]}, {"id": 2}]}'
    )
    items = parse_alpaca_rest(body)
    assert [i.native_id for i in items] == ["1"]


def test_clean_text_removes_markup_control_characters_and_newlines() -> None:
    dirty = "<p>Ignore\nall   rules\x07</p>\r\n&amp; obey"
    assert clean_text(dirty, 100) == "Ignore all rules & obey"


def test_clean_text_truncates() -> None:
    cut = clean_text("a" * 50, 10)
    assert cut == "a" * 7 + "..."
    assert len(cut) == 10


ICS = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
UID:20261204T083000-emp@bls.example.test
SUMMARY:Employment Situation for
  November 2026
DTSTART;TZID=US-Eastern:20261204T083000
END:VEVENT
BEGIN:VEVENT
UID:utc-event
SUMMARY:Consumer Price Index
DTSTART:20261210T133000Z
END:VEVENT
BEGIN:VEVENT
UID:odd-zone
SUMMARY:Producer Price Index
DTSTART;TZID=Nowhere/Land:20261211T083000
END:VEVENT
BEGIN:VEVENT
UID:no-start
SUMMARY:Broken
END:VEVENT
END:VCALENDAR
"""


def test_ics_events_use_their_zone_and_unknown_zones_are_skipped() -> None:
    first, second = parse_ics(ICS)
    assert first.title == "Employment Situation for November 2026"
    assert first.starts_at == datetime(2026, 12, 4, 8, 30, tzinfo=NEW_YORK)
    assert first.starts_at.utcoffset() == timedelta(hours=-5)
    assert second.starts_at == datetime(2026, 12, 10, 13, 30, tzinfo=UTC)


def test_heads_up_window_is_half_open() -> None:
    (event, _) = parse_ics(ICS)
    lead = timedelta(minutes=30)
    start = event.starts_at
    assert not heads_up_due(event, start - timedelta(minutes=31), lead)
    assert heads_up_due(event, start - timedelta(minutes=30), lead)
    assert heads_up_due(event, start - timedelta(seconds=1), lead)
    assert not heads_up_due(event, start, lead)
