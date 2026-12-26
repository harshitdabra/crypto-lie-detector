from datetime import date, timedelta

import pytest

from tests.conftest import ADMIN_TOKEN, claim_payload, ready_claim


def create(client, auth, payload=None):
    r = client.post("/api/admin/claims", json=payload or ready_claim(), headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def test_admin_needs_token(client):
    assert client.get("/api/admin/claims").status_code == 401
    assert client.get("/api/admin/claims", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/admin/claims", headers={"Authorization": ADMIN_TOKEN}).status_code == 401
    assert client.post("/api/admin/claims", json=claim_payload()).status_code == 401


def test_admin_disabled_without_strong_token():
    from starlette.testclient import TestClient

    from backend.app import create_app
    from tests.conftest import make_db, make_settings

    s = make_settings(admin_token="short")
    c = TestClient(create_app(s, make_db(s)))
    assert c.get("/api/admin/claims", headers={"Authorization": "Bearer short"}).status_code == 404


def test_create_and_verdict(client, auth):
    c = create(client, auth)
    assert c["verdict"] == "matches"
    assert c["deviation_pct"] == pytest.approx(5.0)
    assert c["approved"] is False
    assert c["reply_status"] == "not_contacted"


def test_create_rejects_bad_input(client, auth):
    r = client.post("/api/admin/claims", json=claim_payload(source_url="javascript:alert(1)"), headers=auth)
    assert r.status_code == 422
    assert "javascript" not in r.text  # input is never echoed back
    r = client.post("/api/admin/claims", json=claim_payload(verdict_summary="clearly fake"), headers=auth)
    assert r.status_code == 422


def test_duplicate_slug(client, auth):
    create(client, auth)
    r = client.post("/api/admin/claims", json=ready_claim(), headers=auth)
    assert r.status_code == 409


def test_content_type_and_json_checks(client, auth):
    r = client.post("/api/admin/claims", content=b"{}", headers={**auth, "Content-Type": "text/plain"})
    assert r.status_code == 400
    r = client.post("/api/admin/claims", content=b"{bad", headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 400


def test_body_too_large(client, auth):
    big = {"x": "a" * 40_000}
    r = client.post("/api/admin/claims", json=big, headers=auth)
    assert r.status_code == 413


def test_approval_blocked_until_rules_met(client, auth):
    c = create(client, auth, claim_payload())
    r = client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    assert r.status_code == 409
    problems = " ".join(r.json()["details"])
    for bit in ("confidence", "summary", "method", "evidence", "contact"):
        assert bit in problems


def test_reply_window_blocks_approval(client, auth):
    c = create(client, auth)
    today = date.today().isoformat()
    r = client.post(f"/api/admin/claims/{c['id']}/contact", json={"contacted_on": today}, headers=auth)
    assert r.json()["reply_status"] == "awaiting_reply"
    assert r.json()["reply_deadline"] > today
    r = client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    assert r.status_code == 409
    assert "can reply until" in " ".join(r.json()["details"])
    r = client.patch(f"/api/admin/claims/{c['id']}", json={"reply_status": "no_reply"}, headers=auth)
    assert r.status_code == 409


def test_approval_after_window_marks_no_reply(client, auth):
    c = create(client, auth)
    old = (date.today() - timedelta(days=30)).isoformat()
    client.post(f"/api/admin/claims/{c['id']}/contact", json={"contacted_on": old}, headers=auth)
    r = client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["approved"] is True
    assert r.json()["reply_status"] == "no_reply"


def test_contact_date_in_future_rejected(client, auth):
    c = create(client, auth)
    future = (date.today() + timedelta(days=3)).isoformat()
    r = client.post(f"/api/admin/claims/{c['id']}/contact", json={"contacted_on": future}, headers=auth)
    assert r.status_code == 422


def test_replied_claim_can_be_approved(client, auth):
    c = create(client, auth, ready_claim(reply_status="replied", project_reply="Thanks, numbers are from Q1."))
    r = client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    assert r.status_code == 200


def test_edit_unpublishes_and_recomputes(client, auth):
    c = create(client, auth, ready_claim(reply_status="replied"))
    client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    r = client.patch(f"/api/admin/claims/{c['id']}", json={"measured_value": 2_000_000}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["approved"] is False
    assert body["verdict"] == "does_not_match"
    assert client.get("/api/claims").json()["items"] == []
    audit = client.get(f"/api/admin/claims/{c['id']}", headers=auth).json()["audit"]
    assert [a["action"] for a in audit] == ["created", "approved", "edited", "unpublished"]


def test_edit_cannot_set_verdict_or_approved(client, auth):
    c = create(client, auth)
    for field, value in (("verdict", "matches"), ("approved", True), ("is_demo", True)):
        r = client.patch(f"/api/admin/claims/{c['id']}", json={field: value}, headers=auth)
        assert r.status_code == 422


def test_edit_cannot_blank_required_field(client, auth):
    c = create(client, auth)
    r = client.patch(f"/api/admin/claims/{c['id']}", json={"project_name": None}, headers=auth)
    assert r.status_code == 422


def test_force_cannot_verify_then_approve(client, auth):
    payload = claim_payload(
        force_cannot_verify=True, confidence="low", method="No public contract for this metric.",
        verdict_summary="The figure can't be checked on-chain.", evidence_links=["https://example.com/e"],
        reply_status="replied",
    )
    c = create(client, auth, payload)
    assert c["verdict"] == "cannot_verify"
    assert client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth).status_code == 200


def test_unapprove_and_delete(client, auth):
    c = create(client, auth, ready_claim(reply_status="replied"))
    client.post(f"/api/admin/claims/{c['id']}/approve", json={}, headers=auth)
    assert client.delete(f"/api/admin/claims/{c['id']}", headers=auth).status_code == 409
    r = client.post(f"/api/admin/claims/{c['id']}/unapprove", json={}, headers=auth)
    assert r.json()["approved"] is False
    assert client.delete(f"/api/admin/claims/{c['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/admin/claims/{c['id']}", headers=auth).status_code == 404


def test_missing_claim(client, auth):
    assert client.get("/api/admin/claims/999", headers=auth).status_code == 404
    assert client.post("/api/admin/claims/999/approve", json={}, headers=auth).status_code == 404


def test_admin_responses_not_cached(client, auth):
    r = client.get("/api/admin/claims", headers=auth)
    assert r.headers["cache-control"] == "no-store"
