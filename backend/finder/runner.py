"""One full run of the automatic finder.

Reads feeds, picks out claims, measures them and sends each one to the site's
admin API. The site decides what goes public: only clear-cut results pass its
automatic checks, and the rest stay private. Results that say a figure is off
are read a second time on a later run before they can go public. The run
prints counts only, because job logs on a public repository can be read by
anyone and held verdicts must stay private.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..config import Settings, claim_feeds, holder_api_for, load_settings
from ..measure import tvl as tvl_reader
from ..autopublish import needs_second_reading
from ..measure.dispatch import NotMeasurable, Readers, measure
from ..measure.evm import MeasureError
from ..models import ClaimCreate
from ..net import FetchError, get_json
from concurrent.futures import ThreadPoolExecutor

from . import autolist, official, powers, supply
from .extract import extract
from .feeds import fetch_recent, with_story
from .pipeline import build
from .registry import Registry, load_token_lists, load_watchlist

ROOT = Path(__file__).resolve().parent.parent.parent


def env_list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [part.strip() for part in re.split(r"[\s,]+", raw) if part.strip().startswith("https://")]


class ApiError(Exception):
    pass


class AdminApi:
    """Talks to /api/admin with the admin token. Spaces calls to stay under the rate limit."""

    def __init__(self, base: str, token: str, pause: float = 2.2, opener: Callable | None = None):
        base = base.rstrip("/")
        if not (base.startswith("https://") or base.startswith(("http://127.0.0.1", "http://localhost"))):
            raise ApiError("CLD_API_URL must use https")
        if len(token) < 32:
            raise ApiError("ADMIN_TOKEN is missing or too short")
        self.base, self.token, self.pause = base, token, pause
        self.opener = opener or urllib.request.urlopen
        self._last = 0.0

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        wait = self.pause - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("User-Agent", "crypto-lie-detector-finder/1.0")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener(req, timeout=30) as resp:  # noqa: S310 (https checked above)
                status, raw = resp.status, resp.read(5_000_000)
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read(100_000)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ApiError("could not reach the site") from exc
        finally:
            self._last = time.monotonic()
        try:
            return status, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return status, None


@dataclass
class RunReport:
    feeds: int = 0
    feeds_failed: int = 0
    lists_failed: int = 0
    listed_projects: int = 0
    supply_checked: int = 0
    supply_gaps: int = 0
    supply_verified: int = 0
    watched: int = 0
    stories_read: int = 0
    official_sites: int = 0
    official_blogs: int = 0
    official_forums: int = 0
    official_posts: int = 0
    can_mint: int = 0
    one_wallet: int = 0

    def public_counts(self) -> dict[str, int]:
        """Numbers only, for the home page. Nothing that names a token or a held result."""
        return {
            "supply_compared": self.supply_checked, "supply_matched": self.supply_verified,
            "contracts_read": self.watched, "can_mint": self.can_mint, "one_wallet": self.one_wallet,
            "stories_read": self.items, "official_sites": self.official_sites,
            "official_posts": self.official_posts, "claims_spotted": self.candidates, "claims_saved": self.stored,
        }
    watch_failed: int = 0
    holders_read: int = 0
    holders_asked: int = 0
    holder_errors: Counter = field(default_factory=Counter)
    findings: list = field(default_factory=list)
    items: int = 0
    candidates: int = 0
    stored: int = 0
    already_known: int = 0
    published: int = 0
    auto_published: int = 0
    held: int = 0
    second_readings: int = 0
    confirmed: int = 0
    requests_open: int = 0
    skipped: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)
    drafts: list[dict[str, Any]] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [
            f"feeds read: {self.feeds - self.feeds_failed} of {self.feeds}",
            f"projects on the watchlist this run: {self.listed_projects}",
            f"supply figures compared with the token contract: {self.supply_checked}",
            f"supply gaps found: {self.supply_gaps}",
            f"tokens on the verified-supply board: {self.supply_verified}",
            f"tokens on the token watch: {self.watched}",
            f"full stories read: {self.stories_read}",
            f"official project sites found: {self.official_sites}",
            f"official blogs read: {self.official_blogs}",
            f"official forums read (staff posts only): {self.official_forums}",
            f"recent official posts: {self.official_posts}",
            f"token watch reads that failed: {self.watch_failed}",
            f"top 10 holder shares read on EVM chains: {self.holders_read} of {self.holders_asked}",
            *(f"top 10 holders not read ({why}): {n}" for why, n in sorted(self.holder_errors.items())),
            f"recent items: {self.items}",
            f"testable claims spotted: {self.candidates}",
            f"new claims saved: {self.stored}",
            f"published automatically: {self.auto_published}",
            f"kept private (not clear-cut, or waiting for a second reading): {self.held}",
            f"already known: {self.already_known}",
            f"second readings taken: {self.second_readings}",
            f"published after a matching second reading: {self.confirmed}",
            f"published after the reply window: {self.published}",
            f"correction requests waiting for you: {self.requests_open}",
        ]
        if self.lists_failed:
            out.append(f"token lists that failed to load: {self.lists_failed}")
        for reason, n in sorted(self.skipped.items()):
            out.append(f"skipped ({reason}): {n}")
        out += [f"problem: {e}" for e in self.errors]
        return out


def run(
    settings: Settings | None = None,
    api: AdminApi | None = None,
    readers: Readers | None = None,
    feeds: list[str] | None = None,
    token_lists: list[str] | None = None,
    watchlist_path: Path | None = None,
    top_coin_urls: list[str] | None = None,
    platforms_url: str | None = None,
    supply_url: str | None = None,
    max_age_days: int | None = None,
    max_claims: int | None = None,
    now: datetime | None = None,
) -> RunReport:
    settings = settings or load_settings()
    readers = readers or Readers()
    now = now or datetime.now(timezone.utc)
    today: date = now.date()
    feeds = claim_feeds(env_list("CLAIM_FEEDS")) if feeds is None else feeds
    token_lists = env_list("TOKEN_LIST_URLS") if token_lists is None else token_lists
    watchlist_path = watchlist_path or Path(os.environ.get("WATCHLIST_PATH", "") or ROOT / "data" / "watchlist.json")
    max_age_days = max_age_days or int(os.environ.get("CLAIM_MAX_AGE_DAYS", "3") or 3)
    max_claims = max_claims or int(os.environ.get("CLAIM_MAX_PER_RUN", "20") or 20)
    report = RunReport(feeds=len(feeds))

    known: set[str] = set()
    queue: list[dict[str, Any]] = []
    if api is not None:
        status, _ = api.call("POST", "/api/admin/schema", {})
        if status != 200:
            report.errors.append(f"database update step answered {status}")
            return report
        status, body = api.call("GET", "/api/admin/claims")
        if status != 200 or not isinstance(body, dict):
            report.errors.append(f"reading the queue answered {status}")
            return report
        queue = [c for c in body.get("items", []) if isinstance(c, dict)]
        known = {c.get("slug") for c in queue}

    top_coin_urls = env_list("TOP_COINS_URLS") if top_coin_urls is None else top_coin_urls
    if platforms_url is None:
        platforms_url = next(iter(env_list("COIN_PLATFORMS_URL")), None)
    top_size = int(os.environ.get("AUTO_WATCHLIST_SIZE", "250") or 250)
    supply_size = int(os.environ.get("SUPPLY_TOP_SIZE", "2000") or 2000)
    pages = supply.expand_pages(top_coin_urls, max(top_size, supply_size))
    top_rows, platforms, auto_failed = autolist.fetch_lists(
        pages, platforms_url, readers.http, pause=float(os.environ.get("LIST_PAUSE_SECONDS", "8") or 0),
    )
    auto_projects = (
        autolist.build_projects(autolist.parse_top(top_rows), platforms, top_size) if platforms is not None else []
    )
    listed, extra = autolist.merge(load_watchlist(watchlist_path), auto_projects)
    registry = Registry(watchlist=listed)
    registry.tokens, report.lists_failed = load_token_lists(token_lists, readers.http)
    registry.tokens = extra + registry.tokens
    report.lists_failed += auto_failed
    report.listed_projects = len(listed)
    if settings.tvl_api_url():
        try:
            registry.tvl_protocols = tvl_reader.list_protocols(settings.tvl_api_url(), getter=readers.http)
        except MeasureError:
            report.errors.append("TVL protocol list failed to load")

    if supply_url is None:
        supply_url = next(iter(env_list("SUPPLY_CHECK_URL")), None)
    second_rows: Any = None
    if supply_url and top_rows:
        try:
            second_rows = get_json(supply_url, 60.0, 40_000_000, readers.http)
        except FetchError:
            report.lists_failed += 1
        if second_rows is not None:
            registry.circulating = supply.circulating_index(top_rows, second_rows, top_coin_urls, supply_url)

    items, report.feeds_failed = fetch_recent(feeds, max_age_days, now, readers.http)
    official_count = int(os.environ.get("OFFICIAL_SOURCE_COINS", "60") or 0)
    if official_count > 0 and (top_rows or registry.tvl_protocols):
        listed_sites = official.official_sites(
            autolist.parse_top(top_rows), pages, official_count, readers.http,
            pause=float(os.environ.get("OFFICIAL_PAUSE_SECONDS", "2.5") or 0),
            budget_seconds=float(os.environ.get("OFFICIAL_LOOKUP_SECONDS", "180") or 0))
        sites = official.merge_sites(listed_sites, official.sites_from_protocols(registry.tvl_protocols, official_count))
        found, orep = official.official_items(sites, max_age_days, now, readers.http)
        have = {i.link for i in items}
        items += [i for i in found if i.link not in have]
        report.official_sites, report.official_blogs = orep.sites, orep.blogs
        report.official_forums, report.official_posts = orep.forums, orep.posts
    report.items = len(items)
    if os.environ.get("READ_FULL_STORIES", "1").strip() != "0" and items:
        with ThreadPoolExecutor(max_workers=4) as pool:
            items = list(pool.map(lambda it: with_story(it, readers.http), items))
        report.stories_read = sum(1 for it in items if len(it.text) > 1500)

    for item in items:
        for cand in extract(item.text):
            report.candidates += 1
            if report.stored >= max_claims:
                report.skipped["run limit reached"] += 1
                continue
            outcome = build(cand, item, registry, settings, readers, today)
            if outcome.payload is None:
                report.skipped[outcome.reason] += 1
                continue
            store(outcome.payload, api, known, report)

    if supply_url and top_rows:
        if second_rows is not None:
            supply_projects = autolist.build_projects(autolist.parse_top(top_rows), platforms or [], supply_size)
            multi = autolist.multi_chain(autolist.parse_top(top_rows), platforms or [], supply_size)
            payloads, findings, skipped = supply.check(
                top_rows[:supply_size], second_rows, supply_projects, settings, readers, today, top_coin_urls,
                supply_url, registry.verified, multi=multi,
                workers=int(os.environ.get("SUPPLY_WORKERS", "8") or 1),
            )
            report.supply_checked = len(findings)
            rows = supply.board_rows(findings, today)
            report.supply_verified = len(rows)
            watch = watch_rows(findings, settings, readers, today, report,
                               workers=int(os.environ.get("SUPPLY_WORKERS", "8") or 1))
            report.watched = len(watch)
            markets = supply.market_index(top_rows)
            supply.with_market(rows, markets)
            supply.with_market(watch, markets)
            report.can_mint = sum(1 for w in watch if w.get("can_mint"))
            report.one_wallet = sum(1 for w in watch if w.get("controller") == "wallet" and w.get("chain") != "solana")
            if api is not None:
                upload_board(api, rows, report)
                upload_board(api, watch, report, path="/api/admin/watch")
            report.supply_gaps = len(payloads)
            report.findings = findings
            for reason, n in skipped.items():
                report.skipped[f"supply: {reason}"] += n
            for payload in payloads:
                if report.stored >= max_claims:
                    report.skipped["run limit reached"] += 1
                    continue
                store(payload, api, known, report)

    if api is not None:
        second_readings(queue, api, settings, readers, today, report)
        status, body = api.call("POST", "/api/admin/publish-due", {})
        if status == 200 and isinstance(body, dict):
            report.published = len(body.get("published", []))
        else:
            report.errors.append(f"publish step answered {status}")
        status, _ = api.call("POST", "/api/admin/summary", {"day": today.isoformat(), "counts": report.public_counts()})
        if status != 200:
            report.errors.append(f"saving the run summary answered {status}")
    return report


def second_readings(
    queue: list[dict[str, Any]], api: AdminApi, settings: Settings, readers: Readers, today: date, report: RunReport
) -> None:
    """Read again every held result that says a figure is off, if the first reading was on an earlier day."""
    for claim in queue:
        if not needs_second_reading(claim, settings):
            continue
        first = str(claim.get("measured_at") or "")[:10]
        if not first or first >= today.isoformat():
            continue
        try:
            value = measure(claim, settings, readers)
        except (NotMeasurable, MeasureError):
            report.skipped["second reading failed"] += 1
            continue
        status, body = api.call("POST", f"/api/admin/claims/{int(claim['id'])}/second-reading", {"measured_value": value})
        if status != 200:
            report.errors.append(f"saving a second reading answered {status}")
            continue
        report.second_readings += 1
        if isinstance(body, dict) and body.get("approved"):
            report.confirmed += 1
    status, body = api.call("GET", "/api/admin/corrections")
    if status == 200 and isinstance(body, dict):
        report.requests_open = len(body.get("items", []))


def store(payload: dict[str, Any], api: AdminApi | None, known: set[str], report: RunReport) -> None:
    """Send one claim to the site, which publishes it only if it passes every automatic check."""
    if payload["slug"] in known:
        report.already_known += 1
        return
    try:
        ClaimCreate.model_validate(payload)  # same checks the server runs, including wording
    except ValueError:
        report.skipped["failed checks"] += 1
        return
    known.add(payload["slug"])
    if api is None:
        report.drafts.append(payload)
        report.stored += 1
        return
    status, saved = api.call("POST", "/api/admin/claims", payload)
    if status == 201:
        report.stored += 1
        if isinstance(saved, dict) and saved.get("approved"):
            report.auto_published += 1
        else:
            report.held += 1
    elif status == 409:
        report.already_known += 1
    else:
        report.errors.append(f"saving a claim answered {status}")


def upload_board(api: AdminApi, rows: list[dict[str, Any]], report: RunReport, chunk: int = 40,
                 path: str = "/api/admin/supply", max_bytes: int = 24_000) -> None:
    """Replace a board with today's rows, in small pieces to stay under the size limit."""
    if not rows:
        return
    pieces: list[list[dict[str, Any]]] = [[]]
    size = 0
    for r in rows:
        n = len(json.dumps(r)) + 2
        if pieces[-1] and (len(pieces[-1]) >= chunk or size + n > max_bytes):
            pieces.append([])
            size = 0
        pieces[-1].append(r)
        size += n
    for i, piece in enumerate(pieces):
        status, _ = api.call("POST", path, {"replace": i == 0, "rows": piece})
        if status != 200:
            report.errors.append(f"saving {path.rsplit('/', 1)[-1]} answered {status}")
            return


