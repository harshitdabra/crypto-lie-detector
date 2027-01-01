"""Largest holders on EVM chains: the explorer names the accounts, the chain gives the balances."""

import json

import pytest

from backend.config import Settings
from backend.finder import powers
from backend.measure import evm
from backend.measure.dispatch import Readers
from backend.net import FetchError

TOKEN = "0x" + "a" * 40
HOLDERS = ["0x" + c * 40 for c in "123"]


def settings(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("HOLDER_LISTS", "1")
    return Settings(database_url="sqlite:///:memory:", admin_token="")


def chain(balances, supply=1000):
    def rpc(url, payload, timeout):
        data = payload["params"][0]["data"]
        if data == evm.SEL_TOTAL_SUPPLY:
            return {"result": hex(supply)}
        if data.startswith(evm.SEL_BALANCE_OF):
            return {"result": hex(balances["0x" + data[-40:]])}
        return {"error": {}}
    return rpc


def explorer(listed):
    def http(url, timeout, max_bytes):
        assert url == f"https://eth.blockscout.com/api/v2/tokens/{TOKEN}/holders"
        return json.dumps({"items": [{"address": {"hash": a}, "value": str(v)} for a, v in listed]}).encode()
    return http


def test_share_uses_on_chain_balances(monkeypatch):
    bal = {HOLDERS[0]: 300, HOLDERS[1]: 200, HOLDERS[2]: 100}
    r = Readers(rpc=chain(bal), http=explorer([(HOLDERS[0], 300), (HOLDERS[1], 199), (HOLDERS[2], 100)]))
    assert powers.evm_top10(settings(monkeypatch), r, "ethereum", TOKEN) == 60.0


def test_out_of_date_list_is_dropped(monkeypatch):
    bal = {HOLDERS[0]: 300, HOLDERS[1]: 100, HOLDERS[2]: 100}
    r = Readers(rpc=chain(bal), http=explorer([(HOLDERS[0], 300), (HOLDERS[1], 200), (HOLDERS[2], 100)]))
    with pytest.raises(evm.MeasureError):
        powers.evm_top10(settings(monkeypatch), r, "ethereum", TOKEN)


def test_chain_without_a_free_explorer(monkeypatch):
    assert powers.evm_top10(settings(monkeypatch), Readers(), "bsc", TOKEN) is None


def test_explorer_down_keeps_the_other_powers(monkeypatch):
    def down(url, timeout, max_bytes):
        raise FetchError("down")

    def rpc(url, payload, timeout):
        m = payload["method"]
        if m == "eth_getCode":
            return {"result": "0x6080"}
        if m == "eth_getStorageAt":
            return {"result": "0x" + "0" * 64}
        return {"error": {}}

    p = powers.read_powers(settings(monkeypatch), Readers(rpc=rpc, http=down), "ethereum", TOKEN)
    assert p.top10_pct is None and "largest holders could not be read" in p.notes


def test_bad_addresses_in_the_list_are_refused(monkeypatch):
    r = Readers(rpc=chain({}), http=explorer([("not-an-address", 5)]))
    with pytest.raises(evm.MeasureError):
        powers.evm_top10(settings(monkeypatch), r, "ethereum", TOKEN)
