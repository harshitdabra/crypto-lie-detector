"""One full run of the automatic finder.

Reads feeds, picks out claims, measures them and sends each one to the site's
admin API as a pending claim. Nothing is published here: every claim waits for
review. The run prints counts only, because job logs on a public repository
can be read by anyone and pending verdicts must stay private until approved.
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

from ..config import Settings, load_settings
from ..measure import tvl as tvl_reader
from ..measure.dispatch import Readers
from ..measure.evm import MeasureError
from ..models import ClaimCreate
from .extract import extract
from .feeds import fetch_recent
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
    items: int = 0
    candidates: int = 0
    stored: int = 0
    already_known: int = 0
    published: int = 0
    skipped: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)
    drafts: list[dict[str, Any]] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [
            f"feeds read: {self.feeds - self.feeds_failed} of {self.feeds}",
            f"recent items: {self.items}",
            f"testable claims spotted: {self.candidates}",
            f"new claims waiting for review: {self.stored}",
            f"already in the queue: {self.already_known}",
            f"published after the reply window: {self.published}",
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
    max_age_days: int | None = None,
    max_claims: int | None = None,
    now: datetime | None = None,
) -> RunReport:
    settings = settings or load_settings()
    readers = readers or Readers()
    now = now or datetime.now(timezone.utc)
    today: date = now.date()
    feeds = env_list("CLAIM_FEEDS") if feeds is None else feeds
    token_lists = env_list("TOKEN_LIST_URLS") if token_lists is None else token_lists
    watchlist_path = watchlist_path or Path(os.environ.get("WATCHLIST_PATH", "") or ROOT / "data" / "watchlist.json")
    max_age_days = max_age_days or int(os.environ.get("CLAIM_MAX_AGE_DAYS", "3") or 3)
    max_claims = max_claims or int(os.environ.get("CLAIM_MAX_PER_RUN", "20") or 20)
    report = RunReport(feeds=len(feeds))

    known: set[str] = set()
    if api is not None:
        status, _ = api.call("POST", "/api/admin/schema", {})
        if status != 200:
            report.errors.append(f"database update step answered {status}")
            return report
        status, body = api.call("GET", "/api/admin/claims")
        if status != 200 or not isinstance(body, dict):
            report.errors.append(f"reading the queue answered {status}")
            return report
        known = {c.get("slug") for c in body.get("items", []) if isinstance(c, dict)}

    registry = Registry(watchlist=load_watchlist(watchlist_path))
    registry.tokens, report.lists_failed = load_token_lists(token_lists, readers.http)
    if settings.tvl_api_url():
        try:
            registry.tvl_protocols = tvl_reader.list_protocols(settings.tvl_api_url(), getter=readers.http)
        except MeasureError:
            report.errors.append("TVL protocol list failed to load")

    items, report.feeds_failed = fetch_recent(feeds, max_age_days, now, readers.http)
    report.items = len(items)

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
            payload = outcome.payload
            if payload["slug"] in known:
                report.already_known += 1
                continue
            try:
                ClaimCreate.model_validate(payload)  # same checks the server runs, including wording
            except ValueError:
                report.skipped["failed checks"] += 1
                continue
            known.add(payload["slug"])
            if api is None:
                report.drafts.append(payload)
                report.stored += 1
                continue
            status, _ = api.call("POST", "/api/admin/claims", payload)
            if status == 201:
                report.stored += 1
            elif status == 409:
                report.already_known += 1
            else:
                report.errors.append(f"saving a claim answered {status}")

    if api is not None:
        status, body = api.call("POST", "/api/admin/publish-due", {})
        if status == 200 and isinstance(body, dict):
            report.published = len(body.get("published", []))
        else:
            report.errors.append(f"publish step answered {status}")
    return report
