"""A whole finder run against the real app, with feeds and chains faked."""

import io
import json
import urllib.error
from datetime import datetime, timezone

import pytest

from backend.finder.runner import AdminApi, ApiError, run
from backend.measure import evm
from backend.measure.dispatch import Readers
from tests.conftest import ADMIN_TOKEN

NOW = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
TOKEN = "0x" + "1" * 40

FEED = f"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Example Labs update</title><link>https://news.example/exm</link>
<description>Example Labs said its total supply is 1,000,000 EXM. A trader moved funds.</description>
<pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Other news</title><link>https://news.example/zzz</link>
<description>Total supply of 5 million ZZZ, the team said.</description>
<pubDate>Sat, 26 Dec 2026 11:00:00 GMT</pubDate></item>
</channel></rss>""".encode()


class Resp:
    def __init__(self, status, body):
        self.status, self._body = status, body

    def read(self, n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(client):
    def opener(req, timeout):
        path = req.full_url.replace("https://site.example", "")
        headers = dict(req.header_items())
        resp = client.request(req.get_method(), path, content=req.data, headers=headers)
        if resp.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, resp.status_code, "err", {}, io.BytesIO(resp.content))
        return Resp(resp.status_code, resp.content)
    return opener


def rpc(url, payload, timeout):
    data = payload["params"][0]["data"]
    if data.startswith(evm.SEL_TOTAL_SUPPLY):
        return {"result": hex(1_020_000 * 10**18)}
    if data.startswith(evm.SEL_DECIMALS):
        return {"result": hex(18)}
    return {"error": {}}


@pytest.fixture
def watchlist(tmp_path):
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"projects": [{"name": "Example Labs", "symbol": "EXM", "chain": "ethereum", "token": TOKEN}]}))
    return p


def do_run(api, watchlist, settings):
    return run(
        settings=settings, api=api, readers=Readers(rpc=rpc, http=lambda url, t, m: FEED),
        feeds=["https://feeds.example/rss"], token_lists=[], watchlist_path=watchlist, now=NOW,
    )


def test_full_run_queues_without_publishing(client, auth, watchlist, settings, monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    report = do_run(api, watchlist, settings)
    assert report.errors == []
    assert (report.items, report.candidates, report.stored) == (2, 2, 1)
    assert report.skipped["project or token not clear"] == 1
    items = client.get("/api/admin/claims", headers=auth).json()["items"]
    assert len(items) == 1
    c = items[0]
    assert c["origin"] == "auto" and c["verdict"] == "matches" and c["approved"] is False
    assert c["reply_status"] == "not_contacted" and c["measured_value"] == 1_020_000
    assert client.get("/api/claims").json()["items"] == []

    # a second run finds the same story and adds nothing
    again = do_run(api, watchlist, settings)
    assert again.stored == 0 and again.already_known == 1

    # report lines are counts only: no project names, numbers from the claim, or links
    text = "\n".join(again.lines())
    for secret in ("Example", "EXM", "news.example", "1,000,000"):
        assert secret not in text


def test_dry_run_needs_no_site(watchlist, settings, monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    report = do_run(None, watchlist, settings)
    assert report.stored == 1 and report.drafts[0]["project_name"] == "Example Labs"


def test_run_stops_when_site_refuses(client, watchlist, settings):
    api = AdminApi("https://site.example", "x" * 40, pause=0, opener=opener_for(client))
    report = do_run(api, watchlist, settings)
    assert report.errors and report.stored == 0


def test_admin_api_rules():
    with pytest.raises(ApiError):
        AdminApi("http://site.example", ADMIN_TOKEN)
    with pytest.raises(ApiError):
        AdminApi("https://site.example", "short")
    AdminApi("http://127.0.0.1:8000", ADMIN_TOKEN)


def test_script_never_prints_drafts_on_github(monkeypatch, capsys):
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "auto_run.py")
    monkeypatch.syspath_prepend(os.path.dirname(path))
    spec = importlib.util.spec_from_file_location("auto_run", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("CLAIM_FEEDS", "")
    monkeypatch.setattr(mod, "run", lambda api=None: type("R", (), {
        "lines": lambda self: ["counts"], "drafts": [{"project_name": "Hidden"}], "errors": []})())
    assert mod.main(["--dry-run", "--show"]) == 0
    out = capsys.readouterr().out
    assert "Hidden" not in out and "counts" in out
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    assert mod.main([]) == 2


def rpc_supply(amount):
    def call(url, payload, timeout):
        data = payload["params"][0]["data"]
        if data.startswith(evm.SEL_TOTAL_SUPPLY):
            return {"result": hex(amount * 10**18)}
        if data.startswith(evm.SEL_DECIMALS):
            return {"result": hex(18)}
        return {"error": {}}
    return call


def run_at(api, watchlist, settings, now, rpc_fn):
    return run(
        settings=settings, api=api, readers=Readers(rpc=rpc_fn, http=lambda url, t, m: FEED),
        feeds=["https://feeds.example/rss"], token_lists=[], watchlist_path=watchlist, now=now,
    )


def clock(monkeypatch, stamp):
    import backend.repository as repo_module
    monkeypatch.setattr(repo_module, "now_iso", lambda: stamp)


def test_clear_match_publishes_itself(client, auth, watchlist, settings, monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://chain-record.example/token/{address}")
    clock(monkeypatch, "2026-12-27T06:00:00+00:00")
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    report = run_at(api, watchlist, settings, NOW, rpc_supply(1_020_000))
    assert report.errors == [] and report.auto_published == 1 and report.held == 0
    (item,) = client.get("/api/claims").json()["items"]
    assert item["auto_published"] is True
    assert item["evidence_links"] == ["https://news.example/exm", f"https://chain-record.example/token/{TOKEN}"]
    text = "\n".join(report.lines())
    for secret in ("Example", "EXM", "news.example", "chain-record"):
        assert secret not in text


def test_off_result_waits_for_a_second_reading(client, auth, watchlist, settings, monkeypatch):
    from datetime import timedelta
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://chain-record.example/token/{address}")
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))

    clock(monkeypatch, "2026-12-27T06:00:00+00:00")
    first = run_at(api, watchlist, settings, NOW, rpc_supply(1_500_000))
    assert first.held == 1 and first.auto_published == 0 and first.second_readings == 0
    assert client.get("/api/claims").json()["items"] == []

    # same day again: no second reading yet
    same_day = run_at(api, watchlist, settings, NOW, rpc_supply(1_500_000))
    assert same_day.second_readings == 0

    # next day, the reading agrees, so it goes public
    clock(monkeypatch, "2026-12-28T06:00:00+00:00")
    second = run_at(api, watchlist, settings, NOW + timedelta(days=1), rpc_supply(1_480_000))
    assert second.errors == [] and second.second_readings == 1 and second.confirmed == 1
    (item,) = client.get("/api/claims").json()["items"]
    assert item["verdict"] == "does_not_match" and item["confirm_value"] == 1_480_000


def test_disagreeing_second_reading_keeps_it_private(client, auth, watchlist, settings, monkeypatch):
    from datetime import timedelta
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://chain-record.example/token/{address}")
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    clock(monkeypatch, "2026-12-27T06:00:00+00:00")
    run_at(api, watchlist, settings, NOW, rpc_supply(1_500_000))
    clock(monkeypatch, "2026-12-28T06:00:00+00:00")
    second = run_at(api, watchlist, settings, NOW + timedelta(days=1), rpc_supply(1_010_000))
    assert second.second_readings == 1 and second.confirmed == 0
    assert client.get("/api/claims").json()["items"] == []
    (c,) = client.get("/api/admin/claims", headers=auth).json()["items"]
    assert "didn't agree" in c["hold_reason"]
    # a third run doesn't read it again
    clock(monkeypatch, "2026-12-29T06:00:00+00:00")
    third = run_at(api, watchlist, settings, NOW + timedelta(days=2), rpc_supply(1_500_000))
    assert third.second_readings == 0


def test_open_requests_are_counted(client, auth, watchlist, settings, monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://chain-record.example/token/{address}")
    clock(monkeypatch, "2026-12-27T06:00:00+00:00")
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    run_at(api, watchlist, settings, NOW, rpc_supply(1_020_000))
    (item,) = client.get("/api/claims").json()["items"]
    client.post("/api/corrections", json={
        "slug": item["slug"], "kind": "takedown", "relation": "project", "name": "Ana",
        "email": "ana@example.com", "message": "Please remove this page for now."})
    report = run_at(api, watchlist, settings, NOW, rpc_supply(1_020_000))
    assert report.requests_open == 1


def test_self_filling_watchlist_publishes_with_no_hand_entries(client, auth, tmp_path, settings, monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://chain-record.example/token/{address}")
    clock(monkeypatch, "2026-12-27T06:00:00+00:00")
    empty = tmp_path / "empty.json"
    empty.write_text('{"projects": []}')
    top = json.dumps([{"id": "example-labs"}]).encode()
    platforms = json.dumps([{"id": "example-labs", "symbol": "exm", "name": "Example Labs",
                             "platforms": {"ethereum": TOKEN}}]).encode()

    def http(url, timeout, max_bytes):
        return {"https://lists.example/top": top, "https://lists.example/platforms": platforms}.get(url, FEED)

    def rpc_with_symbol(url, payload, timeout):
        data = payload["params"][0]["data"]
        if data.startswith(evm.SEL_SYMBOL):
            word = b"EXM".hex().ljust(64, "0")
            return {"result": "0x" + (32).to_bytes(32, "big").hex() + (3).to_bytes(32, "big").hex() + word}
        return rpc_supply(1_020_000)(url, payload, timeout)

    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    report = run(
        settings=settings, api=api, readers=Readers(rpc=rpc_with_symbol, http=http),
        feeds=["https://feeds.example/rss"], token_lists=[], watchlist_path=empty, now=NOW,
        top_coin_urls=["https://lists.example/top"], platforms_url="https://lists.example/platforms",
    )
    assert report.errors == [] and report.listed_projects == 1 and report.auto_published == 1
    (item,) = client.get("/api/claims").json()["items"]
    assert item["token_address"] == TOKEN and item["confidence"] == "high"
