"""The self-filling watchlist. All network calls are faked."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from backend.config import Settings
from backend.finder import autolist
from backend.finder.extract import Candidate
from backend.finder.feeds import FeedItem
from backend.finder.pipeline import build
from backend.finder.registry import Project, Registry, load_watchlist
from backend.measure import evm, tron
from backend.measure.dispatch import Readers
from backend.net import FetchError

TOKEN = "0x" + "3" * 40
OTHER = "0x" + "4" * 40
MINT = "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn"
TRON_TOKEN = "TCFLL5dx5ZJdKnWuesXxi1VPwjLVmWZZy9"
ROOT = Path(__file__).resolve().parent.parent

PLATFORMS = [
    {"id": "example-labs", "symbol": "exm", "name": "Example Labs", "platforms": {"ethereum": TOKEN.upper().replace("0X", "0x")}},
    {"id": "spread-coin", "symbol": "spr", "name": "Spread Coin", "platforms": {"ethereum": OTHER, "base": OTHER}},
    {"id": "native-coin", "symbol": "nat", "name": "Native Coin", "platforms": {}},
    {"id": "bad-address", "symbol": "bad", "name": "Bad Address", "platforms": {"ethereum": "0x123"}},
    {"id": "other-chain", "symbol": "oth", "name": "Other Chain", "platforms": {"some-new-chain": OTHER}},
    {"id": "small-coin", "symbol": "sml", "name": "Small Coin", "platforms": {"ethereum": OTHER, "solana": ""}},
    {"id": "pump", "symbol": "pump", "name": "Pump.fun", "platforms": {"solana": MINT}},
    {"id": "bad-name", "symbol": "bn", "name": "<script>", "platforms": {"ethereum": TOKEN}},
    "junk",
]
TOP = [{"id": "native-coin"}, {"id": "example-labs"}, {"id": "spread-coin"}, {"id": "pump"}, {"bad": 1}]


def abi_string(text):
    data = text.encode()
    return "0x" + (32).to_bytes(32, "big").hex() + len(data).to_bytes(32, "big").hex() + data.hex().ljust(64, "0")


class Rpc:
    def __init__(self, symbol="EXM", supply=1_020_000, sol_supply=None):
        self.symbol, self.supply, self.sol_supply = symbol, supply, sol_supply
        self.calls = []

    def __call__(self, url, payload, timeout):
        self.calls.append(payload)
        if payload["method"] == "getTokenSupply":
            if self.sol_supply is None:
                return {"error": {}}
            return {"result": {"value": {"amount": str(self.sol_supply), "decimals": 0}}}
        data = payload["params"][0]["data"]
        if data.startswith(evm.SEL_SYMBOL):
            return {"result": abi_string(self.symbol)} if self.symbol else {"error": {}}
        if data.startswith(evm.SEL_TOTAL_SUPPLY):
            return {"result": hex(self.supply * 10**18)}
        if data.startswith(evm.SEL_DECIMALS):
            return {"result": hex(18)}
        return {"error": {}}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("RPC_URL_SOLANA", "https://sol.example")
    monkeypatch.setenv("RPC_URL_TRON", "https://tron.example")


def settings():
    return Settings(database_url="sqlite:///:memory:", admin_token="")


def test_only_single_chain_coins_with_valid_addresses():
    projects = autolist.build_projects(autolist.parse_top(TOP), PLATFORMS, 250)
    by_id = {p.symbol: p for p in projects}
    assert set(by_id) == {"EXM", "SML", "PUMP"}
    exm = by_id["EXM"]
    assert exm.token == TOKEN and exm.chain == "ethereum" and exm.auto and exm.from_watchlist
    assert by_id["PUMP"].token == MINT and by_id["PUMP"].chain == "solana"
    assert by_id["SML"].from_watchlist is False  # not in the top list: lower confidence only


def test_top_size_limits_listed_projects():
    projects = autolist.build_projects(autolist.parse_top(TOP), PLATFORMS, 2)
    listed = {p.symbol for p in projects if p.from_watchlist}
    assert listed == {"EXM"}  # pump is 4th in the ranking


def test_bad_inputs_give_nothing():
    assert autolist.parse_top({"not": "a list"}) == []
    assert autolist.build_projects(["x"], {"not": "a list"}, 10) == []


def test_hand_entries_win():
    hand = [Project(name="Pump.fun", symbol="PUMP", chain="solana", token=MINT)]
    auto = autolist.build_projects(autolist.parse_top(TOP), PLATFORMS, 250)
    listed, extra = autolist.merge(hand, auto)
    assert [p.symbol for p in listed] == ["PUMP", "EXM"]
    assert listed[0].auto is False
    assert [p.symbol for p in extra] == ["SML"]


def test_load_counts_failures():
    def getter(url, timeout, max_bytes):
        if "top" in url:
            return json.dumps(TOP).encode()
        if "platforms" in url:
            return json.dumps(PLATFORMS).encode()
        raise FetchError("down")

    projects, failed = autolist.load(["https://lists.example/top", "https://lists.example/down"],
                                     "https://lists.example/platforms", 250, getter)
    assert failed == 1 and {p.symbol for p in projects} == {"EXM", "SML", "PUMP"}
    assert autolist.load([], None, 250, getter) == ([], 0)
    assert autolist.load([], "https://lists.example/down", 250, getter) == ([], 1)


def test_read_symbol_decodes_string_and_bytes32():
    assert evm.read_symbol("https://rpc.example", TOKEN, transport=Rpc(symbol="EXM")) == "EXM"
    b32 = "0x" + b"MKR".hex().ljust(64, "0")
    assert evm.read_symbol("https://rpc.example", TOKEN, transport=lambda u, p, t: {"result": b32}) == "MKR"
    with pytest.raises(evm.MeasureError):
        evm.read_symbol("https://rpc.example", TOKEN, transport=lambda u, p, t: {"result": "0x" + "ff" * 64})
    with pytest.raises(evm.MeasureError):
        evm.read_symbol("https://rpc.example", TOKEN, transport=lambda u, p, t: {"result": "nope"})


def test_verify_contract(env):
    s = settings()
    exm = Project(name="Example Labs", symbol="EXM", chain="ethereum", token=TOKEN, auto=True)
    cache = {}
    assert autolist.verify_contract(exm, s, Readers(rpc=Rpc(symbol="exm")), cache)
    assert cache == {("ethereum", TOKEN): True}
    assert autolist.verify_contract(exm, s, Readers(rpc=Rpc(symbol="WRONG")), cache)  # cached
    assert not autolist.verify_contract(exm, s, Readers(rpc=Rpc(symbol="WRONG")))
    assert not autolist.verify_contract(exm, s, Readers(rpc=Rpc(symbol=None)))
    sol = Project(name="Pump.fun", symbol="PUMP", chain="solana", token=MINT, auto=True)
    assert autolist.verify_contract(sol, s, Readers(rpc=Rpc(sol_supply=5)))
    assert not autolist.verify_contract(sol, s, Readers(rpc=Rpc(sol_supply=None)))
    jst = Project(name="JUST", symbol="JST", chain="tron", token=TRON_TOKEN, auto=True)
    rpc = Rpc(symbol="JST")
    assert autolist.verify_contract(jst, s, Readers(rpc=rpc))
    assert rpc.calls[-1]["params"][0]["to"] == tron.to_hex(TRON_TOKEN)
    hand = Project(name="Hand", symbol="HND", chain="ethereum", token=TOKEN)
    assert autolist.verify_contract(hand, s, Readers(rpc=Rpc(symbol=None)))  # hand entries are trusted


def test_verify_needs_an_endpoint(monkeypatch):
    monkeypatch.delenv("RPC_URL_ETHEREUM", raising=False)
    exm = Project(name="Example Labs", symbol="EXM", chain="ethereum", token=TOKEN, auto=True)
    assert not autolist.verify_contract(exm, settings(), Readers(rpc=Rpc()))


ITEM = FeedItem(title="t", link="https://news.example/s", text="", published=datetime(2026, 12, 26, tzinfo=timezone.utc))


def supply_claim(sentence):
    return Candidate(kind="total_supply", value=1_000_000, symbol="EXM", sentence=sentence, bound="about", usd=False, approx=False)


def auto_registry():
    listed, extra = autolist.merge([], autolist.build_projects(autolist.parse_top(TOP), PLATFORMS, 250))
    return Registry(watchlist=listed, tokens=extra)


def test_named_auto_project_gets_high_confidence(env):
    out = build(supply_claim("Example Labs said total supply is 1,000,000 EXM."), ITEM, auto_registry(),
                settings(), Readers(rpc=Rpc()), date(2026, 12, 27))
    assert out.reason == "ok" and out.payload["confidence"] == "high" and out.payload["token_address"] == TOKEN


def test_ticker_only_match_is_not_high(env):
    out = build(supply_claim("Total supply is 1,000,000 EXM."), ITEM, auto_registry(),
                settings(), Readers(rpc=Rpc()), date(2026, 12, 27))
    assert out.reason == "ok" and out.payload["confidence"] == "medium"


def test_failed_contract_check_skips_the_claim(env):
    out = build(supply_claim("Example Labs said total supply is 1,000,000 EXM."), ITEM, auto_registry(),
                settings(), Readers(rpc=Rpc(symbol="NOPE")), date(2026, 12, 27))
    assert out.payload is None and out.reason == "contract check failed"


def test_shipped_watchlist_has_the_seed_projects():
    projects = {p.symbol: p for p in load_watchlist(ROOT / "data" / "watchlist.json")}
    assert projects["JST"].chain == "tron" and projects["JST"].token == TRON_TOKEN
    assert projects["PUMP"].chain == "solana" and projects["PUMP"].token == MINT
    tron.to_hex(TRON_TOKEN)  # checksum is valid
