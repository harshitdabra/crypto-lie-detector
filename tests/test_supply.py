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
        if payload["method"] == "eth_getCode":
            return {"result": "0x60806340c10f1900"}  # a mint function
        if payload["method"] == "eth_getStorageAt":
            return {"result": "0x" + "0" * 64}
        if payload["method"] != "eth_call":
            return {"error": {}}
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
    assert set(kinds) == {("Example Labs", "Maximum supply as listed")}  # total gaps are counted, not saved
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
    assert skipped == {"not on a supported chain": 1, "total supply differs from the listing (not saved)": 1}


def test_supply_at_or_under_maximum_is_not_saved(env):
    # 990M is under the maximum, but 17.5% under the listed total
    payloads, findings, _ = run_check(make_rpc({TOKEN: 990_000_000, OTHER: 501_000_000}))
    assert payloads == []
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
    assert first.errors == [] and first.supply_checked == 3 and first.supply_gaps == 1
    assert first.held == 1 and first.auto_published == 0  # gaps wait for a second reading
    assert client.get("/api/claims").json()["items"] == []
    watch = client.get("/api/watch").json()["items"]
    assert first.watched == len(watch) >= 2 and all(w["can_mint"] for w in watch)
    summary = client.get("/api/summary").json()
    assert summary["day"] == "2026-12-28" and summary["counts"]["supply_compared"] == 3
    assert summary["counts"]["can_mint"] == len(watch)

    monkeypatch.setattr(repo_module, "now_iso", lambda: "2026-12-29T06:00:00+00:00")
    second = run(now=now + timedelta(days=1), **common)
    assert second.errors == [] and second.second_readings == 1 and second.confirmed == 1
    assert second.already_known == 1  # the same gap is not filed twice
    items = client.get("/api/claims").json()["items"]
    assert {i["metric_label"] for i in items} == {"Maximum supply as listed"}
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


def test_burned_tokens_are_left_out_of_the_total_but_not_the_maximum(env):
    # contract counts 1.5B, of which 300M sit at the burn address: 1.2B matches the listed total
    payloads, findings, skipped = run_check(burn_rpc(1_500_000_000, 300_000_000))
    total = next(f for f in findings if f.name == "Example Labs" and f.kind == "total_supply")
    assert total.onchain == 1_200_000_000 and total.verdict == "matches"
    # burns never raise a total supply, so 1.5B created against a 1B maximum is still a gap
    assert [p["metric_label"] for p in payloads] == ["Maximum supply as listed"]
    assert payloads[0]["measured_value"] == 1_500_000_000


def test_old_copy_of_a_token_is_skipped(env):
    # a contract holding a tiny share of the listed supply is an old or bridged copy, not the token
    payloads, findings, skipped = run_check(make_rpc({TOKEN: 400_000, OTHER: 501_000_000}))
    assert payloads == [] and not any(f.name == "Example Labs" for f in findings)
    assert skipped["contract supply far below the listing, likely another copy of the token"] == 1


def test_expand_pages():
    one = ["https://x.example/coins/markets?vs_currency=usd&per_page=250&page=1"]
    pages = supply.expand_pages(one, 1000)
    assert len(pages) == 4 and pages[3].endswith("per_page=250&page=4")
    assert supply.expand_pages(one, 100) == one
    assert supply.expand_pages(["https://x.example/a?page=10&per_page=250"], 1000) == ["https://x.example/a?page=10&per_page=250"]
    two = ["https://x.example/a?page=1&per_page=250", "https://x.example/a?page=2&per_page=250"]
    assert supply.expand_pages(two, 1000) == two


def test_board_rows_only_list_matches(env):
    _, findings, _ = run_check(make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}))
    rows = supply.board_rows(findings, TODAY)
    assert [r["symbol"] for r in rows] == ["STD"]  # Example Labs has a gap, so it stays off the board
    row = rows[0]
    assert row["status"] == "matches_total" and row["listed_max"] is None and row["contract_supply"] == 501_000_000
    assert row["links"][0] == "https://lists.example/api/v3/coins/steady"


def board_row(**kw):
    row = {"symbol": "ONDO", "name": "Ondo", "chain": "ethereum", "token_address": TOKEN,
           "listed_max": 10_000_000_000, "listed_total": 10_000_000_000, "contract_supply": 10_000_000_000,
           "status": "within_max", "links": ["https://a.example/coins/ondo"], "checked_on": "2026-12-28"}
    row.update(kw)
    return row


