"""Claim storage and the rules around approval.

All SQL here uses :name placeholders. Column names are only ever taken from
the fixed EDITABLE_COLUMNS list below, never from user input.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from .autopublish import hold_reasons
from .config import Settings, public_page
from .db import Database
from .models import check_metric_targets
from .verdict import CANNOT_VERIFY, VERDICT_LABELS, compute_verdict
from .wording import find_blocked_words
from .workdays import add_working_days, reply_window_open

EDITABLE_COLUMNS = (
    "slug", "project_name", "claim_quote", "source_url", "claim_date", "metric",
    "metric_label", "metric_unit", "claimed_value", "chain", "token_address",
    "holder_address", "method", "measured_value", "force_cannot_verify",
    "confidence", "verdict_summary", "evidence_links", "reply_status",
    "project_reply", "claim_bound", "metric_ref",
)

PUBLIC_COLUMNS = (
    "slug", "project_name", "claim_quote", "source_url", "claim_date",
    "metric_label", "metric_unit", "claimed_value", "claim_bound", "chain", "token_address",
    "holder_address", "method", "measured_value", "measured_at", "verdict",
    "deviation_pct", "confidence", "verdict_summary", "evidence_links",
    "reply_status", "contacted_on", "reply_deadline", "project_reply",
    "approved_at", "is_demo", "auto_published", "confirm_value", "confirm_at",
)

BOOL_COLUMNS = ("approved", "is_demo", "force_cannot_verify", "preapproved", "rejected", "hidden", "auto_published")
CORRECTION_HIDES = ("correction", "takedown")  # these take the page off the site until you look at it



def _market_json(market: Any) -> str:
    return json.dumps({k: v for k, v in market.items() if v is not None} if isinstance(market, dict) else {})


def _market_load(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw) if raw else {}
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}

class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class RuleError(Exception):
    """A request that is valid input but breaks a review rule."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for col in BOOL_COLUMNS:
        if col in out and out[col] is not None:
            out[col] = bool(out[col])
    if isinstance(out.get("evidence_links"), str):
        try:
            out["evidence_links"] = json.loads(out["evidence_links"])
        except json.JSONDecodeError:
            out["evidence_links"] = []
    if "verdict" in out:
        out["verdict_label"] = VERDICT_LABELS.get(out["verdict"], "")
    return out


def to_public(row: dict[str, Any]) -> dict[str, Any]:
    data = _normalize(row)
    public = {col: data.get(col) for col in PUBLIC_COLUMNS}
    public["verdict_label"] = data.get("verdict_label", "")
    # Links point to pages people can open, not raw data records.
    public["source_url"] = public_page(public.get("source_url"))
    public["evidence_links"] = [public_page(link) for link in public.get("evidence_links") or []]
    return public