def watch_rows(findings: list, settings: Settings, readers: Readers, today: date, report: RunReport,
               workers: int = 1) -> list[dict[str, Any]]:
    """Token watch rows for every single-chain token the supply check confirmed on-chain today."""
    tokens: dict[tuple[str, str], Any] = {}
    for f in findings:
        if f.chain != "multi-chain" and f.token and (f.chain, f.token) not in tokens:
            tokens[(f.chain, f.token)] = f

    def one(item):
        (chain, token), f = item
        try:
            p = powers.read_powers(settings, readers, chain, token)
        except Exception:
            return None
        link = next((c.get("link") for c in f.contracts if c.get("link")), "") or ""
        if p.holder_error:
            report.holder_errors[p.holder_error] += 1
        return {"symbol": f.symbol[:20], "name": f.name[:120], "chain": chain, "token_address": token,
                **p.as_dict(), "link": link, "checked_on": today.isoformat()}

    items = sorted(tokens.items())
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, items))
    else:
        results = [one(i) for i in items]
    report.watch_failed = sum(1 for r in results if r is None)
    evm = [r for r in results if r is not None and holder_api_for(r["chain"])]
    report.holders_asked = len(evm)
    report.holders_read = sum(1 for r in evm if r.get("top10_pct") is not None)
    return [r for r in results if r is not None]
