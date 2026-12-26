from starlette.testclient import TestClient

from backend.app import create_app
from backend.security import RateLimiter, token_matches
from tests.conftest import make_db, make_settings


def test_security_headers_on_api(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert "max-age" in r.headers["strict-transport-security"]
    assert r.headers["referrer-policy"] == "no-referrer"


def test_cors_only_for_allowed_origin(client):
    ok = client.get("/api/claims", headers={"Origin": "https://allowed.example"})
    assert ok.headers.get("access-control-allow-origin") == "https://allowed.example"
    bad = client.get("/api/claims", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_cors_never_on_admin(client, auth):
    r = client.get("/api/admin/claims", headers={**auth, "Origin": "https://allowed.example"})
    assert "access-control-allow-origin" not in r.headers


def test_preflight(client):
    ok = client.options("/api/claims", headers={"Origin": "https://allowed.example", "Access-Control-Request-Method": "GET"})
    assert ok.status_code == 204
    bad = client.options("/api/claims", headers={"Origin": "https://evil.example"})
    assert bad.status_code == 403


def test_public_rate_limit():
    s = make_settings(public_rate_per_minute=3)
    c = TestClient(create_app(s, make_db(s), limiter=RateLimiter()))
    codes = [c.get("/api/health").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_failed_login_lockout():
    s = make_settings(failed_auth_limit=3)
    c = TestClient(create_app(s, make_db(s), limiter=RateLimiter()))
    bad = {"Authorization": "Bearer nope"}
    assert [c.get("/api/admin/claims", headers=bad).status_code for _ in range(3)] == [401, 401, 401]
    # now even the right token is refused for this address until the lockout ends
    good = {"Authorization": f"Bearer {s.admin_token}"}
    assert c.get("/api/admin/claims", headers=good).status_code == 429


def test_proxy_headers_ignored_unless_trusted():
    s = make_settings(public_rate_per_minute=2)
    c = TestClient(create_app(s, make_db(s), limiter=RateLimiter()))
    # Changing X-Forwarded-For must not reset the limit when TRUST_PROXY is off.
    codes = [c.get("/api/health", headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(4)]
    assert codes[-1] == 429


def test_trusted_proxy_uses_real_ip():
    s = make_settings(public_rate_per_minute=1, trust_proxy=True)
    c = TestClient(create_app(s, make_db(s), limiter=RateLimiter()))
    assert c.get("/api/health", headers={"X-Real-IP": "1.1.1.1"}).status_code == 200
    assert c.get("/api/health", headers={"X-Real-IP": "2.2.2.2"}).status_code == 200
    assert c.get("/api/health", headers={"X-Real-IP": "1.1.1.1"}).status_code == 429


def test_token_compare():
    assert token_matches("a" * 40, "a" * 40)
    assert not token_matches("a" * 40, "b" * 40)
    assert not token_matches("", "")


def test_rate_limiter_window():
    rl = RateLimiter()
    assert rl.allow("k", 1, 60, now=0)
    assert not rl.allow("k", 1, 60, now=30)
    assert rl.allow("k", 1, 60, now=61)


def test_errors_do_not_leak_details(client, auth, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(client.app.state.repo, "list_public", boom)
    c = TestClient(client.app, raise_server_exceptions=False)
    r = c.get("/api/claims")
    assert r.status_code == 500
    assert "secret" not in r.text
