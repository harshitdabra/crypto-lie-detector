"""Official project sources: own-domain blogs and staff forum posts only. All network calls are faked."""

import json
from datetime import datetime, timezone

import pytest

from backend.finder import official
from backend.finder.official import OfficialSite, on_domain, site_from_detail, site_root

NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
TOP = ["https://list.example/api/v3/coins/markets?vs_currency=usd&per_page=250&page=1"]


@pytest.mark.parametrize("url, root", [
    ("https://blog.example.com/post", "example.com"),
    ("https://www.example.co.uk/", "example.co.uk"),
    ("https://example.org", "example.org"),
    ("https://localhost/", None),
    ("not a url", None),
])
def test_site_root(url, root):
    assert site_root(url) == root


def test_on_domain_is_strict():
    assert on_domain("https://gov.example.com/t/x/1", "example.com")
    assert on_domain("https://example.com/blog", "example.com")
    assert not on_domain("https://notexample.com/blog", "example.com")
    assert not on_domain("https://example.com.evil.net/blog", "example.com")
    assert not on_domain("http://example.com/blog", "example.com")


def detail(homepage, forum=None, announce=None):
    return {"links": {"homepage": [homepage, ""], "official_forum_url": [forum or ""],
                      "announcement_url": announce or []}}


def test_site_from_detail_keeps_only_own_domain():
    s = site_from_detail("ex", detail("https://example.com", "https://gov.example.com",
                                      ["https://example.com/blog", "https://medium.com/@example"]))
    assert s.domain == "example.com" and s.forum == "https://gov.example.com"
    assert s.announce == ("https://example.com/blog",)
    s = site_from_detail("ex", detail("https://example.com", "https://forum.other.org"))
    assert s.forum is None  # a forum on another domain is not trusted
    assert site_from_detail("ex", detail("https://medium.com/@example")) is None  # shared host
    assert site_from_detail("ex", {"links": {}}) is None
    assert site_from_detail("ex", None) is None


def test_official_sites_reads_each_listing_record():
    seen = []

    def getter(url, timeout, max_bytes):
        seen.append(url)
        if "/coins/alpha?" in url:
            return json.dumps(detail("https://alpha.example")).encode()
        return json.dumps(detail("https://github.com/beta")).encode()

    sites = official.official_sites(["alpha", "beta", "gamma"], TOP, 2, getter)
    assert [s.coin_id for s in sites] == ["alpha"] and len(seen) == 2
    assert seen[0].startswith("https://list.example/api/v3/coins/alpha?localization=false")


def test_official_sites_stops_when_refused():
    calls = []

    def refusing(url, timeout, max_bytes):
        calls.append(url)
        raise official.FetchError("busy")

    assert official.official_sites([f"c{i}" for i in range(10)], TOP, 10, refusing) == []
    assert len(calls) == 6  # three coins, two tries each, then it stops
    assert official.official_sites(["a"], TOP, 1, refusing, budget_seconds=-1) == []


def rss(*items):
    body = "".join(
        f"<item><title>{t}</title><link>{link}</link><pubDate>{d}</pubDate><description>{text}</description></item>"
        for t, link, d, text in items)
    return f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'.encode()


SITE = OfficialSite("ex", "example.com", "https://example.com", "https://gov.example.com",
                    ("https://example.com/blog",))


def test_blog_items_from_own_domain_only():
    feed = rss(
        ("Fees update", "https://example.com/blog/fees", "Mon, 28 Dec 2026 10:00:00 GMT",
         "Example generated $40M in fees over the past 30 days."),
        ("Elsewhere", "https://medium.com/@x/post", "Mon, 28 Dec 2026 10:00:00 GMT", "Repost."),
    )
    tried = []

    def getter(url, timeout, max_bytes):
        tried.append(url)
        if url == "https://example.com/blog/feed":
            return feed
        raise official.FetchError("404")

    items = official.blog_items(SITE, getter)
    assert [i.link for i in items] == ["https://example.com/blog/fees"]
    assert tried[0] == "https://example.com/blog/rss.xml" and len(tried) <= official.MAX_PROBES


def posts(*rows):
    return json.dumps({"latest_posts": [dict(r) for r in rows]}).encode()


