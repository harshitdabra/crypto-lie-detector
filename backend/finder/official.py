"""Claims from each project's own pages: its blog and its governance forum.

Only trusted, official sources are read. The project's site is the homepage its
market listing gives. A blog or forum is used only when it sits on that same
domain (or one of its subdomains), so reposts, mirrors on shared blogging hosts,
social posts and aggregators are never read. Forum posts count only when the
forum marks the writer as staff, a moderator or an admin. Every claim keeps the
link to the exact post it came from.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from ..config import SHARED_HOSTS
from ..models import validate_https_url
from ..net import FetchError, GetBytes, get_bytes, get_json
from .autolist import _get_with_retry
from .feeds import MAX_FEED_BYTES, FeedItem, clean_text, parse_feed
from .supply import coin_link

DETAIL_QUERY = ("?localization=false&tickers=false&market_data=false&community_data=false"
                "&developer_data=false&sparkline=false")
FEED_PATHS = ("/feed", "/rss.xml", "/blog/rss.xml", "/blog/feed", "/feed.xml", "/news/rss.xml")
TWO_PART_SUFFIXES = {"co", "com", "org", "net", "gov", "ac", "edu"}
MAX_PROBES = 6
MAX_FORUM_BYTES = 5_000_000


def site_root(url: str) -> str | None:
    """The registrable domain of a link ("blog.example.com" gives "example.com")."""
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    labels = [p for p in host.split(".") if p]
    if len(labels) < 2 or not all(p.replace("-", "").isalnum() for p in labels):
        return None
    if len(labels) >= 3 and labels[-2] in TWO_PART_SUFFIXES and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def on_domain(url: str, domain: str) -> bool:
    """True when the link is https and on the project's own domain or a subdomain of it."""
    try:
        validate_https_url(url)
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host == domain or host.endswith("." + domain)


@dataclass(frozen=True)
class OfficialSite:
    coin_id: str
    domain: str
    homepage: str
    forum: str | None
    announce: tuple[str, ...]


def _links(data: Any, key: str) -> list[str]:
    links = data.get("links") if isinstance(data, dict) else None
    value = links.get(key) if isinstance(links, dict) else None
    if isinstance(value, str):
        value = [value]
    return [v.strip() for v in value or [] if isinstance(v, str) and v.strip().startswith("https://")]


def site_from_detail(coin_id: str, data: Any) -> OfficialSite | None:
    homepage = next(iter(_links(data, "homepage")), None)
    domain = site_root(homepage) if homepage else None
    if not domain or domain in SHARED_HOSTS:
        return None
    forum = next((u for u in _links(data, "official_forum_url") if on_domain(u, domain)), None)
    announce = tuple(u for u in _links(data, "announcement_url") if on_domain(u, domain))[:3]
    return OfficialSite(coin_id, domain, homepage, forum, announce)


def official_sites(top_ids: list[str], top_urls: list[str], count: int, getter: GetBytes = get_bytes,
                   pause: float = 0.0, budget_seconds: float = 300.0) -> list[OfficialSite]:
    """The official site of each of the top coins, from its listing record.

    The free listing refuses for a while when it is busy, so the lookups stop after three refusals in a
    row or once the time budget is spent, and the run goes on with the sites found so far.
    """
    out = []
    misses = 0
    deadline = time.monotonic() + budget_seconds
    for coin_id in top_ids[:count]:
        base = coin_link(top_urls, coin_id)
        if not base or time.monotonic() > deadline:
            break
        data = _get_with_retry(base + DETAIL_QUERY, 15.0, 2_000_000, getter, pause, tries=2)
        misses = misses + 1 if data is None else 0
        if misses >= 3:
            break
        site = site_from_detail(coin_id, data)
        if site:
            out.append(site)
        if pause:
            time.sleep(pause)
    return out


def sites_from_protocols(protocols: list[dict], count: int) -> list[OfficialSite]:
    """Official sites of the largest DeFi protocols, from the website each one lists with the DeFi data service."""
    ranked = sorted((p for p in protocols if p.get("url") and p.get("category") != "CEX"),
                    key=lambda p: -float(p.get("tvl") or 0))
    out: list[OfficialSite] = []
    domains: set[str] = set()
    for p in ranked:
        domain = site_root(p["url"])
        if not domain or domain in SHARED_HOSTS or domain in domains:
            continue
        domains.add(domain)
        out.append(OfficialSite(p.get("slug", ""), domain, p["url"], None, ()))
        if len(out) >= count:
            break
    return out


