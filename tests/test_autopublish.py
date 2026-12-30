"""Automatic publishing: only clear-cut results go public, the rest stay private."""

from dataclasses import replace
from datetime import date, timedelta

import pytest
from starlette.testclient import TestClient

from backend.app import create_app
from backend.autopublish import WAITING_FOR_SECOND, hold_reasons, needs_second_reading, second_reading_agrees
from backend.security import RateLimiter
from tests.conftest import claim_payload, make_db, make_settings

TOKEN = "0x" + "2" * 40
TODAY = date.today()


def auto_claim(**overrides):
    data = claim_payload(
        origin="auto",
        slug="exm-total-supply-abc12345",
        claim_date=(TODAY - timedelta(days=1)).isoformat(),
        metric="erc20_total_supply",
        token_address=TOKEN,
        measured_value=1_020_000,
        confidence="high",
        method="Automatic check: read the total supply of the token contract at the latest block.",
        verdict_summary="The figure read today is 1,020,000 tokens, 2.0% above the stated 1,000,000 tokens.",
        evidence_links=["https://example.com/post", "https://chain-record.example/token/" + TOKEN],
    )
    data.update(overrides)
    return data


def as_row(payload, **extra):
    """A stored-claim shape for the pure rule checks."""
    row = dict(payload)
    row.update(verdict="matches", deviation_pct=2.0, measured_at=TODAY.isoformat() + "T05:00:00+00:00",
               reply_status="not_contacted", claim_bound="about")
    row.update(extra)
    return row


def create(client, auth, **kw):
    resp = client.post("/api/admin/claims", json=auto_claim(**kw), headers=auth)
    assert resp.status_code == 201, resp.text
    return resp.json()


def public_slugs(client):
    return [c["slug"] for c in client.get("/api/claims").json()["items"]]


# -- the rules ----------------------------------------------------------------

def test_clear_cut_result_passes(settings):
    assert hold_reasons(as_row(auto_claim()), settings) == []


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"origin": "manual"}, "added by hand"),
        ({"confidence": "medium"}, "confidence is not high"),
        ({"metric": "manual"}, "not a single direct on-chain reading"),
        ({"metric": "tvl_usd"}, "not a single direct on-chain reading"),
        ({"verdict": "cannot_verify", "deviation_pct": None}, "no clear result"),
        ({"deviation_pct": 250.0, "verdict": "does_not_match", "confirm_value": 1}, "gap above 200%"),
        ({"evidence_links": ["https://example.com/post"]}, "no link to the on-chain record"),
        ({"claim_quote": "After the rug pull, supply is 1M."}, "claim quote uses words about intent"),
        ({"project_name": "Scam Coin"}, "project name uses words"),
        ({"claim_date": (TODAY - timedelta(days=30)).isoformat()}, "read more than 7 days after the claim"),
        ({"reply_status": "replied"}, "follows the reply window"),
        ({"hidden": True}, "hidden after a correction request"),
        ({"rejected": True}, "rejected"),
        ({"verdict": "does_not_match", "deviation_pct": 50.0}, WAITING_FOR_SECOND),
        ({"verdict": "partly_matches", "deviation_pct": 20.0}, WAITING_FOR_SECOND),
    ],
)
def test_anything_unclear_is_held(settings, change, reason):
    reasons = hold_reasons(as_row(auto_claim(), **change), settings)
    assert any(reason in r for r in reasons), reasons


def test_switch_off(settings):
    off = replace(settings, auto_publish=False)
    assert "automatic publishing is switched off" in hold_reasons(as_row(auto_claim()), off)


