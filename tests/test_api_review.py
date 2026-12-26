"""The one-step review flow: approve, reject, restore, publish when due."""

import sqlite3
from datetime import date, timedelta

from backend.db import Database
from backend.repository import ClaimRepository
from tests.conftest import claim_payload, make_settings, ready_claim


def create(client, auth, **kw):
    payload = ready_claim()
    payload.update(kw)
    resp = client.post("/api/admin/claims", json=payload, headers=auth)
    assert resp.status_code == 201, resp.text
    return resp.json()


def public_slugs(client):
    return [c["slug"] for c in client.get("/api/claims").json()["items"]]


def test_new_routes_need_token(client):
    for path in ("/api/admin/claims/1/preapprove", "/api/admin/claims/1/reject", "/api/admin/claims/1/restore",
                 "/api/admin/publish-due", "/api/admin/schema"):
        assert client.post(path, json={}).status_code == 401


def test_approve_starts_window_and_stays_private(client, auth):
    c = create(client, auth)
    resp = client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["preapproved"] is True and body["approved"] is False
    assert body["reply_status"] == "awaiting_reply" and body["contacted_on"] == date.today().isoformat()
    assert public_slugs(client) == []
    # still inside the window: publish-due leaves it alone
    assert client.post("/api/admin/publish-due", json={}, headers=auth).json() == {"published": []}
    assert public_slugs(client) == []


def test_publish_due_after_window(app, client, auth):
    c = create(client, auth)
    client.post(f"/api/admin/claims/{c['id']}/contact", json={"contacted_on": (date.today() - timedelta(days=20)).isoformat()}, headers=auth)
    # window already over, so approving publishes at once
    body = client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth).json()
    assert body["approved"] is True and body["reply_status"] == "no_reply"
    assert public_slugs(client) == [c["slug"]]


def test_publish_due_runs_on_later_day(app, client, auth):
    repo: ClaimRepository = app.state.repo
    c = create(client, auth)
    client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth)
    later = date.today() + timedelta(days=30)
    assert repo.publish_due(later) == [c["slug"]]
    assert public_slugs(client) == [c["slug"]]
    audit = client.get(f"/api/admin/claims/{c['id']}", headers=auth).json()["audit"]
    assert [a["action"] for a in audit][-1] == "approved"


def test_project_reply_clears_approval(app, client, auth):
    repo: ClaimRepository = app.state.repo
    c = create(client, auth)
    client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth)
    body = client.patch(f"/api/admin/claims/{c['id']}", json={"reply_status": "replied", "project_reply": "We count it differently."}, headers=auth).json()
    assert body["preapproved"] is False
    assert repo.publish_due(date.today() + timedelta(days=30)) == []
    # approving again after reading the reply publishes now (reply already in)
    body = client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth).json()
    assert body["approved"] is True


def test_approve_refuses_incomplete_claims(client, auth):
    resp = client.post("/api/admin/claims", json=claim_payload(), headers=auth)
    cid = resp.json()["id"]
    resp = client.post(f"/api/admin/claims/{cid}/preapprove", json={}, headers=auth)
    assert resp.status_code == 409
    assert "set a confidence level" in resp.json()["details"]
    assert client.get(f"/api/admin/claims/{cid}", headers=auth).json()["reply_status"] == "not_contacted"


def test_reject_and_restore(client, auth):
    c = create(client, auth)
    body = client.post(f"/api/admin/claims/{c['id']}/reject", json={}, headers=auth).json()
    assert body["rejected"] is True
    assert client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth).status_code == 409
    # a rejected claim keeps its slug, so the finder can't add it again
    assert client.post("/api/admin/claims", json=ready_claim(), headers=auth).status_code == 409
    body = client.post(f"/api/admin/claims/{c['id']}/restore", json={}, headers=auth).json()
    assert body["rejected"] is False


def test_cannot_reject_published(client, auth):
    c = create(client, auth, reply_status="replied")
    client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    assert client.post(f"/api/admin/claims/{c['id']}/reject", json={}, headers=auth).status_code == 409


def test_unapprove_clears_preapproval(client, auth):
    c = create(client, auth)
    client.post(f"/api/admin/claims/{c['id']}/preapprove", json={}, headers=auth)
    body = client.post(f"/api/admin/claims/{c['id']}/unapprove", json={}, headers=auth).json()
    assert body["preapproved"] is False


def test_auto_origin_and_bound_saved(client, auth):
    c = create(client, auth, origin="auto", claim_bound="at_least", measured_value=2_000_000)
    assert c["origin"] == "auto" and c["claim_bound"] == "at_least"
    assert c["verdict"] == "matches" and c["deviation_pct"] == 0.0
    pub = client.post(f"/api/admin/claims/{c['id']}/contact", json={"contacted_on": "2026-01-01"}, headers=auth)
    assert pub.status_code == 200


def test_bad_origin_rejected(client, auth):
    assert client.post("/api/admin/claims", json=ready_claim(origin="robot"), headers=auth).status_code == 422


def test_schema_route_is_idempotent(client, auth):
    for _ in range(2):
        assert client.post("/api/admin/schema", json={}, headers=auth).json() == {"ok": True}


def test_public_view_shows_bound_not_review_fields(client, auth):
    c = create(client, auth, reply_status="replied", claim_bound="at_most", measured_value=900_000)
    client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    pub = client.get(f"/api/claims/{c['slug']}").json()
    assert pub["claim_bound"] == "at_most"
    for hidden in ("preapproved", "rejected", "origin", "id"):
        assert hidden not in pub


def test_migration_adds_columns_to_old_table(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE claims (id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL UNIQUE, project_name TEXT NOT NULL,"
        " claim_quote TEXT NOT NULL, source_url TEXT NOT NULL, claim_date TEXT NOT NULL, metric TEXT NOT NULL DEFAULT 'manual',"
        " metric_label TEXT NOT NULL, metric_unit TEXT NOT NULL DEFAULT '', claimed_value DOUBLE PRECISION, chain TEXT NOT NULL,"
        " token_address TEXT, holder_address TEXT, method TEXT NOT NULL DEFAULT '', measured_value DOUBLE PRECISION,"
        " measured_at TEXT, force_cannot_verify BOOLEAN NOT NULL DEFAULT FALSE, verdict TEXT NOT NULL DEFAULT 'cannot_verify',"
        " deviation_pct DOUBLE PRECISION, confidence TEXT, verdict_summary TEXT NOT NULL DEFAULT '', evidence_links TEXT NOT NULL DEFAULT '[]',"
        " reply_status TEXT NOT NULL DEFAULT 'not_contacted', contacted_on TEXT, reply_deadline TEXT, project_reply TEXT NOT NULL DEFAULT '',"
        " approved BOOLEAN NOT NULL DEFAULT FALSE, approved_at TEXT, is_demo BOOLEAN NOT NULL DEFAULT FALSE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO claims (slug, project_name, claim_quote, source_url, claim_date, metric_label, chain, created_at, updated_at)"
                 " VALUES ('old-one', 'Old', 'q', 'https://x.example', '2026-01-01', 'Supply', 'ethereum', 'now', 'now')")
    conn.commit()
    conn.close()
    db = Database(f"sqlite:///{path}")
    db.init_schema()
    db.init_schema()
    row = db.fetch_one("SELECT claim_bound, preapproved, rejected, origin FROM claims WHERE slug = 'old-one'")
    assert row["claim_bound"] == "about" and not row["preapproved"] and not row["rejected"] and row["origin"] == "manual"
    repo = ClaimRepository(db, make_settings(database_url=f"sqlite:///{path}"))
    assert repo.publish_due() == []
