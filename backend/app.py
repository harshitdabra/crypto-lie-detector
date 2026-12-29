"""HTTP API.

Public routes only ever show published claims that aren't hidden. Claims found
automatically publish themselves only when they pass every check in
autopublish.py. Anyone can send a correction request; a correction or
takedown request hides the page until the admin looks at it. Admin routes need the
ADMIN_TOKEN as a Bearer token and are switched off when the token is unset
or shorter than 32 characters.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from typing import Any

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Settings, load_settings
from .db import Database
from .measure import evm
from .measure.dispatch import NotMeasurable, Readers, measure
from .net import GetBytes, get_bytes
from .models import (
    ClaimCreate, ClaimUpdate, ContactRequest, CorrectionCreate, RunSummary, SecondReading, SupplyUpload, WatchUpload,
)
from .repository import ClaimRepository, Conflict, NotFound, RuleError
from .security import (
    API_SECURITY_HEADERS,
    RateLimiter,
    bearer_token,
    client_ip,
    token_matches,
)
from .verdict import VERDICT_LABELS

log = logging.getLogger("cld")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_PAGE_SIZE = 50


def error(status: int, message: str, details: list[str] | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": message}
    if details:
        body["details"] = details
    return JSONResponse(body, status_code=status)


def _validation_details(exc: ValidationError) -> list[str]:
    # Only field names and messages. The submitted values are never echoed back.
    out = []
    for err in exc.errors(include_input=False, include_url=False):
        loc = ".".join(str(p) for p in err.get("loc", ()) if p != "__root__")
        msg = str(err.get("msg", "invalid value")).removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


class SecurityMiddleware:
    """Security headers, CORS allow-list, body size limit and per-IP rate limits."""

    def __init__(self, app: ASGIApp, settings: Settings, limiter: RateLimiter):
        self.app = app
        self.settings = settings
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        path = request.url.path
        is_admin = path.startswith("/api/admin")
        origin = request.headers.get("origin", "")
        cors_ok = (not is_admin) and origin in self.settings.allowed_origins

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                existing = {k.lower() for k, _ in headers}
                for key, value in API_SECURITY_HEADERS.items():
                    if key.lower().encode() not in existing:
                        headers.append((key.lower().encode(), value.encode()))
                if is_admin and b"cache-control" not in existing:
                    headers.append((b"cache-control", b"no-store"))
                if cors_ok:
                    headers.append((b"access-control-allow-origin", origin.encode()))
                    headers.append((b"vary", b"Origin"))
            await send(message)

        if request.method == "OPTIONS":
            if cors_ok:
                resp = Response(status_code=204, headers={
                    "Access-Control-Allow-Methods": "GET",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Access-Control-Max-Age": "600",
                })
            else:
                resp = Response(status_code=403)
            await resp(scope, receive, send_with_headers)
            return

        length = request.headers.get("content-length")
        if length is not None:
            try:
                too_big = int(length) > self.settings.max_body_bytes
            except ValueError:
                too_big = True
            if too_big:
                await error(413, "request body too large")(scope, receive, send_with_headers)
                return

        ip = client_ip(request, self.settings.trust_proxy)
        limit = self.settings.admin_rate_per_minute if is_admin else self.settings.public_rate_per_minute
        bucket = ("admin:" if is_admin else "public:") + ip
        if path.startswith("/api") and not self.limiter.allow(bucket, limit, 60):
            await error(429, "too many requests, slow down")(scope, receive, send_with_headers)
            return

        await self.app(scope, receive, send_with_headers)


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    transport: evm.Transport | None = None,
    limiter: RateLimiter | None = None,
    http_getter: GetBytes | None = None,
) -> Starlette:
    settings = settings or load_settings()
    db = db or Database(settings.database_url)
    repo = ClaimRepository(db, settings)
    limiter = limiter or RateLimiter()
    readers = Readers(rpc=transport or evm._http_transport, http=http_getter or get_bytes)

    # -- helpers -----------------------------------------------------------
    schema_state = {"checked": False}

    def with_schema_retry(fn):
        """Run a public read. If it fails before the database was brought up to date
        (for example right after a deploy that added columns), update it once and retry."""
        try:
            return fn()
        except (NotFound, Conflict):
            raise
        except Exception:
            if schema_state["checked"]:
                raise
            schema_state["checked"] = True
            log.warning("public read failed, bringing the database up to date once")
            db.init_schema()
            return fn()

    def require_admin(request: Request) -> JSONResponse | None:
        if not settings.admin_enabled:
            return error(404, "not found")
        ip = client_ip(request, settings.trust_proxy)
        fail_key = "authfail:" + ip
        window = settings.failed_auth_lockout_seconds
        if limiter.count(fail_key, window) >= settings.failed_auth_limit:
            return error(429, "too many failed attempts, try again later")
        if not token_matches(bearer_token(request), settings.admin_token):
            limiter.add(fail_key)
            log.warning("admin auth failed")
            return error(401, "unauthorized")
        return None

    async def read_json(request: Request) -> Any:
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise _BadRequest("content type must be application/json")
        body = await request.body()
        if len(body) > settings.max_body_bytes:
            raise _BadRequest("request body too large", 413)
        if not body:
            return {}
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise _BadRequest("body is not valid JSON") from exc

    def claim_id_of(request: Request) -> int:
        return int(request.path_params["claim_id"])

    def admin_route(handler):
        async def wrapped(request: Request) -> Response:
            denied = require_admin(request)
            if denied is not None:
                return denied
            try:
                return await handler(request)
            except _BadRequest as exc:
                return error(exc.status, exc.message)
            except ValidationError as exc:
                return error(422, "invalid input", _validation_details(exc))
            except NotFound:
                return error(404, "claim not found")
            except Conflict as exc:
                return error(409, str(exc))
            except RuleError as exc:
                return error(409, "review rules not met", exc.problems)
            except evm.MeasureError as exc:
                return error(502, f"on-chain read failed: {exc}")
            except ValueError as exc:
                return error(422, "invalid input", [str(exc).removeprefix("Value error, ")])
        return wrapped

    # -- public ------------------------------------------------------------
    async def health(request: Request) -> Response:
        return JSONResponse({"ok": True})

    async def public_config(request: Request) -> Response:
        return JSONResponse({
            "verdict_limits_pct": {"matches": settings.match_max_pct, "partly_matches": settings.partly_max_pct},
            "verdict_labels": VERDICT_LABELS,
            "reply_window_working_days": settings.reply_window_days,
            "auto_publish": settings.auto_publish,
            "auto_max_gap_pct": settings.auto_max_gap_pct,
        })

    async def list_claims(request: Request) -> Response:
        try:
            limit = min(max(int(request.query_params.get("limit", "20")), 1), MAX_PAGE_SIZE)
            page = max(int(request.query_params.get("page", "1")), 1)
        except ValueError:
            return error(400, "limit and page must be whole numbers")
        if page > 10_000:
            return error(400, "page is too large")
        items, total = await run_in_threadpool(with_schema_retry, lambda: repo.list_public(limit, (page - 1) * limit))
        return JSONResponse(
            {"items": items, "total": total, "page": page, "limit": limit},
            headers={"Cache-Control": "public, max-age=60"},
        )

    async def get_claim(request: Request) -> Response:
        slug = request.path_params["slug"]
        if len(slug) > 80 or not SLUG_RE.match(slug):
            return error(404, "claim not found")
        try:
            claim = await run_in_threadpool(with_schema_retry, lambda: repo.get_public(slug))
            return JSONResponse(claim, headers={"Cache-Control": "public, max-age=60"})
        except NotFound:
            return error(404, "claim not found")

    async def supply_board(request: Request) -> Response:
        rows = await run_in_threadpool(with_schema_retry, repo.list_supply)
        return JSONResponse({"items": rows, "total": len(rows)}, headers={"Cache-Control": "public, max-age=300"})

    async def token_watch(request: Request) -> Response:
        rows = await run_in_threadpool(with_schema_retry, repo.list_watch)
        return JSONResponse({"items": rows, "total": len(rows)}, headers={"Cache-Control": "public, max-age=300"})

    async def run_summary(request: Request) -> Response:
        summary = await run_in_threadpool(with_schema_retry, repo.latest_summary)
        return JSONResponse(summary or {"day": None, "counts": {}}, headers={"Cache-Control": "public, max-age=300"})

    async def submit_correction(request: Request) -> Response:
        ip = client_ip(request, settings.trust_proxy)
        if not limiter.allow("correct:" + ip, settings.correction_rate_per_hour, 3600):
            return error(429, "too many requests from you today, please try again later")
        try:
            data = CorrectionCreate.model_validate(await read_json(request))
        except _BadRequest as exc:
            return error(exc.status, exc.message)
        except ValidationError as exc:
            return error(422, "please check the form", _validation_details(exc))
        if data.website:
            return JSONResponse({"ok": True, "hidden": False}, status_code=202)  # bot; nothing stored
        try:
            result = await run_in_threadpool(with_schema_retry, lambda: repo.add_correction(data.model_dump()))
        except NotFound:
            return error(404, "claim not found")
        except Conflict as exc:
            return error(503, str(exc))
        return JSONResponse({"ok": True, **result}, status_code=202)

    # -- admin -------------------------------------------------------------
    @admin_route
    async def admin_list(request: Request) -> Response:
        return JSONResponse({"items": repo.list_all()})

    @admin_route
    async def admin_get(request: Request) -> Response:
        cid = claim_id_of(request)
        claim = repo.get(cid)
        claim["audit"] = repo.audit(cid)
        return JSONResponse(claim)

    @admin_route
    async def admin_create(request: Request) -> Response:
        data = ClaimCreate.model_validate(await read_json(request))
        claim = repo.create(data.model_dump())
        return JSONResponse(claim, status_code=201)

    @admin_route
    async def admin_update(request: Request) -> Response:
        data = ClaimUpdate.model_validate(await read_json(request))
        changes = data.model_dump(exclude_unset=True)
        required = ("slug", "project_name", "claim_quote", "source_url", "claim_date", "metric_label", "chain", "metric")
        for key in required:
            if key in changes and changes[key] is None:
                raise ValueError(f"{key} can't be empty")
        return JSONResponse(repo.update(claim_id_of(request), changes))

    @admin_route
    async def admin_delete(request: Request) -> Response:
        repo.delete_draft(claim_id_of(request))
        return Response(status_code=204)

    @admin_route
    async def admin_contact(request: Request) -> Response:
        data = ContactRequest.model_validate(await read_json(request))
        on = date.fromisoformat(data.contacted_on) if data.contacted_on else date.today()
        if on > date.today():
            raise ValueError("contacted_on can't be in the future")
        return JSONResponse(repo.mark_contacted(claim_id_of(request), on))

    @admin_route
    async def admin_measure(request: Request) -> Response:
        cid = claim_id_of(request)
        claim = repo.get(cid)
        try:
            value = await run_in_threadpool(measure, claim, settings, readers)
        except NotMeasurable as exc:
            raise _BadRequest(str(exc)) from exc
        return JSONResponse(repo.record_measurement(cid, value))

    @admin_route
    async def admin_preapprove(request: Request) -> Response:
        return JSONResponse(repo.preapprove(claim_id_of(request)))

    @admin_route
    async def admin_reject(request: Request) -> Response:
        return JSONResponse(repo.reject(claim_id_of(request)))

    @admin_route
    async def admin_restore(request: Request) -> Response:
        return JSONResponse(repo.restore(claim_id_of(request)))

    @admin_route
    async def admin_publish_due(request: Request) -> Response:
        return JSONResponse({"published": repo.publish_due()})

    @admin_route
    async def admin_schema(request: Request) -> Response:
        await run_in_threadpool(db.init_schema)
        return JSONResponse({"ok": True})

    @admin_route
    async def admin_supply(request: Request) -> Response:
        data = SupplyUpload.model_validate(await read_json(request))
        rows = [r.model_dump() for r in data.rows]
        saved = await run_in_threadpool(repo.save_supply, rows, data.replace)
        return JSONResponse({"saved": saved})

    @admin_route
    async def admin_summary(request: Request) -> Response:
        data = RunSummary.model_validate(await read_json(request))
        await run_in_threadpool(repo.save_summary, data.day, data.counts)
        return JSONResponse({"saved": True})

    @admin_route
    async def admin_watch(request: Request) -> Response:
        data = WatchUpload.model_validate(await read_json(request))
        saved = await run_in_threadpool(repo.save_watch, [r.model_dump() for r in data.rows], data.replace)
        return JSONResponse({"saved": saved})

    @admin_route
    async def admin_second_reading(request: Request) -> Response:
        data = SecondReading.model_validate(await read_json(request))
        return JSONResponse(repo.record_second_reading(claim_id_of(request), data.measured_value))

    @admin_route
    async def admin_auto_check(request: Request) -> Response:
        return JSONResponse(repo.auto_publish(claim_id_of(request)))

    @admin_route
    async def admin_unhide(request: Request) -> Response:
        return JSONResponse(repo.unhide(claim_id_of(request)))

    @admin_route
    async def admin_corrections(request: Request) -> Response:
        status = request.query_params.get("status", "open")
        if status not in ("open", "closed"):
            raise _BadRequest("status must be open or closed")
        return JSONResponse({"items": repo.list_corrections(status)})

    @admin_route
    async def admin_close_correction(request: Request) -> Response:
        return JSONResponse(repo.close_correction(int(request.path_params["request_id"])))

    @admin_route
    async def admin_approve(request: Request) -> Response:
        return JSONResponse(repo.approve(claim_id_of(request)))

    @admin_route
    async def admin_unapprove(request: Request) -> Response:
        return JSONResponse(repo.unapprove(claim_id_of(request)))

    async def not_found(request: Request, exc: Exception) -> Response:
        return error(404, "not found")

    async def method_not_allowed(request: Request, exc: Exception) -> Response:
        return error(405, "method not allowed")

    async def server_error(request: Request, exc: Exception) -> Response:
        log.exception("unhandled error")
        return error(500, "something went wrong")

    routes = [
        Route("/api/health", health, methods=["GET"]),
        Route("/api/config", public_config, methods=["GET"]),
        Route("/api/claims", list_claims, methods=["GET"]),
        Route("/api/claims/{slug}", get_claim, methods=["GET"]),
        Route("/api/corrections", submit_correction, methods=["POST"]),
        Route("/api/supply", supply_board, methods=["GET"]),
        Route("/api/watch", token_watch, methods=["GET"]),
        Route("/api/admin/watch", admin_watch, methods=["POST"]),
        Route("/api/summary", run_summary, methods=["GET"]),
        Route("/api/admin/summary", admin_summary, methods=["POST"]),
        Route("/api/admin/supply", admin_supply, methods=["POST"]),
        Route("/api/admin/claims", admin_list, methods=["GET"]),
        Route("/api/admin/claims", admin_create, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}", admin_get, methods=["GET"]),
        Route("/api/admin/claims/{claim_id:int}", admin_update, methods=["PATCH"]),
        Route("/api/admin/claims/{claim_id:int}", admin_delete, methods=["DELETE"]),
        Route("/api/admin/claims/{claim_id:int}/contact", admin_contact, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/measure", admin_measure, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/approve", admin_approve, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/unapprove", admin_unapprove, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/preapprove", admin_preapprove, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/reject", admin_reject, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/restore", admin_restore, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/second-reading", admin_second_reading, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/auto-check", admin_auto_check, methods=["POST"]),
        Route("/api/admin/claims/{claim_id:int}/unhide", admin_unhide, methods=["POST"]),
        Route("/api/admin/corrections", admin_corrections, methods=["GET"]),
        Route("/api/admin/corrections/{request_id:int}/close", admin_close_correction, methods=["POST"]),
        Route("/api/admin/publish-due", admin_publish_due, methods=["POST"]),
        Route("/api/admin/schema", admin_schema, methods=["POST"]),
    ]
    app = Starlette(
        debug=False,
        routes=routes,
        middleware=[Middleware(SecurityMiddleware, settings=settings, limiter=limiter)],
        exception_handlers={404: not_found, 405: method_not_allowed, 500: server_error, Exception: server_error},
    )
    app.state.repo = repo
    app.state.db = db
    return app


class _BadRequest(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status