def test_second_reading_must_be_later_and_agree(settings):
    row = as_row(auto_claim(claimed_value=1_000_000, measured_value=1_500_000), verdict="does_not_match", deviation_pct=50.0)
    later = (TODAY + timedelta(days=1)).isoformat() + "T05:00:00+00:00"
    assert needs_second_reading(row, settings)
    assert not second_reading_agrees({**row, "confirm_value": 1_500_000, "confirm_at": row["measured_at"]}, settings)
    assert second_reading_agrees({**row, "confirm_value": 1_490_000, "confirm_at": later}, settings)
    assert not second_reading_agrees({**row, "confirm_value": 1_050_000, "confirm_at": later}, settings)
    assert hold_reasons({**row, "confirm_value": 1_490_000, "confirm_at": later}, settings) == []
    assert "second reading didn't agree with the first" in hold_reasons(
        {**row, "confirm_value": 1_050_000, "confirm_at": later}, settings)


# -- through the API ------------------------------------------------------------

def test_clear_cut_auto_claim_publishes_itself(client, auth):
    c = create(client, auth)
    assert c["approved"] is True and c["auto_published"] is True and c["hold_reason"] == ""
    assert public_slugs(client) == [c["slug"]]
    page = client.get(f"/api/claims/{c['slug']}").json()
    assert page["auto_published"] is True and page["verdict_label"] == "Data matches the claim"
    audit = client.get(f"/api/admin/claims/{c['id']}", headers=auth).json()["audit"]
    assert [a["action"] for a in audit] == ["created", "published automatically"]


def test_unclear_auto_claim_stays_private(client, auth):
    c = create(client, auth, evidence_links=["https://example.com/post"])
    assert c["approved"] is False and "no link to the on-chain record" in c["hold_reason"]
    assert public_slugs(client) == []
    assert client.get(f"/api/claims/{c['slug']}").status_code == 404


def test_manual_claims_never_publish_themselves(client, auth):
    body = client.post("/api/admin/claims", json=auto_claim(origin="manual"), headers=auth).json()
    assert body["approved"] is False and body["auto_published"] is False
    assert public_slugs(client) == []


def test_switch_off_keeps_everything_private(db, auth):
    off = make_settings(auto_publish=False)
    client = TestClient(create_app(off, db, limiter=RateLimiter()), base_url="https://testserver")
    c = create(client, auth)
    assert c["approved"] is False and "switched off" in c["hold_reason"]


def test_off_result_needs_a_later_matching_reading(app, client, auth, db):
    c = create(client, auth, measured_value=1_500_000)
    assert c["verdict"] == "does_not_match" and c["approved"] is False
    assert WAITING_FOR_SECOND in c["hold_reason"]
    url = f"/api/admin/claims/{c['id']}/second-reading"
    # same day as the first reading: refused
    assert client.post(url, json={"measured_value": 1_500_000}, headers=auth).status_code == 409
    yesterday = (TODAY - timedelta(days=1)).isoformat() + "T05:00:00+00:00"
    db.execute("UPDATE claims SET measured_at = :m WHERE id = :id", {"m": yesterday, "id": c["id"]})
    assert client.post(url, json={"measured_value": -1}, headers=auth).status_code == 422
    body = client.post(url, json={"measured_value": 1_490_000}, headers=auth).json()
    assert body["approved"] is True and body["auto_published"] is True and body["confirm_value"] == 1_490_000
    assert public_slugs(client) == [c["slug"]]
    # only one second reading, and only before publishing
    assert client.post(url, json={"measured_value": 1}, headers=auth).status_code == 409


def test_disagreeing_second_reading_stays_private(client, auth, db):
    c = create(client, auth, measured_value=1_500_000)
    yesterday = (TODAY - timedelta(days=1)).isoformat() + "T05:00:00+00:00"
    db.execute("UPDATE claims SET measured_at = :m WHERE id = :id", {"m": yesterday, "id": c["id"]})
    body = client.post(f"/api/admin/claims/{c['id']}/second-reading", json={"measured_value": 1_010_000}, headers=auth).json()
    assert body["approved"] is False and "didn't agree" in body["hold_reason"]
    assert public_slugs(client) == []


def test_second_reading_only_for_auto_claims(client, auth):
    body = client.post("/api/admin/claims", json=auto_claim(origin="manual"), headers=auth).json()
    resp = client.post(f"/api/admin/claims/{body['id']}/second-reading", json={"measured_value": 1}, headers=auth)
    assert resp.status_code == 409


