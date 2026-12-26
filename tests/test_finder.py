"""Registry, pipeline and full-run tests. All network calls are faked."""

import json
from datetime import date, datetime, timezone

import pytest

from backend.config import Settings
from backend.finder.extract import Candidate, extract
from backend.finder.feeds import FeedItem
from backend.finder.pipeline import build, claim_slug, fmt, summary_text
from backend.finder.registry import Registry, load_watchlist, parse_token_list
from backend.measure import evm
from backend.measure.dispatch import Readers
from backend.models import ClaimCreate
from backend.wording import find_blocked_words

TOKEN = "0x" + "1" * 40
TREASURY = "0x" + "2" * 40
BURN = "0x000000000000000000000000000000000000dead"
TODAY = date(2026, 12, 27)
ITEM = FeedItem(title="t", link="https://news.example/story", text="", published=datetime(2026, 12, 26, 9, tzinfo=timezone.utc))


def settings():
    return Settings(database_url="sqlite:///:memory:", admin_token="")


class Rpc:
    def __init__(self, supply=None, cap=None, balance=None, native=None, decimals=18):
        self.answers = {evm.SEL_DECIMALS: hex(decimals)}
        if supply is not None:
            self.answers[evm.SEL_TOTAL_SUPPLY] = hex(int(supply * 10**decimals))
        if cap is not None:
            self.answers[evm.SEL_CAP] = hex(int(cap * 10**decimals))
        if balance is not None:
            self.answers[evm.SEL_BALANCE_OF] = hex(int(balance * 10**decimals))
        self.native = native
        self.calls = []

    def __call__(self, url, payload, timeout):
        self.calls.append(payload)
        if payload["method"] == "eth_getBalance":
            return {"result": hex(int(self.native * 10**18))} if self.native is not None else {"error": {}}
        data = payload["params"][0]["data"]
        for prefix, result in self.answers.items():
            if data.startswith(prefix):
                return {"result": result}
        return {"error": {"code": -32000}}


@pytest.fixture
def watchlist(tmp_path):
    path = tmp_path / "watchlist.json"
    path.write_text(json.dumps({"projects": [{
        "name": "Example Labs", "symbol": "EXM", "chain": "ethereum", "token": TOKEN.upper().replace("0X", "0x"),
        "aliases": ["Example"], "treasury": [TREASURY], "burn": [BURN], "tvl_ref": "example-labs",
    }]}))
    return path


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("TVL_API_URL", "https://tvl.example")


def cand(kind, value, symbol, sentence, bound="about", usd=False, approx=False):
    return Candidate(kind=kind, value=value, bound=bound, approx=approx, usd=usd, symbol=symbol, sentence=sentence)


# -- registry ---------------------------------------------------------------

def test_watchlist_loads_and_normalizes(watchlist):
    (p,) = load_watchlist(watchlist)
    assert p.token == TOKEN and p.treasury == (TREASURY,) and p.from_watchlist


def test_watchlist_rejects_bad_entries(tmp_path):
    path = tmp_path / "w.json"
    path.write_text(json.dumps({"projects": [{"name": "X", "symbol": "X", "chain": "ethereum", "token": "0x12"}]}))
    with pytest.raises(ValueError):
        load_watchlist(path)


def test_shipped_watchlist_is_valid():
    from backend.finder.runner import ROOT
    load_watchlist(ROOT / "data" / "watchlist.json")


def test_token_list_parsing_skips_junk():
    data = {"tokens": [
        {"chainId": 1, "address": TOKEN, "symbol": "AAA", "name": "Alpha"},
        {"chainId": 1, "address": "0xbad", "symbol": "BBB", "name": "Bad"},
        {"chainId": 999999, "address": TOKEN, "symbol": "CCC", "name": "Unknown chain"},
        {"chainId": 1, "address": TOKEN, "symbol": "<script>", "name": "x"},
        "junk",
    ]}
    tokens = parse_token_list(data)
    assert [t.symbol for t in tokens] == ["AAA"]
    assert parse_token_list([1, 2]) == []


def test_ambiguous_symbol_is_skipped():
    reg = Registry(tokens=parse_token_list({"tokens": [
        {"chainId": 1, "address": "0x" + "a" * 40, "symbol": "DUP", "name": "First Dup"},
        {"chainId": 56, "address": "0x" + "b" * 40, "symbol": "DUP", "name": "Second Dup"},
    ]}))
    assert reg.project_for("DUP", "DUP supply news") is None
    assert reg.project_for("DUP", "Second Dup total supply").name == "Second Dup"


def test_tvl_ref_prefers_longest_unique_name():
    reg = Registry(tvl_protocols=[{"name": "Aave", "slug": "aave", "symbol": ""},
                                  {"name": "Aave V3", "slug": "aave-v3", "symbol": ""}])
    assert reg.tvl_ref_for("Aave V3 TVL hit $10B") == ("aave-v3", "Aave V3")
    assert reg.tvl_ref_for("Nothing named here") is None


# -- pipeline ---------------------------------------------------------------

def run_build(c, reg, rpc=None, http=None):
    readers = Readers(rpc=rpc or Rpc(), http=http or (lambda *a: b"0"))
    return build(c, ITEM, reg, settings(), readers, TODAY)