def test_board_api(client, auth):
    assert client.get("/api/supply").json() == {"items": [], "total": 0}
    assert client.post("/api/admin/supply", json={"replace": True, "rows": [board_row()]}).status_code == 401
    r = client.post("/api/admin/supply", json={"replace": True, "rows": [board_row()]}, headers=auth)
    assert r.status_code == 200 and r.json() == {"saved": 1}
    client.post("/api/admin/supply", json={"rows": [board_row(symbol="JTO", name="Jito")]}, headers=auth)
    assert [i["symbol"] for i in client.get("/api/supply").json()["items"]] == ["JTO", "ONDO"]
    # replace starts over
    client.post("/api/admin/supply", json={"replace": True, "rows": [board_row(name="Ondo Finance")]}, headers=auth)
    items = client.get("/api/supply").json()["items"]
    assert len(items) == 1 and items[0]["links"] == ["https://a.example/coins/ondo"]


@pytest.mark.parametrize("change", [
    {"links": ["http://a.example"]}, {"links": []}, {"token_address": "nope"}, {"status": "gap"},
    {"contract_supply": -1}, {"name": "<b>x</b>"}, {"checked_on": "yesterday"}, {"extra": 1},
])
def test_board_rejects_bad_rows(client, auth, change):
    resp = client.post("/api/admin/supply", json={"replace": True, "rows": [board_row(**change)]}, headers=auth)
    assert resp.status_code == 422


def test_board_upload_in_pieces(client, auth, env):
    from backend.finder.runner import RunReport, upload_board
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    rows = [board_row(symbol=f"T{i}", name=f"Token {i:03d}") for i in range(95)]
    report = RunReport()
    upload_board(api, rows, report, chunk=40)
    assert report.errors == [] and client.get("/api/supply").json()["total"] == 95
    upload_board(api, rows[:3], report)
    assert client.get("/api/supply").json()["total"] == 3


# -- several chains, free endpoints -----------------------------------------------------

BSC_TOKEN = "0x" + "7" * 40
MULTI_TOP = [{"id": "linked", "symbol": "lnk", "name": "Linked", "total_supply": 1_000_000_000, "max_supply": 1_000_000_000}]
MULTI_SECOND = [{"id": "lnk-linked", "symbol": "LNK", "name": "Linked", "total_supply": 1_000_000_000, "max_supply": 1_000_000_000}]
MULTI_PLATFORMS = [{"id": "linked", "symbol": "lnk", "name": "Linked", "platforms": {"ethereum": TOKEN, "binance-smart-chain": BSC_TOKEN}}]


def multi_rpc(eth_supply, bsc_supply):
    def rpc(url, payload, timeout):
        call = payload["params"][0]
        to, data = call["to"], call["data"]
        if data.startswith(evm.SEL_SYMBOL):
            return {"result": abi_string("LNK")}
        if data.startswith(evm.SEL_TOTAL_SUPPLY):
            return {"result": hex(int((eth_supply if to == TOKEN else bsc_supply) * 10**18))}
        if data.startswith(evm.SEL_DECIMALS):
            return {"result": hex(18)}
        return {"error": {}}
    return rpc


def run_multi(rpc):
    multi = autolist.multi_chain(["linked"], MULTI_PLATFORMS, 250)
    return supply.check(MULTI_TOP, MULTI_SECOND, [], settings(), Readers(rpc=rpc), TODAY, [TOP_URL], SECOND,
                        multi=multi, workers=4)


def test_multi_chain_coins_need_every_chain_supported():
    platforms = MULTI_PLATFORMS + [
        {"id": "odd", "platforms": {"ethereum": TOKEN, "some-other-chain": OTHER}},
        {"id": "one", "platforms": {"ethereum": TOKEN}},
        {"id": "bad", "platforms": {"ethereum": TOKEN, "base": "0x12"}},
    ]
    multi = autolist.multi_chain(["linked", "odd", "one", "bad"], platforms, 250)
    assert multi == {"linked": [("bsc", BSC_TOKEN), ("ethereum", TOKEN)]}


def test_multi_chain_sum_that_matches_goes_on_the_board(monkeypatch):
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "1")  # free endpoints and contract links built in
    payloads, findings, skipped = run_multi(multi_rpc(600_000_000, 395_000_000))
    assert payloads == [] and skipped == {}
    assert {f.verdict for f in findings} == {"matches"}
    rows = supply.board_rows(findings, TODAY)
    assert len(rows) == 1 and rows[0]["chain"] == "multi-chain" and rows[0]["contract_supply"] == 995_000_000
    assert [c["chain"] for c in rows[0]["contracts"]] == ["bsc", "ethereum"]
    assert all(c["link"].startswith("https://") for c in rows[0]["contracts"])
    assert rows[0]["links"] == [rows[0]["links"][0], rows[0]["links"][1]]  # no single contract link for several chains