def test_edit_unpublishes_and_clears_second_reading(client, auth):
    c = create(client, auth)
    body = client.patch(f"/api/admin/claims/{c['id']}", json={"measured_value": 1_000_500}, headers=auth).json()
    assert body["approved"] is False and body["auto_published"] is False and body["confirm_value"] is None
    assert public_slugs(client) == []
    # admin can ask for the automatic check again
    again = client.post(f"/api/admin/claims/{c['id']}/auto-check", json={}, headers=auth).json()
    assert again["approved"] is True


def test_new_admin_routes_need_token(client):
    for method, path in (("POST", "/api/admin/claims/1/second-reading"), ("POST", "/api/admin/claims/1/auto-check"),
                         ("POST", "/api/admin/claims/1/unhide"), ("GET", "/api/admin/corrections"),
                         ("POST", "/api/admin/corrections/1/close")):
        assert client.request(method, path, json={}).status_code == 401


def test_public_config_tells_the_rules(client):
    cfg = client.get("/api/config").json()
    assert cfg["auto_publish"] is True and cfg["auto_max_gap_pct"] == 200.0
    assert cfg["verdict_labels"]["does_not_match"] == "Data doesn't match the claim"


# -- correction requests ------------------------------------------------------------

def request_body(slug, **kw):
    data = {"slug": slug, "kind": "correction", "relation": "project", "name": "Ana Example",
            "email": "ana@example.com", "message": "The supply figure is out of date, see our latest report."}
    data.update(kw)
    return data


def test_takedown_hides_the_page_at_once(client, auth):
    c = create(client, auth)
    resp = client.post("/api/corrections", json=request_body(c["slug"], kind="takedown"))
    assert resp.status_code == 202 and resp.json() == {"ok": True, "hidden": True}
    assert public_slugs(client) == []
    assert client.get(f"/api/claims/{c['slug']}").status_code == 404
    reqs = client.get("/api/admin/corrections", headers=auth).json()["items"]
    assert len(reqs) == 1 and reqs[0]["email"] == "ana@example.com" and reqs[0]["hidden"] is True
    # show again after checking: page is back, request closed
    client.post(f"/api/admin/claims/{c['id']}/unhide", json={}, headers=auth)
    assert public_slugs(client) == [c["slug"]]
    assert client.get("/api/admin/corrections", headers=auth).json()["items"] == []
    closed = client.get("/api/admin/corrections?status=closed", headers=auth).json()["items"]
    assert len(closed) == 1
    assert client.get("/api/admin/corrections?status=bad", headers=auth).status_code == 400


def test_correction_also_hides(client, auth):
    c = create(client, auth)
    assert client.post("/api/corrections", json=request_body(c["slug"])).json()["hidden"] is True
    assert public_slugs(client) == []


def test_reply_does_not_hide(client, auth):
    c = create(client, auth)
    body = client.post("/api/corrections", json=request_body(c["slug"], kind="reply")).json()
    assert body["hidden"] is False
    assert public_slugs(client) == [c["slug"]]
    (req,) = client.get("/api/admin/corrections", headers=auth).json()["items"]
    assert client.post(f"/api/admin/corrections/{req['id']}/close", json={}, headers=auth).status_code == 200
    assert client.post("/api/admin/corrections/9999/close", json={}, headers=auth).status_code == 404


def test_requests_are_never_public(client, auth):
    c = create(client, auth)
    client.post("/api/corrections", json=request_body(c["slug"], kind="reply"))
    assert "ana@example.com" not in client.get("/api/claims").text
    assert "ana@example.com" not in client.get(f"/api/claims/{c['slug']}").text