def post(**kw):
    p = {"post_number": 1, "topic_id": 42, "topic_slug": "q4-report", "topic_title": "Q4 report",
         "cooked": "<p>Monthly revenue of $2M.</p>", "created_at": "2026-12-28T09:00:00.000Z", "staff": True}
    p.update(kw)
    return p


def test_forum_items_staff_topics_only():
    data = posts(post(), post(topic_id=43, staff=False), post(topic_id=44, post_number=2),
                 post(topic_id=45, staff=False, admin=True), post(topic_id="x"), post(topic_id=46, topic_slug="../x"))
    seen = []

    def getter(url, timeout, max_bytes):
        seen.append(url)
        return data

    items = official.forum_items(SITE, getter)
    assert seen == ["https://gov.example.com/posts.json"]
    assert [i.link for i in items] == ["https://gov.example.com/t/q4-report/42", "https://gov.example.com/t/q4-report/45",
                                       "https://gov.example.com/t/topic/46"]
    assert "Monthly revenue of $2M" in items[0].text


def test_forum_failure_and_no_forum():
    def failing(*a):
        raise official.FetchError("down")
    assert official.forum_items(SITE, failing) == []
    assert official.forum_items(OfficialSite("ex", "example.com", "https://example.com", None, ()), failing) == []


def test_official_items_filters_by_age_and_dedupes():
    feed = rss(("New", "https://example.com/blog/new", "Mon, 28 Dec 2026 10:00:00 GMT", "x"),
               ("Old", "https://example.com/blog/old", "Mon, 01 Dec 2026 10:00:00 GMT", "x"))

    def getter(url, timeout, max_bytes):
        if url.endswith("posts.json"):
            return posts(post())
        if url == "https://example.com/blog/rss.xml":
            return feed
        raise official.FetchError("404")

    items, rep = official.official_items([SITE, SITE], 3, NOW, getter, workers=2)
    assert sorted(i.link for i in items) == ["https://example.com/blog/new", "https://gov.example.com/t/q4-report/42"]
    assert (rep.sites, rep.blogs, rep.forums, rep.posts) == (2, 2, 2, 2)


def test_sites_from_protocols_ranked_and_deduped():
    protocols = [
        {"slug": "small", "url": "https://small.example", "tvl": 5, "category": "Dexs"},
        {"slug": "big-v3", "url": "https://app.big.example", "tvl": 900, "category": "Dexs"},
        {"slug": "big-v2", "url": "https://big.example", "tvl": 800, "category": "Dexs"},
        {"slug": "exchange", "url": "https://exchange.example", "tvl": 9999, "category": "CEX"},
        {"slug": "hosted", "url": "https://x.medium.com", "tvl": 700, "category": "Yield"},
        {"slug": "nourl", "url": "", "tvl": 600},
    ]
    sites = official.sites_from_protocols(protocols, 5)
    assert [s.domain for s in sites] == ["big.example", "small.example"]
    merged = official.merge_sites([OfficialSite("x", "big.example", "https://big.example", "https://gov.big.example", ())], sites)
    assert [s.forum for s in merged] == ["https://gov.big.example", None]


def test_forum_found_at_usual_address_on_own_domain():
    site = OfficialSite("ex", "example.com", "https://example.com", None, ())
    tried = []

    def getter(url, timeout, max_bytes):
        tried.append(url)
        if url == "https://forum.example.com/posts.json":
            return posts(post())
        if url == "https://gov.example.com/posts.json":
            return b"<html>not a forum</html>"
        raise official.FetchError("none")

    items = official.forum_items(site, getter)
    assert tried[:2] == ["https://gov.example.com/posts.json", "https://forum.example.com/posts.json"]
    assert [i.link for i in items] == ["https://forum.example.com/t/q4-report/42"]


def test_protocol_list_keeps_site_and_size():
    from backend.measure import tvl
    data = [{"name": "Big", "slug": "big", "symbol": "BIG", "url": "https://big.example", "tvl": 12.5, "category": "Dexs"},
            {"name": "Odd", "slug": "odd", "url": "http://odd.example", "tvl": "x"}]
    out = tvl.list_protocols("https://d.example", getter=lambda *a: json.dumps(data).encode())
    assert out[0]["url"] == "https://big.example" and out[0]["tvl"] == 12.5 and out[0]["category"] == "Dexs"
    assert out[1]["url"] == "" and out[1]["tvl"] == 0.0