def test_multi_chain_gap_is_never_saved(monkeypatch):
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "1")
    payloads, findings, skipped = run_multi(multi_rpc(1_000_000_000, 1_000_000_000))  # bridged copy counted twice
    assert payloads == []
    assert skipped["several chains, totals differ (bridged copies can count twice; not saved)"] == 2
    assert supply.board_rows(findings, TODAY) == []


def test_multi_chain_needs_endpoints_for_every_chain():
    payloads, findings, skipped = run_multi(multi_rpc(1, 1))  # public endpoints off in tests
    assert payloads == [] and findings == [] and skipped == {"no endpoint for one of its chains": 1}


def test_free_endpoints_and_fallback(monkeypatch):
    from backend.measure.dispatch import measure
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "1")
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://own.example")
    s = settings()
    urls = s.rpc_urls_for("ethereum")
    assert urls[0] == "https://own.example" and len(urls) == 3 and all(u.startswith("https://") for u in urls)
    assert len(s.rpc_urls_for("bsc")) == 2 and s.rpc_urls_for("nowhere") == []
    assert s.explorer_url_for("base", TOKEN).endswith(TOKEN)
    calls = []

    def flaky(url, payload, timeout):
        calls.append(url)
        if url == "https://own.example":
            return {"error": {"code": -32000}}
        return make_rpc({TOKEN: 42, OTHER: 1})(url, payload, timeout)

    assert measure({"metric": "erc20_total_supply", "chain": "ethereum", "token_address": TOKEN}, s, Readers(rpc=flaky)) == 42
    assert calls[0] == "https://own.example" and calls[1] != "https://own.example"
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "0")
    monkeypatch.delenv("RPC_URL_ETHEREUM")
    assert s.rpc_urls_for("ethereum") == [] and s.explorer_url_for("ethereum", TOKEN) is None


def test_board_accepts_multi_chain_rows(client, auth):
    good = board_row(chain="multi-chain", contracts=[
        {"chain": "ethereum", "address": TOKEN, "link": "https://eth.example/a"},
        {"chain": "bsc", "address": BSC_TOKEN, "link": ""}])
    assert client.post("/api/admin/supply", json={"replace": True, "rows": [good]}, headers=auth).status_code == 200
    (item,) = client.get("/api/supply").json()["items"]
    assert [c["chain"] for c in item["contracts"]] == ["ethereum", "bsc"]
    bad = board_row(chain="multi-chain", contracts=[{"chain": "ethereum", "address": TOKEN}])
    assert client.post("/api/admin/supply", json={"replace": True, "rows": [bad]}, headers=auth).status_code == 422
    wrong = board_row(chain="multi-chain", contracts=[
        {"chain": "solana", "address": TOKEN}, {"chain": "bsc", "address": BSC_TOKEN}])
    assert client.post("/api/admin/supply", json={"replace": True, "rows": [wrong]}, headers=auth).status_code == 422


def test_daily_run_reads_official_blog(client, auth, tmp_path, env, monkeypatch):
    from backend.net import FetchError
    monkeypatch.setenv("OFFICIAL_SOURCE_COINS", "1")
    monkeypatch.setenv("OFFICIAL_PAUSE_SECONDS", "0")
    empty = tmp_path / "w.json"
    empty.write_text('{"projects": []}')
    blog = ('<?xml version="1.0"?><rss><channel><item><title>Supply update</title>'
            '<link>https://examplelabs.example/blog/supply</link><pubDate>Sun, 27 Dec 2026 10:00:00 GMT</pubDate>'
            '<description>The Example Labs total supply is 1,500,000,000 EXM after the upgrade.</description>'
            '</item></channel></rss>').encode()
    pages = {
        TOP_URL: json.dumps(TOP).encode(),
        "https://lists.example/platforms": json.dumps(PLATFORMS).encode(),
        "https://examplelabs.example/feed": blog,
    }

    def http(url, timeout, max_bytes):
        if url.startswith("https://lists.example/api/v3/coins/example-labs?"):
            return json.dumps({"links": {"homepage": ["https://examplelabs.example"]}}).encode()
        if url in pages:
            return pages[url]
        raise FetchError("not here")

    readers = Readers(rpc=make_rpc({TOKEN: 1_500_000_000, OTHER: 501_000_000}), http=http)
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    report = run(api=api, readers=readers, feeds=[], token_lists=[], watchlist_path=empty, top_coin_urls=[TOP_URL],
                 platforms_url="https://lists.example/platforms", supply_url=None,
                 now=datetime(2026, 12, 28, 6, tzinfo=timezone.utc))
    assert report.errors == [] and report.official_sites == 1 and report.official_blogs == 1
    assert report.official_posts == 1 and report.stored == 1
    claims = client.get("/api/admin/claims", headers=auth).json()["items"]
    assert [c["source_url"] for c in claims] == ["https://examplelabs.example/blog/supply"]