class ClaimRepository:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    # -- reads -------------------------------------------------------------
    def list_public(self, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        rows = self.db.fetch_all(
            "SELECT * FROM claims WHERE approved = :yes AND hidden = :no "
            "ORDER BY claim_date DESC, id DESC LIMIT :limit OFFSET :offset",
            {"yes": True, "no": False, "limit": limit, "offset": offset},
        )
        total = self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM claims WHERE approved = :yes AND hidden = :no", {"yes": True, "no": False}
        )
        return [to_public(r) for r in rows], int(total["n"]) if total else 0

    def get_public(self, slug: str) -> dict[str, Any]:
        row = self.db.fetch_one(
            "SELECT * FROM claims WHERE slug = :slug AND approved = :yes AND hidden = :no",
            {"slug": slug, "yes": True, "no": False},
        )
        if row is None:
            raise NotFound()
        return to_public(row)

    def list_all(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT * FROM claims ORDER BY id DESC")
        return [_normalize(r) for r in rows]

    def get(self, claim_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM claims WHERE id = :id", {"id": claim_id})
        if row is None:
            raise NotFound()
        return _normalize(row)

    def audit(self, claim_id: int) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT action, detail, created_at FROM audit_log WHERE claim_id = :id ORDER BY id",
            {"id": claim_id},
        )

    # -- writes ------------------------------------------------------------
    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        if self._slug_taken(data["slug"]):
            raise Conflict("slug already used")
        values = {col: data.get(col) for col in EDITABLE_COLUMNS}
        values["metric"] = values["metric"] or "manual"
        values["metric_unit"] = values["metric_unit"] or ""
        values["method"] = values["method"] or ""
        values["verdict_summary"] = values["verdict_summary"] or ""
        values["project_reply"] = values["project_reply"] or ""
        values["force_cannot_verify"] = bool(values["force_cannot_verify"])
        values["claim_bound"] = values["claim_bound"] or "about"
        values["evidence_links"] = json.dumps(values["evidence_links"] or [])
        if values["reply_status"] in (None, "awaiting_reply"):
            values["reply_status"] = "not_contacted"
        verdict = self._verdict(
            values["claimed_value"], values["measured_value"], values["force_cannot_verify"], values["claim_bound"]
        )
        stamp = now_iso()
        values.update(
            verdict=verdict.verdict,
            deviation_pct=verdict.deviation_pct,
            measured_at=stamp if values["measured_value"] is not None else None,
            approved=False,
            preapproved=False,
            rejected=False,
            hidden=False,
            auto_published=False,
            hold_reason="",
            origin=data.get("origin") or "manual",
            is_demo=bool(data.get("is_demo", False)),
            created_at=stamp,
            updated_at=stamp,
        )
        cols = list(values.keys())
        sql = (
            f"INSERT INTO claims ({', '.join(cols)}) "  # column names come from the fixed list above
            f"VALUES ({', '.join(':' + c for c in cols)}) RETURNING id"
        )
        with self.db.transaction() as conn:
            row = self.db.run(conn, sql, values).fetchone()
            claim_id = int(row["id"] if not isinstance(row, tuple) else row[0])
            self._log(conn, claim_id, "created", "found automatically" if values["origin"] == "auto" else "")
        if values["origin"] == "auto":
            return self.auto_publish(claim_id)
        return self.get(claim_id)

    def update(self, claim_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        current = self.get(claim_id)
        if not changes:
            return current
        if "slug" in changes and changes["slug"] != current["slug"] and self._slug_taken(changes["slug"]):
            raise Conflict("slug already used")
        status = changes.get("reply_status")
        if status == "awaiting_reply":
            raise RuleError(["use the contact step to start the reply window"])
        today = date.today()
        if status == "no_reply" and reply_window_open(_as_date(current.get("reply_deadline")), today):
            raise RuleError(["the project still has time to reply; wait until the deadline passes"])
        if status == "not_contacted":
            changes = {**changes, "contacted_on": None, "reply_deadline": None}

        merged = {**current, **changes}
        if "claim_bound" in changes and changes["claim_bound"] is None:
            changes = {**changes, "claim_bound": "about"}
            merged["claim_bound"] = "about"
        check_metric_targets(
            merged["metric"], merged.get("token_address"), merged.get("holder_address"),
            merged.get("chain"), merged.get("metric_ref"),
        )

        values = dict(changes)
        if "evidence_links" in values:
            values["evidence_links"] = json.dumps(values["evidence_links"] or [])
        if "measured_value" in values:
            values["measured_at"] = now_iso() if values["measured_value"] is not None else None
            values["confirm_value"] = None  # a new first reading needs a new second reading
            values["confirm_at"] = None
        verdict = self._verdict(
            merged.get("claimed_value"), merged.get("measured_value"), bool(merged.get("force_cannot_verify")),
            merged.get("claim_bound") or "about",
        )
        values.update(
            verdict=verdict.verdict,
            deviation_pct=verdict.deviation_pct,
            approved=False,
            approved_at=None,
            preapproved=False,
            auto_published=False,
            updated_at=now_iso(),
        )
        allowed = set(EDITABLE_COLUMNS) | {
            "verdict", "deviation_pct", "approved", "approved_at", "updated_at", "preapproved",
            "measured_at", "contacted_on", "reply_deadline", "auto_published", "confirm_value", "confirm_at",
        }
        bad = set(values) - allowed
        if bad:
            raise ValueError(f"unknown fields: {sorted(bad)}")
        assignments = ", ".join(f"{col} = :{col}" for col in values)  # names checked against `allowed`
        with self.db.transaction() as conn:
            self.db.run(conn, f"UPDATE claims SET {assignments} WHERE id = :id", {**values, "id": claim_id})
            detail = ", ".join(sorted(changes))
            self._log(conn, claim_id, "edited", detail)
            if current["approved"]:
                self._log(conn, claim_id, "unpublished", "edited after approval, needs a new review")
            elif current.get("preapproved"):
                self._log(conn, claim_id, "approval cleared", "edited after approval, needs a new review")
        return self.get(claim_id)

    def record_measurement(self, claim_id: int, value: float) -> dict[str, Any]:
        claim = self.update(claim_id, {"measured_value": value})
        with self.db.transaction() as conn:
            self._log(conn, claim_id, "measured", "on-chain read")
        return claim

    def mark_contacted(self, claim_id: int, contacted_on: date) -> dict[str, Any]:
        current = self.get(claim_id)
        deadline = add_working_days(contacted_on, self.settings.reply_window_days, self.settings.weekend_days)
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "UPDATE claims SET reply_status = :status, contacted_on = :on, reply_deadline = :deadline, "
                "approved = :no, approved_at = NULL, preapproved = :no, auto_published = :no, updated_at = :now "
                "WHERE id = :id",
                {
                    "status": "awaiting_reply",
                    "on": contacted_on.isoformat(),
                    "deadline": deadline.isoformat(),
                    "no": False,
                    "now": now_iso(),
                    "id": claim_id,
                },
            )
            self._log(conn, claim_id, "contacted", f"reply window ends {deadline.isoformat()}")
            if current["approved"]:
                self._log(conn, claim_id, "unpublished", "contacted again, needs a new review")
        return self.get(claim_id)

    def approve(self, claim_id: int, today: date | None = None) -> dict[str, Any]:
        claim = self.get(claim_id)
        today = today or date.today()
        problems = approval_problems(claim, today)
        if problems:
            raise RuleError(problems)
        status = claim["reply_status"]
        if status == "awaiting_reply":
            status = "no_reply"  # window has passed, approval_problems checked it
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "UPDATE claims SET approved = :yes, approved_at = :now, reply_status = :status, "
                "preapproved = :no, auto_published = :no, updated_at = :now WHERE id = :id",
                {"yes": True, "no": False, "now": now_iso(), "status": status, "id": claim_id},
            )
            self._log(conn, claim_id, "approved", "")
        return self.get(claim_id)

    def unapprove(self, claim_id: int) -> dict[str, Any]:
        self.get(claim_id)
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "UPDATE claims SET approved = :no, approved_at = NULL, preapproved = :no, auto_published = :no, "
                "updated_at = :now WHERE id = :id",
                {"no": False, "now": now_iso(), "id": claim_id},
            )
            self._log(conn, claim_id, "unpublished", "")
        return self.get(claim_id)

    def preapprove(self, claim_id: int, today: date | None = None) -> dict[str, Any]:
        """The one review step: approve the verdict now, publish when the reply window ends.

        If the project has not been contacted yet, this records today as the contact
        day and starts the reply window. If every rule is already met, it publishes now.
        """
        claim = self.get(claim_id)
        today = today or date.today()
        if claim.get("rejected"):
            raise RuleError(["this claim was rejected; restore it before approving"])
        if claim["approved"]:
            return claim
        waiting = (
            "contact the project first and give it the reply window",
            f"the project can reply until {claim.get('reply_deadline')}",
        )
        problems = [p for p in approval_problems(claim, today) if p not in waiting]
        if problems:
            raise RuleError(problems)
        if not approval_problems(claim, today):
            return self.approve(claim_id, today)
        if claim["reply_status"] == "not_contacted":
            claim = self.mark_contacted(claim_id, today)
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "UPDATE claims SET preapproved = :yes, updated_at = :now WHERE id = :id",
                {"yes": True, "now": now_iso(), "id": claim_id},
            )
            self._log(conn, claim_id, "approved", f"goes public after {claim.get('reply_deadline')} unless the project replies")
        return self.get(claim_id)

    def reject(self, claim_id: int) -> dict[str, Any]:
        claim = self.get(claim_id)
        if claim["approved"]:
            raise RuleError(["unpublish the claim before rejecting it"])
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "UPDATE claims SET rejected = :yes, preapproved = :no, updated_at = :now WHERE id = :id",
                {"yes": True, "no": False, "now": now_iso(), "id": claim_id},
            )
            self._log(conn, claim_id, "rejected", "")
        return self.get(claim_id)

    def restore(self, claim_id: int) -> dict[str, Any]:
        self.get(claim_id)
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "UPDATE claims SET rejected = :no, updated_at = :now WHERE id = :id",
                {"no": False, "now": now_iso(), "id": claim_id},
            )
            self._log(conn, claim_id, "restored", "")
        return self.get(claim_id)

    def publish_due(self, today: date | None = None) -> list[str]:
        """Publish every approved claim whose reply window has ended. Returns their slugs."""
        today = today or date.today()
        rows = self.db.fetch_all(
            "SELECT id FROM claims WHERE preapproved = :yes AND approved = :no AND rejected = :no "
            "AND reply_status = :status ORDER BY id",
            {"yes": True, "no": False, "status": "awaiting_reply"},
        )
        published = []
        for row in rows:
            try:
                published.append(self.approve(int(row["id"]), today)["slug"])
            except RuleError:
                continue  # window still open, or something changed; it stays in the queue
        return published

    # -- automatic publishing ----------------------------------------------
    def auto_publish(self, claim_id: int, today: date | None = None) -> dict[str, Any]:
        """Publish an automatic claim if it passes every check, otherwise keep it private with the reason."""
        claim = self.get(claim_id)
        if claim["approved"]:
            return claim
        reasons = hold_reasons(claim, self.settings, today)
        with self.db.transaction() as conn:
            if reasons:
                reason = "; ".join(reasons)[:500]
                self.db.run(
                    conn, "UPDATE claims SET hold_reason = :reason, updated_at = :now WHERE id = :id",
                    {"reason": reason, "now": now_iso(), "id": claim_id},
                )
                if reason != claim.get("hold_reason"):
                    self._log(conn, claim_id, "held back", reason)
            else:
                stamp = now_iso()
                self.db.run(
                    conn,
                    "UPDATE claims SET approved = :yes, approved_at = :now, auto_published = :yes, "
                    "hold_reason = '', preapproved = :no, updated_at = :now WHERE id = :id",
                    {"yes": True, "no": False, "now": stamp, "id": claim_id},
                )
                self._log(conn, claim_id, "published automatically", "passed every automatic check")
        return self.get(claim_id)

    def record_second_reading(self, claim_id: int, value: float, today: date | None = None) -> dict[str, Any]:
        """Store a later, independent reading of the same number, then check the claim again."""
        claim = self.get(claim_id)
        if claim.get("origin") != "auto":
            raise RuleError(["second readings are only used for claims found automatically"])
        if claim["approved"]:
            raise RuleError(["this claim is already public"])
        if claim.get("confirm_value") is not None:
            raise RuleError(["this claim already has a second reading"])
        stamp = now_iso()
        first = str(claim.get("measured_at") or "")[:10]
        if not first or stamp[:10] <= first:
            raise RuleError(["the second reading has to be taken on a later day than the first"])
        with self.db.transaction() as conn:
            self.db.run(
                conn, "UPDATE claims SET confirm_value = :v, confirm_at = :now, updated_at = :now WHERE id = :id",
                {"v": value, "now": stamp, "id": claim_id},
            )
            self._log(conn, claim_id, "second reading", "on-chain read")
        return self.auto_publish(claim_id, today)

    # -- correction requests -------------------------------------------------
    def add_correction(self, data: dict[str, Any]) -> dict[str, Any]:
        """Store a request from the public site. A correction or takedown hides a result page at once."""
        if not data.get("slug"):
            return self._add_page_request(data)
        row = self.db.fetch_one(
            "SELECT id FROM claims WHERE slug = :slug AND approved = :yes AND hidden = :no",
            {"slug": data["slug"], "yes": True, "no": False},
        )
        if row is None:
            raise NotFound()
        claim_id = int(row["id"])
        hide = data["kind"] in CORRECTION_HIDES
        open_count = self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM correction_requests WHERE status = :open", {"open": "open"}
        )
        if open_count and int(open_count["n"]) >= 500:
            raise Conflict("too many open requests right now, please try again later")
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "INSERT INTO correction_requests (claim_id, page, kind, relation, name, email, message, status, "
                "created_at) VALUES (:claim_id, :page, :kind, :relation, :name, :email, :message, :status, :now)",
                {
                    "claim_id": claim_id, "page": f"#/claim/{data['slug']}", "kind": data["kind"],
                    "relation": data["relation"],
                    "name": data["name"], "email": data["email"], "message": data["message"],
                    "status": "open", "now": now_iso(),
                },
            )
            if hide:
                self.db.run(
                    conn, "UPDATE claims SET hidden = :yes, updated_at = :now WHERE id = :id",
                    {"yes": True, "now": now_iso(), "id": claim_id},
                )
                self._log(conn, claim_id, "hidden", f"{data['kind']} request from the public site")
            else:
                self._log(conn, claim_id, "reply received", "from the public site")
        return {"hidden": hide}

    def _too_many_open(self) -> bool:
        row = self.db.fetch_one("SELECT COUNT(*) AS n FROM correction_requests WHERE status = :open", {"open": "open"})
        return bool(row and int(row["n"]) >= 500)

    def _add_page_request(self, data: dict[str, Any]) -> dict[str, Any]:
        """A request about a page that isn't a result, such as a token profile or the site itself."""
        if self._too_many_open():
            raise Conflict("too many open requests right now, please try again later")
        with self.db.transaction() as conn:
            self.db.run(
                conn,
                "INSERT INTO correction_requests (claim_id, page, kind, relation, name, email, message, status, "
                "created_at) VALUES (NULL, :page, :kind, :relation, :name, :email, :message, :status, :now)",
                {"page": data.get("page") or "#/", "kind": data["kind"], "relation": data["relation"],
                 "name": data["name"], "email": data["email"], "message": data["message"],
                 "status": "open", "now": now_iso()},
            )
        return {"hidden": False}

    def list_corrections(self, status: str = "open") -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            "SELECT r.id, r.claim_id, r.page, r.kind, r.relation, r.name, r.email, r.message, r.status, r.created_at, "
            "r.closed_at, c.slug, c.project_name, c.hidden FROM correction_requests r "
            "LEFT JOIN claims c ON c.id = r.claim_id WHERE r.status = :status ORDER BY r.id DESC LIMIT 200",
            {"status": status},
        )
        for r in rows:
            if r.get("hidden") is not None:
                r["hidden"] = bool(r["hidden"])
        return rows

    def close_correction(self, request_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT id, claim_id FROM correction_requests WHERE id = :id", {"id": request_id})
        if row is None:
            raise NotFound()
        with self.db.transaction() as conn:
            self.db.run(
                conn, "UPDATE correction_requests SET status = :closed, closed_at = :now WHERE id = :id",
                {"closed": "closed", "now": now_iso(), "id": request_id},
            )
            if row["claim_id"] is not None:
                self._log(conn, int(row["claim_id"]), "request closed", "")
        return {"ok": True}

    def unhide(self, claim_id: int) -> dict[str, Any]:
        """Show a hidden page again and close its open requests. Use after you checked the request."""
        self.get(claim_id)
        stamp = now_iso()
        with self.db.transaction() as conn:
            self.db.run(
                conn, "UPDATE claims SET hidden = :no, updated_at = :now WHERE id = :id",
                {"no": False, "now": stamp, "id": claim_id},
            )
            self.db.run(
                conn,
                "UPDATE correction_requests SET status = :closed, closed_at = :now "
                "WHERE claim_id = :id AND status = :open",
                {"closed": "closed", "open": "open", "now": stamp, "id": claim_id},
            )
            self._log(conn, claim_id, "shown again", "correction requests closed")
        return self.get(claim_id)

    # -- verified-supply board --------------------------------------------------
    def save_supply(self, rows: list[dict[str, Any]], replace: bool) -> int:
        with self.db.transaction() as conn:
            if replace:
                self.db.run(conn, "DELETE FROM supply_checks")
            for r in rows:
                self.db.run(
                    conn,
                    "INSERT INTO supply_checks (symbol, name, chain, token_address, listed_max, listed_total, "
                    "contract_supply, status, links, contracts, checked_on, market) VALUES (:symbol, :name, :chain, "
                    ":token_address, :listed_max, :listed_total, :contract_supply, :status, :links, :contracts, "
                    ":checked_on, :market)",
                    {**r, "links": json.dumps(r["links"]), "contracts": json.dumps(r.get("contracts") or []),
                     "market": _market_json(r.get("market"))},
                )
        return len(rows)

    def list_supply(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            "SELECT symbol, name, chain, token_address, listed_max, listed_total, contract_supply, status, links, "
            "contracts, checked_on, market FROM supply_checks ORDER BY name, chain LIMIT 2000"
        )
        for r in rows:
            for col in ("links", "contracts"):
                try:
                    r[col] = json.loads(r[col])
                except (TypeError, json.JSONDecodeError):
                    r[col] = []
            r["market"] = _market_load(r.get("market"))
        return rows

    # -- token watch ---------------------------------------------------------------
    WATCH_COLUMNS = ("symbol", "name", "chain", "token_address", "can_mint", "can_pause", "can_block",
                     "upgradeable", "controller", "controller_address", "top10_pct", "link", "checked_on", "market",
                     "top_holders", "holders_as_of", "holders_block", "holders_note")

    def save_watch(self, rows: list[dict[str, Any]], replace: bool) -> int:
        cols = self.WATCH_COLUMNS
        sql = (f"INSERT INTO token_watch ({', '.join(cols)}) "  # column names come from the fixed list above
               f"VALUES ({', '.join(':' + c for c in cols)})")
        with self.db.transaction() as conn:
            if replace:
                self.db.run(conn, "DELETE FROM token_watch")
            for r in rows:
                self.db.run(conn, sql, {**{c: r.get(c) for c in cols}, "market": _market_json(r.get("market")),
                                        "top_holders": json.dumps(r.get("top_holders") or []),
                                        "holders_as_of": r.get("holders_as_of") or "",
                                        "holders_note": r.get("holders_note") or ""})
        return len(rows)

    def list_watch(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            "SELECT symbol, name, chain, token_address, can_mint, can_pause, can_block, upgradeable, controller, "
            "controller_address, top10_pct, link, checked_on, market, top_holders, holders_as_of, holders_block, "
            "holders_note FROM token_watch ORDER BY name, chain LIMIT 3000"
        )
        for r in rows:
            for col in ("can_mint", "can_pause", "can_block", "upgradeable"):
                r[col] = bool(r[col])
            r["market"] = _market_load(r.get("market"))
            try:
                holders = json.loads(r.get("top_holders") or "[]")
            except (TypeError, json.JSONDecodeError):
                holders = []
            r["top_holders"] = holders if isinstance(holders, list) else []
        return rows

    # -- daily run summary -----------------------------------------------------------
    def save_summary(self, day: str, counts: dict[str, int]) -> None:
        with self.db.transaction() as conn:
            self.db.run(conn, "DELETE FROM run_summary WHERE day = :day", {"day": day})
            self.db.run(conn, "INSERT INTO run_summary (day, counts) VALUES (:day, :counts)",
                        {"day": day, "counts": json.dumps(counts)})

    def latest_summary(self) -> dict[str, Any] | None:
        row = self.db.fetch_one("SELECT day, counts FROM run_summary ORDER BY day DESC LIMIT 1")
        if row is None:
            return None
        try:
            counts = json.loads(row["counts"])
        except (TypeError, json.JSONDecodeError):
            counts = {}
        return {"day": row["day"], "counts": counts if isinstance(counts, dict) else {}}

    def delete_draft(self, claim_id: int) -> None:
        claim = self.get(claim_id)
        if claim["approved"]:
            raise RuleError(["unpublish the claim before deleting it"])
        with self.db.transaction() as conn:
            self.db.run(conn, "DELETE FROM claims WHERE id = :id", {"id": claim_id})
            self._log(conn, claim_id, "deleted", "")

    # -- helpers -----------------------------------------------------------
    def _verdict(self, claimed, measured, force, bound="about"):
        return compute_verdict(
            claimed, measured, self.settings.match_max_pct, self.settings.partly_max_pct, force, bound
        )

    def _slug_taken(self, slug: str) -> bool:
        return self.db.fetch_one("SELECT id FROM claims WHERE slug = :slug", {"slug": slug}) is not None

    def _log(self, conn, claim_id: int, action: str, detail: str) -> None:
        self.db.run(
            conn,
            "INSERT INTO audit_log (claim_id, action, detail, created_at) "
            "VALUES (:claim_id, :action, :detail, :created_at)",
            {"claim_id": claim_id, "action": action, "detail": detail[:500], "created_at": now_iso()},
        )


def _as_date(value: Any) -> date | None:
    if not value:
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def approval_problems(claim: dict[str, Any], today: date) -> list[str]:
    """Everything that must be true before a verdict can go public."""
    problems: list[str] = []
    if claim.get("rejected"):
        problems.append("this claim was rejected")
    if claim["verdict"] != CANNOT_VERIFY and claim.get("measured_value") is None:
        problems.append("measured value is missing")
    if claim["verdict"] == CANNOT_VERIFY and not claim.get("force_cannot_verify") and claim.get("measured_value") is None:
        problems.append("add a measured value, or mark the claim as can't verify on purpose")
    if not claim.get("confidence"):
        problems.append("set a confidence level")
    if not (claim.get("verdict_summary") or "").strip():
        problems.append("write a verdict summary")
    if not (claim.get("method") or "").strip():
        problems.append("describe the method")
    if not claim.get("evidence_links"):
        problems.append("add at least one evidence link")
    for field in ("verdict_summary", "method", "metric_label"):
        if find_blocked_words(claim.get(field)):
            problems.append(f"{field} uses blocked wording")
    status = claim.get("reply_status")
    if status == "not_contacted":
        problems.append("contact the project first and give it the reply window")
    elif status == "awaiting_reply" and reply_window_open(_as_date(claim.get("reply_deadline")), today):
        problems.append(f"the project can reply until {claim.get('reply_deadline')}")
    return problems
