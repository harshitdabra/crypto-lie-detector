"""Market context on token rows and the daily run summary."""

import pytest

from backend.finder import supply
from tests.test_powers import watch_row
from tests.test_supply import board_row

TOP = [
    {"id": "ondo", "symbol": "ondo", "name": "Ondo", "market_cap_rank": 40, "current_price": 0.9,
     "market_cap": 2.8e9, "fully_diluted_valuation": 9e9, "circulating_supply": 3.1e9, "total_supply": 1e10,
     "max_supply": 1e10, "price_change_percentage_24h": -2.5},
    {"id": "odd", "symbol": "odd", "name": "Odd", "market_cap_rank": True, "current_price": "x",
     "price_change_percentage_24h": float("nan")},
    "junk",
]


def test_market_index_and_rows():
    idx = supply.market_index(TOP)
    m = idx[("ONDO", "ondo")]
    assert m == {"rank": 40, "price": 0.9, "market_cap": 2.8e9, "fdv": 9e9, "circulating": 3.1e9,
                 "total": 1e10, "max": 1e10, "change_24h": -2.5}
    assert idx[("ODD", "odd")] == {}
    rows = supply.with_market([{"symbol": "ONDO", "name": "Ondo"}, {"symbol": "X", "name": "X"}], idx)
    assert rows[0]["market"]["rank"] == 40 and "market" not in rows[1]


def test_rows_keep_market(client, auth):
    market = {"rank": 40, "market_cap": 2.8e9, "fdv": 9e9, "circulating": 3.1e9, "max": 1e10, "change_24h": -2.5}
    assert client.post("/api/admin/supply", json={"replace": True, "rows": [board_row(market=market)]},
                       headers=auth).status_code == 200
    assert client.get("/api/supply").json()["items"][0]["market"] == market
    client.post("/api/admin/watch", json={"replace": True, "rows": [watch_row(market=market), watch_row(symbol="B", name="B")]},
                headers=auth)
    items = client.get("/api/watch").json()["items"]
    assert items[0]["market"] == market and items[1]["market"] == {}


@pytest.mark.parametrize("market", [{"rank": 0}, {"price": -1}, {"change_24h": -101}, {"max": -5}, {"extra": 1}])
def test_bad_market_rejected(client, auth, market):
    r = client.post("/api/admin/supply", json={"replace": True, "rows": [board_row(market=market)]}, headers=auth)
    assert r.status_code == 422


def test_summary_api(client, auth):
    assert client.get("/api/summary").json() == {"day": None, "counts": {}}
    body = {"day": "2026-12-29", "counts": {"supply_compared": 300, "contracts_read": 90}}
    assert client.post("/api/admin/summary", json=body).status_code == 401
    assert client.post("/api/admin/summary", json=body, headers=auth).status_code == 200
    client.post("/api/admin/summary", json={"day": "2026-12-28", "counts": {"supply_compared": 1}}, headers=auth)
    client.post("/api/admin/summary", json={**body, "counts": {"supply_compared": 301}}, headers=auth)
    assert client.get("/api/summary").json() == {"day": "2026-12-29", "counts": {"supply_compared": 301}}


@pytest.mark.parametrize("body", [
    {"day": "today", "counts": {}}, {"day": "2026-12-29", "counts": {"secret_name": 1}},
    {"day": "2026-12-29", "counts": {"supply_compared": -1}},
])
def test_summary_rejects_bad_input(client, auth, body):
    assert client.post("/api/admin/summary", json=body, headers=auth).status_code == 422


def test_board_upload_stays_under_the_size_limit(client, auth):
    from backend.finder.runner import AdminApi, RunReport, upload_board
    from tests.conftest import ADMIN_TOKEN
    from tests.test_runner import opener_for
    market = {"rank": 40, "price": 0.9, "market_cap": 2.8e9, "fdv": 9e9, "circulating": 3.1e9, "total": 1e10,
              "max": 1e10, "change_24h": -2.5}
    long = "https://records.example/a-rather-long-path/for-a-coin/" + "x" * 150
    rows = [board_row(symbol=f"T{i}", name=f"Token {i:03d}", links=[long, long, long], market=market) for i in range(120)]
    report = RunReport()
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    upload_board(api, rows, report)
    assert report.errors == [] and client.get("/api/supply").json()["total"] == 120


def test_ran_today(monkeypatch):
    import importlib.util
    from datetime import datetime, timezone
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("ran_today", Path(__file__).parent.parent / "scripts" / "ran_today.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent / "scripts"))
    spec.loader.exec_module(mod)
    today = datetime.now(timezone.utc).date().isoformat()
    answers = {}
    monkeypatch.setattr(mod, "get_json", lambda url, t, m: answers["v"])
    monkeypatch.setenv("CLD_API_URL", "https://site.example")
    answers["v"] = {"day": today, "counts": {}}
    assert mod.main() == 0
    answers["v"] = {"day": "2020-01-01", "counts": {}}
    assert mod.main() == 1
    monkeypatch.setenv("CLD_API_URL", "")
    assert mod.main() == 1
