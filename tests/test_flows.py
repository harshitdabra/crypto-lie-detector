"""Fees, revenue and trading volume claims. All network calls are faked."""

import json

import pytest

from backend.config import claim_feeds, DEFAULT_CLAIM_FEEDS
from backend.finder.extract import extract
from backend.finder.registry import Registry, load_watchlist
from backend.measure import evm, flows
from backend.measure.dispatch import Readers
from backend.models import ClaimCreate
from backend.net import FetchError
from backend.wording import find_blocked_words
from tests.test_finder import ITEM, TODAY, cand, settings, watchlist, env  # noqa: F401
from backend.finder.pipeline import build


@pytest.mark.parametrize("text, kind, value, bound, period", [
    ("Uniswap monthly revenue of $2.5 million was reported.", "revenue", 2.5e6, "about", "30d"),
    ("Hyperliquid generated $40M in fees over the past 30 days.", "fees", 4e7, "about", "30d"),
    ("The DEX saw 24-hour trading volume topped $1.2B on Monday.", "volume", 1.2e9, "at_least", "24h"),
    ("Jupiter recorded over $10 billion in monthly volume.", "volume", 1e10, "at_least", "30d"),
    ("The protocol has generated $1.1B in cumulative fees.", "fees", 1.1e9, "about", "all"),
    ("Weekly fees reached $3M.", "fees", 3e6, "at_least", "7d"),
    ("It earned $900K in revenue over the last week.", "revenue", 9e5, "about", "7d"),
])
def test_flow_claims_are_found(text, kind, value, bound, period):
    (c,) = [c for c in extract(text) if c.kind == kind]
    assert (c.value, c.bound, c.period, c.usd) == (value, bound, period, True)


@pytest.mark.parametrize("text", [
    "Aave earned $3M in revenue.",               # no window
    "Its daily volume hit 5 million tokens.",    # not dollars
    "Revenue rose last year to $5M.",            # no window in the right place
])
def test_flow_claims_need_window_and_dollars(text):
    assert not [c for c in extract(text) if c.kind in ("fees", "revenue", "volume")]


def summary(**totals):
    return json.dumps({"name": "Example Labs", **totals}).encode()


def test_reader_picks_the_window():
    seen = []

    def getter(url, timeout, max_bytes):
        seen.append(url)
        return summary(total24h=10, total7d=70, total30d=300.5, totalAllTime=9000)

    assert flows.read_flow("https://d.example", "fees_usd", "example-labs.30d", getter=getter) == 300.5
    assert flows.read_flow("https://d.example", "revenue_usd", "example-labs.all", getter=getter) == 9000
    assert flows.read_flow("https://d.example", "dex_volume_usd", "example-labs.24h", getter=getter) == 10
    assert seen[0] == ("https://d.example/summary/fees/example-labs?dataType=dailyFees"
                       "&excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true")
    assert "dataType=dailyRevenue" in seen[1]
    assert seen[2] == ("https://d.example/summary/dexs/example-labs?"
                       "excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true")


@pytest.mark.parametrize("metric, ref, body", [
    ("fees_usd", "example-labs.1y", summary(total30d=1)),
    ("fees_usd", "../x.30d", summary(total30d=1)),
    ("other", "example-labs.30d", summary(total30d=1)),
    ("fees_usd", "example-labs.30d", summary(total30d=None)),
    ("fees_usd", "example-labs.30d", summary(total30d=-5)),
    ("fees_usd", "example-labs.30d", b"[]"),
])
def test_reader_rejects_bad_input(metric, ref, body):
    with pytest.raises(evm.MeasureError):
        flows.read_flow("https://d.example", metric, ref, getter=lambda *a: body)


def test_reader_failure_is_a_measure_error():
    def failing(*a):
        raise FetchError("down")
    with pytest.raises(evm.MeasureError):
        flows.read_flow("https://d.example", "fees_usd", "x.30d", getter=failing)


