from datetime import datetime, timedelta, timezone

import pytest

from backend.finder.feeds import clean_text, fetch_recent, parse_feed
from backend.net import FetchError

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>News</title>
<item><title>Project burns tokens</title><link>https://news.example/a</link>
<description>&lt;p&gt;It has &lt;b&gt;burned a total of&lt;/b&gt; 5 million ABC.&lt;/p&gt;</description>
<pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Old story</title><link>https://news.example/old</link>
<pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Bad link</title><link>javascript:alert(1)</link>
<pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>No date</title><link>https://news.example/nodate</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
<entry><title>TVL update</title><link rel="alternate" href="https://blog.example/tvl"/>
<summary>Our TVL hit $2 billion.</summary><updated>2026-12-27T08:00:00Z</updated></entry>
</feed>"""


def test_rss_items_are_plain_text():
    items = parse_feed(RSS)
    links = [i.link for i in items]
    assert links == ["https://news.example/a", "https://news.example/old"]
    assert "burned a total of 5 million ABC" in items[0].text
    assert "<" not in items[0].text


def test_atom_items():
    (item,) = parse_feed(ATOM)
    assert item.link == "https://blog.example/tvl"
    assert item.published == datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)


def test_doctype_and_entities_refused():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel></channel></rss>'
    with pytest.raises(FetchError):
        parse_feed(evil)


def test_broken_xml_refused():
    with pytest.raises(FetchError):
        parse_feed(b"<rss><channel>")


def test_fetch_recent_filters_age_duplicates_and_failures():
    calls = []

    def getter(url, timeout, max_bytes):
        calls.append(url)
        if url == "https://down.example/feed":
            raise FetchError("down")
        return RSS

    items, failed = fetch_recent(
        ["https://a.example/rss", "https://b.example/rss", "https://down.example/feed"], 3, NOW, getter
    )
    assert failed == 1
    assert [i.link for i in items] == ["https://news.example/a"]  # old item dropped, duplicate removed


def test_future_items_dropped():
    future = RSS.replace(b"Sat, 26 Dec 2026", b"Sun, 03 Jan 2027")
    items, _ = fetch_recent(["https://a.example/rss"], 3, NOW, lambda *a: future)
    assert items == []


def test_clean_text():
    assert clean_text("<p>a &amp; b</p>\n\n c") == "a & b c"
    assert clean_text(None) == ""
