import os
import sys
from dataclasses import replace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from starlette.testclient import TestClient  # noqa: E402

from backend.app import create_app  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.db import Database  # noqa: E402
from backend.security import RateLimiter  # noqa: E402

ADMIN_TOKEN = "test-admin-token-that-is-long-enough-0123456789"  # secret-scan: allow


def make_settings(**overrides) -> Settings:
    base = Settings(
        database_url=os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:"),
        admin_token=ADMIN_TOKEN,
        allowed_origins=["https://allowed.example"],
        public_rate_per_minute=1000,
        admin_rate_per_minute=1000,
    )
    return replace(base, **overrides)


def make_db(settings: Settings) -> Database:
    db = Database(settings.database_url)
    db.init_schema()
    if db.kind == "postgres":
        db.execute("TRUNCATE claims, audit_log, correction_requests, supply_checks, token_watch, run_summary RESTART IDENTITY")
    return db


class FakeRpc:
    """Stands in for an RPC endpoint. Maps call data to a hex result."""

    def __init__(self, results: dict[str, str]):
        self.results = results
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url, payload, timeout):
        self.calls.append((url, payload))
        data = payload["params"][0]["data"]
        for prefix, result in self.results.items():
            if data.startswith(prefix):
                return {"jsonrpc": "2.0", "id": 1, "result": result}
        return {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "no"}}


@pytest.fixture
def settings():
    return make_settings()


@pytest.fixture
def db(settings):
    return make_db(settings)


@pytest.fixture
def fake_rpc():
    return FakeRpc({})


@pytest.fixture
def app(settings, db, fake_rpc):
    return create_app(settings, db, transport=fake_rpc, limiter=RateLimiter())


@pytest.fixture
def client(app):
    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def claim_payload(**overrides):
    data = {
        "slug": "test-project-supply",
        "project_name": "Test Project",
        "claim_quote": "Our supply is 1,000,000 tokens.",
        "source_url": "https://example.com/post",
        "claim_date": "2026-01-10",
        "metric_label": "Total supply",
        "metric_unit": "tokens",
        "claimed_value": 1_000_000,
        "chain": "ethereum",
    }
    data.update(overrides)
    return data


def ready_claim(**overrides):
    """A claim with everything needed for approval except the reply step."""
    return claim_payload(
        measured_value=1_050_000,
        confidence="high",
        method="Read total supply at the latest block.",
        verdict_summary="Measured supply is 5% above the stated figure.",
        evidence_links=["https://example.com/evidence"],
        **overrides,
    )


@pytest.fixture(autouse=True)
def _no_public_endpoints(monkeypatch):
    """Tests never reach real endpoints: the built-in public ones are off unless a test turns them on."""
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "0")
    monkeypatch.setenv("PUBLIC_FEED_DEFAULTS", "0")
    monkeypatch.setenv("READ_FULL_STORIES", "0")
    monkeypatch.setenv("OFFICIAL_SOURCE_COINS", "0")
    monkeypatch.setenv("HOLDER_SCAN_MINUTES", "0")
    monkeypatch.setenv("LIST_PAUSE_SECONDS", "0")
