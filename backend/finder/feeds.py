"""Read RSS and Atom feeds safely and return recent items as plain text."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from ..models import validate_https_url
from ..net import FetchError, GetBytes, get_bytes

MAX_FEED_BYTES = 3_000_000
MAX_ITEMS_PER_FEED = 60
MAX_TEXT = 20_000  # full story text when the feed carries it
_TAG_RE = re.compile(r"<[^>]{0,2000}>")
_SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class FeedItem:
    title: str
    link: str
    text: str           # title and the longest body the feed gives (full story or summary), as plain text
    published: datetime


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(_TAG_RE.sub(" ", raw))
    return _SPACE_RE.sub(" ", text).strip()[:MAX_TEXT]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(node: ET.Element, *names: str) -> str:
    for child in node:
        if _local(child.tag) in names:
            if child.text and child.text.strip():
                return child.text
            inner = "".join(child.itertext())
            if inner.strip():
                return inner
    return ""


def _longest_text(node: ET.Element, *names: str) -> str:
    """The longest of the named children, so a full story wins over a one-line summary."""
    best = ""
    for child in node:
        if _local(child.tag) in names:
            text = child.text if child.text and child.text.strip() else "".join(child.itertext())
            if len(text) > len(best):
                best = text
    return best


def _atom_link(node: ET.Element) -> str:
    fallback = ""
    for child in node:
        if _local(child.tag) == "link":
            href = child.attrib.get("href", "")
            if child.attrib.get("rel", "alternate") == "alternate":
                return href
            fallback = fallback or href
    return fallback


def _parse_date(raw: str) -> datetime | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_feed(raw: bytes) -> list[FeedItem]:
    """RSS 2.0 or Atom. Documents that declare a DOCTYPE or entities are refused."""
    head = raw[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in raw.lower():
        raise FetchError("feed declares a DOCTYPE or entities")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise FetchError("feed is not valid XML") from exc
    items: list[FeedItem] = []
    for node in root.iter():
        kind = _local(node.tag)
        if kind not in ("item", "entry"):
            continue
        title = clean_text(_child_text(node, "title"))
        summary = clean_text(_longest_text(node, "description", "summary", "content", "encoded"))
        link = (_child_text(node, "link") if kind == "item" else _atom_link(node)).strip()
        if kind == "item" and not link:
            link = _atom_link(node).strip()
        published = _parse_date(_child_text(node, "pubdate", "published", "updated", "date"))
        try:
            link = validate_https_url(link)
        except ValueError:
            continue
        if not title or published is None:
            continue
        items.append(FeedItem(title=title[:300], link=link, text=f"{title}. {summary}"[:MAX_TEXT], published=published))
        if len(items) >= MAX_ITEMS_PER_FEED:
            break
    return items


def fetch_recent(
    urls: list[str],
    max_age_days: int,
    now: datetime | None = None,
    getter: GetBytes = get_bytes,
    timeout: float = 15.0,
) -> tuple[list[FeedItem], int]:
    """Items from every feed newer than max_age_days. Returns (items, feeds that failed)."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max_age_days)
    seen: set[str] = set()
    out: list[FeedItem] = []
    failed = 0
    for url in urls:
        try:
            items = parse_feed(getter(url, timeout, MAX_FEED_BYTES))
        except FetchError:
            failed += 1
            continue
        for item in items:
            if item.link in seen or not (cutoff <= item.published <= now + timedelta(hours=1)):
                continue
            seen.add(item.link)
            out.append(item)
    return out, failed


_DROP_RE = re.compile(r"<(script|style|noscript|svg|nav|footer|header|aside|form)\b.*?</\1\s*>", re.I | re.S)
_PARA_RE = re.compile(r"<p\b[^>]{0,500}>(.*?)</p\s*>", re.I | re.S)
MAX_PAGE_BYTES = 3_000_000


def story_text(raw: bytes) -> str:
    """The paragraph text of a news story page, as plain text. Menus, scripts and forms are dropped."""
    page = raw.decode("utf-8", "replace")
    page = _DROP_RE.sub(" ", page)
    paras = [clean_text(p) for p in _PARA_RE.findall(page)]
    return clean_text(" ".join(p for p in paras if len(p) >= 40))


def with_story(item: FeedItem, getter: GetBytes = get_bytes, timeout: float = 10.0) -> FeedItem:
    """The item with its full story text read from its own page, or the item unchanged if that fails."""
    try:
        body = story_text(getter(item.link, timeout, MAX_PAGE_BYTES))
    except Exception:  # a page that can't be read keeps the feed's own summary
        return item
    if len(body) <= len(item.text):
        return item
    return FeedItem(title=item.title, link=item.link, text=f"{item.title}. {body}"[:MAX_TEXT], published=item.published)