def test_total_supply_claim(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("total_supply", 1_000_000, "EXM", "Example total supply is 1,000,000 EXM."), reg, Rpc(supply=1_040_000))
    p = out.payload
    assert out.reason == "ok"
    assert p["metric"] == "erc20_total_supply" and p["token_address"] == TOKEN
    assert p["measured_value"] == 1_040_000 and p["confidence"] == "high"
    assert p["origin"] == "auto" and p["claim_date"] == "2026-12-26"
    assert "4.0% above" in p["verdict_summary"]
    ClaimCreate.model_validate(p)


def test_max_supply_uses_cap_when_present(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("max_supply", 21e6, "EXM", "Example max supply of 21 million EXM."), reg, Rpc(cap=21e6, supply=5e6))
    assert out.payload["metric"] == "erc20_cap" and out.payload["claim_bound"] == "about"
    assert out.payload["measured_value"] == 21e6


def test_max_supply_falls_back_to_ceiling(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("max_supply", 21e6, "EXM", "Example max supply of 21 million EXM."), reg, Rpc(supply=19e6))
    p = out.payload
    assert p["metric"] == "erc20_total_supply" and p["claim_bound"] == "at_most"
    assert p["confidence"] == "medium" and "at or below the stated limit" in p["verdict_summary"]


def test_burn_needs_published_address(env):
    reg = Registry(tokens=parse_token_list({"tokens": [{"chainId": 1, "address": TOKEN, "symbol": "EXM", "name": "Ex"}]}))
    out = run_build(cand("total_burned", 5e6, "EXM", "Burned a total of 5 million EXM."), reg, Rpc(balance=5e6))
    assert out.payload is None and "burn address" in out.reason


def test_burn_from_watchlist(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("total_burned", 5e6, "EXM", "Example burned a total of 5 million EXM.", bound="at_least"),
                    reg, Rpc(balance=6e6))
    p = out.payload
    assert p["metric"] == "erc20_balance" and p["holder_address"] == BURN
    assert "at or above" in p["verdict_summary"]


def test_treasury_native_and_token(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("treasury", 12_500, "ETH", "Example treasury holds 12,500 ETH."), reg, Rpc(native=12_000))
    assert out.payload["metric"] == "native_balance" and out.payload["confidence"] == "medium"
    assert "1 day(s) after the claim" in out.payload["method"]
    out = run_build(cand("treasury", 100, "EXM", "Example treasury holds 100 EXM."), reg, Rpc(balance=100))
    assert out.payload["metric"] == "erc20_balance" and out.payload["token_address"] == TOKEN


def test_dollar_token_claims_never_converted(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("treasury", 5e7, None, "Example treasury holds $50 million.", usd=True), reg)
    assert out.payload is None and "dollar" in out.reason


def test_tvl_claim(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("tvl", 2e9, None, "Example Labs TVL hit $2 billion.", bound="at_least", usd=True),
                    reg, http=lambda *a: b"2100000000")
    p = out.payload
    assert p["metric"] == "tvl_usd" and p["metric_ref"] == "example-labs" and p["chain"] == "multi-chain"
    assert p["metric_unit"] == "USD" and p["confidence"] == "medium"
    ClaimCreate.model_validate(p)


def test_no_endpoint_means_skip(watchlist, monkeypatch):
    monkeypatch.delenv("RPC_URL_ETHEREUM", raising=False)
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("total_supply", 1e6, "EXM", "Example total supply is 1,000,000 EXM."), reg)
    assert out.payload is None and out.reason == "could not measure"


def test_unknown_project_skipped(env):
    out = run_build(cand("total_supply", 1e6, "ZZZ", "Total supply is 1,000,000 ZZZ."), Registry())
    assert out.payload is None


def test_hedged_number_lowers_confidence(watchlist, env):
    reg = Registry(watchlist=load_watchlist(watchlist))
    out = run_build(cand("total_supply", 1e6, "EXM", "Example total supply is about 1M EXM.", approx=True), reg, Rpc(supply=1e6))
    assert out.payload["confidence"] == "medium"


def test_addresses_in_text_are_never_used(watchlist, env):
    """A wallet written in the news must not end up in the claim."""
    stranger = "0x" + "9" * 40
    reg = Registry(watchlist=load_watchlist(watchlist))
    sentence = f"Example treasury holds 100 EXM, moved from {stranger}."
    (c,) = extract(sentence)
    out = run_build(c, reg, Rpc(balance=100))
    text = json.dumps({k: v for k, v in out.payload.items() if k != "claim_quote"})
    assert stranger not in text


def test_generated_text_passes_wording_rules():
    for claimed, measured, bound in [(100, 300, "about"), (100, 50, "about"), (100, 100, "about"),
                                     (100, 150, "at_least"), (100, 90, "at_most")]:
        assert find_blocked_words(summary_text(claimed, measured, bound, "EXM", TODAY)) == []


def test_slug_is_stable_and_valid():
    a = claim_slug("Example Labs!", "total_supply", "https://x.example/a", 1e6)
    assert a == claim_slug("Example Labs!", "total_supply", "https://x.example/a", 1e6)
    assert a != claim_slug("Example Labs!", "total_supply", "https://x.example/b", 1e6)
    from backend.models import SLUG_RE
    assert SLUG_RE.match(a) and len(a) <= 80


def test_fmt():
    assert fmt(1881000000.4) == "1,881,000,000"
    assert fmt(12500.5) == "12,500.5"
    assert fmt(3.0) == "3"