def test_bot_trap_stores_nothing(client, auth):
    c = create(client, auth)
    resp = client.post("/api/corrections", json=request_body(c["slug"], kind="takedown", website="https://spam.example"))
    assert resp.status_code == 202
    assert public_slugs(client) == [c["slug"]]
    assert client.get("/api/admin/corrections", headers=auth).json()["items"] == []


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"}, {"email": "a@b"}, {"message": "short"}, {"kind": "delete"},
        {"relation": "owner"}, {"name": ""}, {"name": "two\nlines"}, {"message": "bell\x07 character here"},
        {"slug": "Bad Slug"}, {"extra": "field"},
    ],
)
def test_bad_requests_rejected(client, auth, change):
    c = create(client, auth)
    body = {**request_body(c["slug"]), **change}
    assert client.post("/api/corrections", json=body).status_code == 422
    assert public_slugs(client) == [c["slug"]]


def test_request_for_unknown_or_private_page(client, auth):
    assert client.post("/api/corrections", json=request_body("no-such-page")).status_code == 404
    held = create(client, auth, slug="held-one", evidence_links=["https://example.com/post"])
    assert client.post("/api/corrections", json=request_body(held["slug"])).status_code == 404


def test_request_needs_json(client):
    resp = client.post("/api/corrections", content=b"slug=x", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert resp.status_code == 400


def test_requests_are_rate_limited(auth):
    s = make_settings(correction_rate_per_hour=2)
    client = TestClient(create_app(s, make_db(s), limiter=RateLimiter()), base_url="https://testserver")
    c = create(client, auth)
    codes = [client.post("/api/corrections", json=request_body(c["slug"], kind="reply")).status_code for _ in range(3)]
    assert codes == [202, 202, 429]


def test_public_pages_update_an_old_database_by_themselves():
    """Right after a deploy the new columns may be missing; the first public read adds them."""
    import os
    import tempfile
    from backend.db import Database

    path = os.path.join(tempfile.mkdtemp(), "old.db")
    old = Database(f"sqlite:///{path}")
    with old.connect() as conn:
        conn.execute(
            "CREATE TABLE claims (id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT, approved BOOLEAN, claim_date TEXT)"
        )
    s = make_settings(database_url=f"sqlite:///{path}")
    client = TestClient(create_app(s, Database(s.database_url), limiter=RateLimiter()), base_url="https://testserver")
    resp = client.get("/api/claims")
    assert resp.status_code == 200 and resp.json()["items"] == []
    cols = {r[1] for r in sqlite3_columns(path)}
    assert {"hidden", "auto_published", "hold_reason", "confirm_value"} <= cols


def sqlite3_columns(path):
    import sqlite3
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA table_info(claims)").fetchall()
    finally:
        conn.close()


def page_body(page, kind="correction"):
    body = request_body("unused", kind=kind)
    body.pop("slug")
    body["page"] = page
    return body


@pytest.mark.parametrize("kind", ["correction", "takedown", "reply"])
def test_request_about_any_page_lands_in_admin(client, auth, kind):
    page = "#/token/ethereum/0x" + "1" * 40
    r = client.post("/api/corrections", json=page_body(page, kind))
    assert r.status_code == 202 and r.json()["hidden"] is False
    (req,) = client.get("/api/admin/corrections", headers=auth).json()["items"]
    assert req["page"] == page and req["claim_id"] is None and req["kind"] == kind
    assert client.post(f"/api/admin/corrections/{req['id']}/close", json={}, headers=auth).status_code == 200
    assert client.get("/api/admin/corrections", headers=auth).json()["items"] == []


def test_request_without_page_goes_to_the_site(client, auth):
    body = page_body("")
    assert client.post("/api/corrections", json=body).status_code == 202
    (req,) = client.get("/api/admin/corrections", headers=auth).json()["items"]
    assert req["page"] == "#/"


@pytest.mark.parametrize("page", ["https://evil.example", "#/<script>", "javascript:alert(1)", "#/" + "a" * 200])
def test_request_page_must_be_a_site_page(client, page):
    assert client.post("/api/corrections", json=page_body(page)).status_code == 422


def test_result_request_records_its_page(client, auth):
    c = create(client, auth)
    client.post("/api/corrections", json=request_body(c["slug"], kind="reply"))
    (req,) = client.get("/api/admin/corrections", headers=auth).json()["items"]
    assert req["page"] == f"#/claim/{c['slug']}"