def test_fees_claim_is_built_and_held_for_review(watchlist, env):  # noqa: F811
    reg = Registry(watchlist=load_watchlist(watchlist))
    c = cand("fees", 4e7, None, "Example Labs generated $40M in fees over the past 30 days.", usd=True)
    c = type(c)(**{**c.__dict__, "period": "30d"})
    out = build(c, ITEM, reg, settings(), Readers(http=lambda *a: summary(total30d=41_000_000)), TODAY)
    p = out.payload
    assert p["metric"] == "fees_usd" and p["metric_ref"] == "example-labs.30d"
    assert p["metric_label"] == "Fees, past 30 days" and p["metric_unit"] == "USD"
    assert p["confidence"] == "medium"  # one tracker only, so it waits for review
    assert p["measured_value"] == 41_000_000 and "2.5% above" in p["verdict_summary"]
    assert not find_blocked_words(p["method"] + p["verdict_summary"])
    ClaimCreate.model_validate(p)


def test_flow_claim_without_window_is_skipped(watchlist, env):  # noqa: F811
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = build(cand("revenue", 3e6, None, "Example Labs revenue of $3M.", usd=True), ITEM, reg, settings(),
                Readers(http=lambda *a: summary(total30d=1)), TODAY)
    assert out.payload is None and "window" in out.reason


def test_claim_metric_ref_must_have_a_window():
    base = {"slug": "x-fees-1", "project_name": "X", "claim_quote": "q", "source_url": "https://a.example/s",
            "claim_date": "2026-12-27", "metric": "fees_usd", "metric_label": "Fees", "metric_unit": "USD",
            "claimed_value": 1, "chain": "multi-chain"}
    with pytest.raises(ValueError):
        ClaimCreate.model_validate({**base, "metric_ref": "example-labs"})
    ClaimCreate.model_validate({**base, "metric_ref": "example-labs.7d"})


def test_feed_defaults(monkeypatch):
    monkeypatch.setenv("PUBLIC_FEED_DEFAULTS", "1")
    feeds = claim_feeds(["https://mine.example/rss", DEFAULT_CLAIM_FEEDS[0]])
    assert feeds[0] == "https://mine.example/rss" and len(feeds) == len(set(feeds)) == len(DEFAULT_CLAIM_FEEDS) + 1
    monkeypatch.setenv("PUBLIC_FEED_DEFAULTS", "0")
    assert claim_feeds([]) == []


def test_feed_uses_full_story_text():
    from backend.finder.feeds import parse_feed
    raw = (b'<?xml version="1.0"?><rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
           b'<title>Example Labs update</title><link>https://news.example/a</link>'
           b'<pubDate>Mon, 28 Dec 2026 10:00:00 GMT</pubDate><description>Short summary.</description>'
           b'<content:encoded><![CDATA[<p>Example Labs generated $40M in fees over the past 30 days.</p>]]></content:encoded>'
           b'</item></channel></rss>')
    (item,) = parse_feed(raw)
    assert "past 30 days" in item.text and "Short summary" not in item.text
    assert [c.kind for c in extract(item.text)] == ["fees"]


def test_story_page_text_is_read(monkeypatch):
    from datetime import datetime, timezone
    from backend.finder.feeds import FeedItem, story_text, with_story
    page = (b"<html><head><script>var fees = '$1B in fees over the past 30 days';</script></head><body>"
            b"<nav><p>Menu link that is long enough to count as a paragraph here.</p></nav>"
            b"<p>Example Labs generated $40M in fees over the past 30 days, the team said on Monday.</p>"
            b"<p>Short.</p><footer><p>Copyright notice that is also quite long for a paragraph.</p></footer></body></html>")
    text = story_text(page)
    assert "$40M in fees" in text and "$1B" not in text and "Menu" not in text and "Copyright" not in text
    item = FeedItem(title="T", link="https://news.example/a", text="T. short", published=datetime.now(timezone.utc))
    assert "past 30 days" in with_story(item, lambda *a: page).text
    assert with_story(item, lambda *a: (_ for _ in ()).throw(KeyError("x"))) is item
    assert with_story(item, lambda *a: b"<p>tiny</p>") is item
