"""The daily supply check. All network calls are faked."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from backend.config import Settings
from backend.finder import autolist, supply
from backend.finder.runner import AdminApi, run
from backend.measure import evm
from backend.measure.dispatch import Readers
from backend.models import ClaimCreate
from backend.wording import find_blocked_words
from tests.conftest import ADMIN_TOKEN
from tests.test_runner import opener_for

TOKEN = "0x" + "5" * 40
OTHER = "0x" + "6" * 40
TOP_URL = "https://lists.example/api/v3/coins/markets?vs_currency=usd&per_page=250"
SECOND = "https://second.example/v1/tickers"
TODAY = date(2026, 12, 28)

TOP = [
    {"id": "example-labs", "symbol": "exm", "name": "Example Labs", "total_supply": 1_200_000_000, "max_supply": 1_000_000_000},
    {"id": "steady", "symbol": "std", "name": "Steady", "total_supply": 500_000_000, "max_supply": None},
    {"id": "spread", "symbol": "spr", "name": "Spread", "total_supply": 10, "max_supply": 10},
]
SECOND_ROWS = [
    {"id": "exm-example-labs", "symbol": "EXM", "name": "Example Labs", "total_supply": 1_200_000_000, "max_supply": 1_000_000_000},
    {"id": "std-steady", "symbol": "STD", "name": "Steady", "total_supply": 502_000_000, "max_supply": 0},
]
PLATFORMS = [
    {"id": "example-labs", "symbol": "exm", "name": "Example Labs", "platforms": {"ethereum": TOKEN}},
    {"id": "steady", "symbol": "std", "name": "Steady", "platforms": {"ethereum": OTHER}},
    {"id": "spread", "symbol": "spr", "name": "Spread", "platforms": {"ethereum": TOKEN, "base": TOKEN}},
]


def abi_string(text):
    data = text.encode()
    return "0x" + (32).to_bytes(32, "big").hex() + len(data).to_bytes(32, "big").hex() + data.hex().ljust(64, "0")


def make_rpc(supplies, symbols=None):
    symbols = symbols or {TOKEN: "EXM", OTHER: "STD"}

    def rpc(url, payload, timeout):
        call = payload["params"][0]
        to, data = call["to"], call["data"]
        if data.startswith(evm.SEL_SYMBOL):
            return {"result": abi_string(symbols[to])}
        if data.startswith(evm.SEL_TOTAL_SUPPLY):
            return {"result": hex(int(supplies[to] * 10**18))}
        if data.startswith(evm.SEL_DECIMALS):
            return {"result": hex(18)}
        return {"error": {}}
    return rpc


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://chain-record.example/token/{address}")


def settings():
    return Settings(database_url="sqlite:///:memory:", admin_token="")


def projects():
    return autolist.build_projects([r["id"] for r in TOP], PLATFORMS, 250)


def run_check(rpc, second=SECOND_ROWS):
    return supply.check(TOP, second, projects(), settings(), Readers(rpc=rpc), TODAY, [TOP_URL], SECOND)


def test_supply_above_listed_maximum_is_a_gap(env):
    # contract holds 1.5B, both listings say the maximum is 1B and the total is 1.2B
    payloads, findings, skipped = run_check(make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}))
    kinds = {(p["project_name"], p["metric_label"]): p for p in payloads}
    assert set(kinds) == {("Example Labs", "Maximum supply as listed"), ("Example Labs", "Total supply as listed")}
    p = kinds[("Example Labs", "Maximum supply as listed")]
    assert p["claimed_value"] == 1_000_000_000 and p["measured_value"] == 1_500_000_000 and p["claim_bound"] == "at_most"
    assert p["source_url"] == "https://lists.example/api/v3/coins/example-labs"
    assert p["evidence_links"] == [
        "https://lists.example/api/v3/coins/example-labs",
        "https://second.example/v1/tickers/exm-example-labs",
        f"https://chain-record.example/token/{TOKEN}",
    ]
    assert p["confidence"] == "high" and p["origin"] == "auto"
    for payload in payloads:
        ClaimCreate.model_validate(payload)
        for field in ("claim_quote", "method", "verdict_summary", "metric_label"):
            assert find_blocked_words(payload[field]) == []
    # Steady matched (501M vs 500M/502M), so it is compared but not saved
    assert any(f.name == "Steady" and f.verdict == "matches" for f in findings)
    assert skipped == {"not a single-chain token": 1}


def test_supply_at_or_under_maximum_is_not_saved(env):
    # 990M is under the maximum, but 17.5% under the listed total
    payloads, findings, _ = run_check(make_rpc({TOKEN: 990_000_000, OTHER: 501_000_000}))
    assert [p["metric_label"] for p in payloads] == ["Total supply as listed"]
    assert any(f.kind == "max_supply" and f.verdict == "matches" for f in findings)
    payloads, findings, _ = run_check(make_rpc({TOKEN: 1_190_000_000, OTHER: 501_000_000}))
    assert [p["metric_label"] for p in payloads] == ["Maximum supply as listed"]  # total within 10% matches


def test_listings_must_agree(env):
    second = [dict(SECOND_ROWS[0], max_supply=2_000_000_000, total_supply=900_000_000), SECOND_ROWS[1]]
    payloads, findings, skipped = run_check(make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}), second)
    assert not any(p["project_name"] == "Example Labs" for p in payloads)
    assert skipped["listings don't agree or give no supply"] == 1


def test_missing_from_second_listing_is_skipped(env):
    payloads, _, skipped = run_check(make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}), [SECOND_ROWS[1]])
    assert payloads == [] and skipped["not in the second listing"] == 1


def test_contract_that_isnt_the_token_is_skipped(env):
    rpc = make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}, symbols={TOKEN: "FAKE", OTHER: "STD"})
    payloads, _, skipped = run_check(rpc)
    assert payloads == [] and skipped["contract check failed"] == 1


def test_no_explorer_link_means_lower_confidence(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.delenv("EXPLORER_URL_ETHEREUM", raising=False)
    payloads, _, _ = run_check(make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}))
    assert payloads and all(p["confidence"] == "medium" for p in payloads)


def test_no_endpoint_skips(monkeypatch):
    monkeypatch.delenv("RPC_URL_ETHEREUM", raising=False)
    payloads, _, skipped = run_check(make_rpc({TOKEN: 1, OTHER: 1}))
    assert payloads == [] and skipped["no endpoint for this chain"] == 2


def test_helpers():
    assert supply.agree(100, 100.5) == 100 and supply.agree(100, 110) is None and supply.agree(None, 1) is None
    assert supply.coin_link(["https://x.example/api/v3/coins/markets?a=1"], "abc") == "https://x.example/api/v3/coins/abc"
    assert supply.coin_link(["https://x.example/other"], "abc") is None
    assert supply.parse_listings({"bad": 1}) == []
    dup = [{"id": "a", "symbol": "X", "name": "X"}, {"id": "b", "symbol": "x", "name": "X"}]
    assert supply.index_second(dup) == {}


def test_daily_run_finds_gap_and_publishes_after_second_reading(client, auth, tmp_path, env, monkeypatch):
    import backend.repository as repo_module
    empty = tmp_path / "w.json"
    empty.write_text('{"projects": []}')
    lists = {
        TOP_URL: json.dumps(TOP).encode(),
        "https://lists.example/platforms": json.dumps(PLATFORMS).encode(),
        SECOND: json.dumps(SECOND_ROWS).encode(),
    }
    readers = Readers(rpc=make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}), http=lambda u, t, m: lists[u])
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    now = datetime(2026, 12, 28, 6, tzinfo=timezone.utc)
    common = dict(api=api, readers=readers, feeds=[], token_lists=[], watchlist_path=empty,
                  top_coin_urls=[TOP_URL], platforms_url="https://lists.example/platforms", supply_url=SECOND)

    monkeypatch.setattr(repo_module, "now_iso", lambda: "2026-12-28T06:00:00+00:00")
    first = run(now=now, **common)
    assert first.errors == [] and first.supply_checked == 3 and first.supply_gaps == 2
    assert first.held == 2 and first.auto_published == 0  # gaps wait for a second reading
    assert client.get("/api/claims").json()["items"] == []

    monkeypatch.setattr(repo_module, "now_iso", lambda: "2026-12-29T06:00:00+00:00")
    second = run(now=now + timedelta(days=1), **common)
    assert second.errors == [] and second.second_readings == 2 and second.confirmed == 2
    assert second.already_known == 2  # the same gaps are not filed twice
    items = client.get("/api/claims").json()["items"]
    assert {i["metric_label"] for i in items} == {"Maximum supply as listed", "Total supply as listed"}
    text = "\n".join(second.lines())
    for secret in ("Example", "EXM", "lists.example", "1,500"):
        assert secret not in text


def burn_rpc(total, burned):
    base = make_rpc({TOKEN: total, OTHER: 501_000_000})

    def rpc(url, payload, timeout):
        data = payload["params"][0]["data"]
        if data.startswith(evm.SEL_BALANCE_OF):
            holder = "0x" + data[-40:]
            return {"result": hex(int(burned * 10**18))} if holder.endswith("dead") else {"result": hex(0)}
        return base(url, payload, timeout)
    return rpc


def test_burned_tokens_are_left_out_and_never_saved_as_a_gap(env):
    # contract counts 1.5B, of which 300M sit at the burn address: 1.2B matches the listed total
    payloads, findings, skipped = run_check(burn_rpc(1_500_000_000, 300_000_000))
    total = next(f for f in findings if f.name == "Example Labs" and f.kind == "total_supply")
    assert total.onchain == 1_200_000_000 and total.verdict == "matches"
    # the maximum is still exceeded, but with that much at a burn address the sources count differently
    assert payloads == []
    assert skipped["tokens at burn addresses, counted differently by the sources"] == 1


def test_old_copy_of_a_token_is_skipped(env):
    # a contract holding a tiny share of the listed supply is an old or bridged copy, not the token
    payloads, findings, skipped = run_check(make_rpc({TOKEN: 400_000, OTHER: 501_000_000}))
    assert payloads == [] and not any(f.name == "Example Labs" for f in findings)
    assert skipped["contract supply far below the listing, likely another copy of the token"] == 1