def merge_sites(*groups: list[OfficialSite]) -> list[OfficialSite]:
    """One entry per domain; the first group wins, since its record can name a forum."""
    seen: dict[str, OfficialSite] = {}
    for group in groups:
        for s in group:
            seen.setdefault(s.domain, s)
    return list(seen.values())


FORUM_HOSTS = ("gov", "forum", "governance", "research")


def _probe_urls(site: OfficialSite) -> list[str]:
    hosts = []
    for url in (site.homepage, *site.announce, f"https://blog.{site.domain}"):
        parts = urlsplit(url)
        root = f"https://{parts.hostname}"
        if root not in hosts:
            hosts.append(root)
    urls = [u.rstrip("/") + p for u in site.announce for p in ("/rss.xml", "/feed")]
    urls += [h + p for h in hosts for p in FEED_PATHS]
    return list(dict.fromkeys(urls))[:MAX_PROBES]


def blog_items(site: OfficialSite, getter: GetBytes, timeout: float = 6.0) -> list[FeedItem]:
    """Posts from the first feed found on the project's own domain. Items linking elsewhere are dropped."""
    for url in _probe_urls(site):
        try:
            items = parse_feed(getter(url, timeout, MAX_FEED_BYTES))
        except Exception:  # not a feed here; try the next address
            continue
        mine = [i for i in items if on_domain(i.link, site.domain)]
        if mine:
            return mine
    return []


def forum_items(site: OfficialSite, getter: GetBytes, timeout: float = 10.0) -> list[FeedItem]:
    """New topics opened by the forum's own staff, moderators or admins."""
    bases = [f"https://{urlsplit(site.forum).hostname}"] if site.forum else [
        f"https://{h}.{site.domain}" for h in FORUM_HOSTS]
    data, base = None, ""
    for base in bases:  # the forum its listing names, or the usual forum addresses on its own domain
        try:
            data = get_json(f"{base}/posts.json", timeout, MAX_FORUM_BYTES, getter)
        except Exception:  # no forum here; try the next address
            continue
        if isinstance(data, dict) and isinstance(data.get("latest_posts"), list):
            break
        data = None
    if data is None:
        return []
    posts = data.get("latest_posts") if isinstance(data, dict) else None
    out = []
    for p in posts if isinstance(posts, list) else []:
        if not isinstance(p, dict) or p.get("post_number") != 1:
            continue
        if not (p.get("staff") is True or p.get("moderator") is True or p.get("admin") is True):
            continue
        try:
            topic_id = int(p.get("topic_id"))
        except (TypeError, ValueError):
            continue
        slug = str(p.get("topic_slug") or "topic")
        if not slug.replace("-", "").isalnum():
            slug = "topic"
        title = clean_text(str(p.get("topic_title") or ""))[:300]
        body = clean_text(str(p.get("cooked") or ""))
        try:
            published = datetime.fromisoformat(str(p.get("created_at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        link = f"{base}/t/{slug}/{topic_id}"
        if title and on_domain(link, site.domain):
            out.append(FeedItem(title=title, link=link, text=f"{title}. {body}"[:20_000], published=published))
    return out


@dataclass
class OfficialReport:
    sites: int = 0
    blogs: int = 0
    forums: int = 0
    posts: int = 0


def official_items(sites: list[OfficialSite], max_age_days: int, now: datetime | None = None,
                   getter: GetBytes = get_bytes, workers: int = 10) -> tuple[list[FeedItem], OfficialReport]:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max_age_days)
    report = OfficialReport(sites=len(sites))

    def one(site: OfficialSite) -> tuple[list[FeedItem], list[FeedItem]]:
        return blog_items(site, getter), forum_items(site, getter)

    if workers > 1 and len(sites) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, sites))
    else:
        results = [one(s) for s in sites]
    seen: set[str] = set()
    out: list[FeedItem] = []
    for blog, forum in results:
        report.blogs += bool(blog)
        report.forums += bool(forum)
        for item in blog + forum:
            if item.link in seen or not (cutoff <= item.published <= now + timedelta(hours=1)):
                continue
            seen.add(item.link)
            out.append(item)
    report.posts = len(out)
    return out, report
