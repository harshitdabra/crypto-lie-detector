import os

import pytest

from backend.config import Settings
from backend.measure import evm, solana, tron, tvl
from backend.measure.dispatch import NotMeasurable, Readers, measure
from backend.net import FetchError

SOL_MINT = "So11111111111111111111111111111111111111112"
SOL_OWNER = "7" * 43  # made-up wallet
ZERO_TRON = "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb"


def settings():
    return Settings(database_url="sqlite:///:memory:", admin_token="")


class Rpc:
    """Fake JSON-RPC: answers by method, or by call data prefix for eth_call."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, url, payload, timeout):
        self.calls.append(payload)
        method = payload["method"]
        if method == "eth_call":
            data = payload["params"][0]["data"]
            for prefix, result in self.answers.items():
                if data.startswith(prefix):
                    return {"result": result}
            return {"error": {"code": -32000}}
        if method in self.answers:
            return {"result": self.answers[method]}
        return {"error": {"code": -32601}}


def hexint(n):
    return hex(n)


def test_tron_round_trip_and_checksum():
    assert tron.to_hex(ZERO_TRON) == "0x" + "0" * 40
    hex_addr = "0x" + "ab" * 20
    assert tron.to_hex(tron.from_hex(hex_addr)) == hex_addr
    bad = ZERO_TRON[:-1] + ("X" if ZERO_TRON[-1] != "X" else "Y")
    with pytest.raises(tron.TronAddressError):
        tron.to_hex(bad)
    with pytest.raises(tron.TronAddressError):
        tron.to_hex("not an address")


def test_cap_and_native_balance():
    rpc = Rpc({evm.SEL_CAP: hexint(21_000_000 * 10**18), evm.SEL_DECIMALS: hexint(18),
               "eth_getBalance": hexint(5 * 10**18)})
    assert evm.read_cap("https://rpc", "0x" + "1" * 40, transport=rpc) == 21_000_000
    assert evm.read_native_balance("https://rpc", "0x" + "2" * 40, transport=rpc) == 5
    assert evm.read_native_balance("https://rpc", "0x" + "2" * 40, decimals=6, transport=rpc) == 5 * 10**12


def test_native_balance_rejects_junk():
    with pytest.raises(evm.MeasureError):
        evm.read_native_balance("https://rpc", "0x" + "2" * 40, transport=Rpc({"eth_getBalance": "nope"}))


def test_solana_supply_and_balance():
    rpc = Rpc({
        "getTokenSupply": {"value": {"amount": "1500000000", "decimals": 6}},
        "getTokenAccountsByOwner": {"value": [
            {"account": {"data": {"parsed": {"info": {"mint": SOL_MINT, "tokenAmount": {"amount": "2500000", "decimals": 6}}}}}},
            {"account": {"data": {"parsed": {"info": {"mint": SOL_MINT, "tokenAmount": {"amount": "500000", "decimals": 6}}}}}},
            {"account": {"data": {"parsed": {"info": {"mint": "other", "tokenAmount": {"amount": "9", "decimals": 0}}}}}},
        ]},
        "getBalance": {"value": 3_000_000_000},
    })
    assert solana.read_total_supply("https://rpc", SOL_MINT, transport=rpc) == 1500
    assert solana.read_balance("https://rpc", SOL_MINT, SOL_OWNER, transport=rpc) == 3
    assert solana.read_native_balance("https://rpc", SOL_OWNER, transport=rpc) == 3


def test_solana_rejects_bad_input_and_replies():
    with pytest.raises(evm.MeasureError):
        solana.read_total_supply("https://rpc", "0xnotbase58", transport=Rpc({}))
    with pytest.raises(evm.MeasureError):
        solana.read_total_supply("https://rpc", SOL_MINT, transport=Rpc({"getTokenSupply": {"value": {"amount": "-1", "decimals": 6}}}))
    with pytest.raises(evm.MeasureError):
        solana.read_total_supply("https://rpc", SOL_MINT, transport=Rpc({}))


def test_tvl_reader():
    seen = []

    def getter(url, timeout, max_bytes):
        seen.append(url)
        return b"1234567.5"

    assert tvl.read_tvl("https://tvl", "aave-v3", getter=getter) == 1234567.5
    assert seen == ["https://tvl/tvl/aave-v3"]
    with pytest.raises(evm.MeasureError):
        tvl.read_tvl("https://tvl", "../etc", getter=getter)
    with pytest.raises(evm.MeasureError):
        tvl.read_tvl("https://tvl", "x", getter=lambda *a: b'"oops"')

    def failing(*a):
        raise FetchError("down")

    with pytest.raises(evm.MeasureError):
        tvl.read_tvl("https://tvl", "x", getter=failing)


def test_protocol_list_filters_junk():
    body = b'[{"name":"Aave","slug":"aave","symbol":"AAVE"},{"name":"Bad","slug":"../x"},"junk",{"slug":"no-name"}]'
    assert tvl.list_protocols("https://tvl", getter=lambda *a: body) == [
        {"name": "Aave", "slug": "aave", "symbol": "AAVE", "url": "", "tvl": 0.0, "category": ""}]


def test_dispatch(monkeypatch):
    s = settings()
    rpc = Rpc({evm.SEL_TOTAL_SUPPLY: hexint(10**9 * 10**6), evm.SEL_DECIMALS: hexint(6),
               evm.SEL_BALANCE_OF: hexint(7 * 10**6), "eth_getBalance": hexint(4 * 10**6)})
    readers = Readers(rpc=rpc, http=lambda *a: b"99")
    with pytest.raises(NotMeasurable):
        measure({"metric": "manual", "chain": "ethereum"}, s, readers)
    with pytest.raises(NotMeasurable):
        measure({"metric": "erc20_total_supply", "chain": "ethereum", "token_address": "0x" + "1" * 40}, s, readers)
    with pytest.raises(NotMeasurable):
        measure({"metric": "tvl_usd", "chain": "multi-chain", "metric_ref": "aave"}, s, readers)
    monkeypatch.setenv("RPC_URL_TRON", "https://tron-rpc.example")
    monkeypatch.setenv("TVL_API_URL", "https://tvl.example/")
    claim = {"metric": "erc20_balance", "chain": "tron", "token_address": ZERO_TRON, "holder_address": ZERO_TRON}
    assert measure(claim, s, readers) == 7
    # the Tron address was sent in hex form
    assert rpc.calls[-2]["params"][0]["to"] == "0x" + "0" * 40
    assert measure({"metric": "native_balance", "chain": "tron", "holder_address": ZERO_TRON}, s, readers) == 4
    assert measure({"metric": "tvl_usd", "chain": "multi-chain", "metric_ref": "aave"}, s, readers) == 99
    monkeypatch.setenv("RPC_URL_ETHEREUM", "http://insecure.example")
    with pytest.raises(NotMeasurable):
        measure({"metric": "erc20_total_supply", "chain": "ethereum", "token_address": "0x" + "1" * 40}, s, readers)


def test_tvl_url_must_be_https(monkeypatch):
    monkeypatch.setenv("TVL_API_URL", "http://plain.example")
    assert settings().tvl_api_url() is None


def test_explorer_template(monkeypatch):
    s = settings()
    assert s.explorer_url_for("ethereum", "0xabc") is None
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://explorer.example/address/{address}")
    assert s.explorer_url_for("ethereum", "0xabc") == "https://explorer.example/address/0xabc"
    monkeypatch.setenv("EXPLORER_URL_ETHEREUM", "https://explorer.example/no-placeholder")
    assert s.explorer_url_for("ethereum", "0xabc") is None
