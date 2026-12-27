from tests.conftest import ready_claim


def _publish(client, auth, **overrides):
    r = client.post("/api/admin/claims", json=ready_claim(**overrides), headers=auth)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    client.post(f"/api/admin/claims/{cid}/contact", json={"contacted_on": "2026-01-01"}, headers=auth)
    r = client.post(f"/api/admin/claims/{cid}/approve", json={}, headers=auth)
    assert r.status_code == 200, r.text
    return cid


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_empty_state(client):
    r = client.get("/api/claims")
    assert r.status_code == 200
    assert r.json()["items"] == [] and r.json()["total"] == 0


def test_unapproved_claims_hidden(client, auth):
    client.post("/api/admin/claims", json=ready_claim(), headers=auth)
    assert client.get("/api/claims").json()["items"] == []
    assert client.get("/api/claims/test-project-supply").status_code == 404


def test_approved_claim_shown_without_private_fields(client, auth):
    _publish(client, auth)
    items = client.get("/api/claims").json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["verdict"] == "matches" and item["verdict_label"] == "Data matches the claim"
    for hidden in ("id", "approved", "force_cannot_verify", "created_at", "updated_at"):
        assert hidden not in item
    detail = client.get("/api/claims/test-project-supply")
    assert detail.status_code == 200
    assert detail.json()["evidence_links"] == ["https://example.com/evidence"]


def test_pagination_limits(client, auth):
    for i in range(3):
        _publish(client, auth, slug=f"claim-{i}")
    r = client.get("/api/claims?limit=2&page=2").json()
    assert r["total"] == 3 and len(r["items"]) == 1
    assert client.get("/api/claims?limit=9999").json()["limit"] == 50
    assert client.get("/api/claims?limit=abc").status_code == 400
    assert client.get("/api/claims?page=999999").status_code == 400


def test_bad_slug_is_404(client):
    for slug in ["..%2F..", "UPPER", "a" * 100, "x'%20OR%201=1--"]:
        assert client.get(f"/api/claims/{slug}").status_code == 404


def test_sql_injection_attempt_in_slug(client, auth):
    _publish(client, auth)
    r = client.get("/api/claims/test-project-supply' OR '1'='1")
    assert r.status_code == 404


def test_config(client):
    r = client.get("/api/config").json()
    assert r["verdict_limits_pct"] == {"matches": 10.0, "partly_matches": 30.0}
    assert r["reply_window_working_days"] == 5


def test_unknown_route_and_method(client):
    assert client.get("/api/nope").status_code == 404
    assert client.post("/api/claims", json={}).status_code == 405
    assert client.delete("/api/claims/x").status_code == 405
