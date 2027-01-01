"""Largest holders added up from transfer records. Every node call is faked."""

from datetime import datetime, timezone

import pytest

from backend.config import Settings
from backend.finder import holders
from backend.measure import evm
from backend.measure.dispatch import Readers
from tests.test_powers import watch_row

TOKEN = "0x" + "a" * 40
A, B, C = ("0x" + c * 40 for c in "123")
DEAD = "0x000000000000000000000000000000000000dead"
NOW = datetime(2027, 1, 2, 5, 20, tzinfo=timezone.utc)
LATEST = 10_000


def topic(addr):
    return "0x" + addr[2:].rjust(64, "0")


def transfer(src, dst, value, block):
    return {"topics": [holders.TRANSFER_TOPIC, topic(src), topic(dst)], "data": hex(value), "blockNumber": hex(block)}


HISTORY = [
    transfer(holders.ZERO, A, 1000, 200),  # mint
    transfer(A, B, 300, 500),
    transfer(B, C, 100, 900),
    transfer(A, DEAD, 50, 1500),
]


class Node:
    """A fake chain: code from block 150, the transfers above, and balances that match them."""

    def __init__(self, history=HISTORY, supply=1000, max_range=None, balances=None):
        self.history, self.supply, self.max_range = history, supply, max_range
        self.balances = balances or {A: 650, B: 200, C: 100, DEAD: 50}
        self.log_calls = 0

    def __call__(self, url, payload, timeout):
        m, params = payload["method"], payload["params"]
        if m == "eth_blockNumber":
            return {"result": hex(LATEST)}
        if m == "eth_getCode":
            addr, block = params
            if addr == TOKEN:
                return {"result": "0x6080" if block == "latest" or int(block, 16) >= 150 else "0x"}
            return {"result": "0x6080" if addr == C else "0x"}
        if m == "eth_getLogs":
            self.log_calls += 1
            lo, hi = int(params[0]["fromBlock"], 16), int(params[0]["toBlock"], 16)
            if self.max_range and hi - lo + 1 > self.max_range:
                return {"error": {"message": "range too large"}}
            return {"result": [t for t in self.history if lo <= int(t["blockNumber"], 16) <= hi]}
        if m == "eth_call":
            data = params[0]["data"]
            if data == evm.SEL_TOTAL_SUPPLY:
                return {"result": hex(self.supply)}
            if data.startswith(evm.SEL_BALANCE_OF):
                return {"result": hex(self.balances.get("0x" + data[-40:], 0))}
        return {"error": {}}


@pytest.fixture
def s(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://one.example")
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "1")
    from backend import config
    monkeypatch.setitem(config.DEFAULT_RPC_URLS, "ethereum", ("https://two.example",))
    return Settings(database_url="sqlite:///:memory:", admin_token="")


def run(rows, s, node, tmp_path, budget=60):
    readers = Readers(rpc=node, logs=node)
    return holders.update(rows, s, readers, tmp_path, budget, NOW)


def test_first_run_adds_up_history_and_checks_it(s, tmp_path):
    row = watch_row(token_address=TOKEN)
    report = run([row], s, Node(), tmp_path)
    assert report.ready == 1
    assert [h["address"] for h in row["top_holders"]] == [A, B, C]
    assert row["top_holders"][0]["pct"] == pytest.approx(650 / 950 * 100, rel=1e-4)
    assert row["top_holders"][2]["kind"] == "contract" and row["top_holders"][0]["kind"] == "wallet"
    assert row["top10_pct"] == 100.0 and row["holders_as_of"] == "2027-01-02T05:20:00Z"
    assert row["holders_block"] == LATEST - holders.DEFAULT_LAG
    saved = holders.load_state(tmp_path, "ethereum", TOKEN)
    assert saved["status"] == "ready" and saved["start_block"] == 150


def test_next_run_reads_only_new_blocks(s, tmp_path):
    run([watch_row(token_address=TOKEN)], s, Node(), tmp_path)
    node = Node()
    row = watch_row(token_address=TOKEN)
    run([row], s, node, tmp_path)
    assert node.log_calls <= 1 and row["top_holders"]


def test_unfinished_history_is_kept_for_the_next_run(s, tmp_path):
    row = watch_row(token_address=TOKEN)
    report = run([row], s, Node(max_range=100), tmp_path, budget=0)
    assert report.reading == 1 and "transfer history is read" in row["holders_note"] and not row.get("top_holders")
    assert holders.load_state(tmp_path, "ethereum", TOKEN)["status"] == "reading"


def test_range_shrinks_to_what_the_node_allows(s, tmp_path):
    row = watch_row(token_address=TOKEN)
    run([row], s, Node(max_range=1000), tmp_path)
    assert row["top_holders"] and holders.load_state(tmp_path, "ethereum", TOKEN)["ceiling"] < 1000 * 4


def test_balances_that_dont_add_up_are_left_out(s, tmp_path):
    row = watch_row(token_address=TOKEN)
    report = run([row], s, Node(supply=2000), tmp_path)
    assert report.ready == 0 and "without transfer records" in row["holders_note"]


def test_wrong_balance_triggers_one_fresh_read(s, tmp_path):
    row = watch_row(token_address=TOKEN)
    run([row], s, Node(balances={A: 100, B: 200, C: 100, DEAD: 50}), tmp_path)
    assert not row.get("top_holders") and holders.load_state(tmp_path, "ethereum", TOKEN)["rescans"] == 1


def test_issuer_backed_and_stablecoins_are_left_out(s, tmp_path):
    usdt = watch_row(symbol="USDT", token_address=TOKEN)
    stable = watch_row(symbol="XUSD", token_address="0x" + "b" * 40, market={"price": 1.001})
    report = run([usdt, stable], s, Node(), tmp_path)
    assert report.left_out["issuer-backed token"] == 1 and report.left_out["stablecoin"] == 1
    assert "issuer-backed" in usdt["holders_note"] and not usdt.get("top_holders")


def test_nft_style_transfers_are_ignored():
    bal = {}
    nft = {"topics": [holders.TRANSFER_TOPIC, topic(A), topic(B), topic(C)], "data": "0x"}
    assert holders.apply_logs(bal, [nft, transfer(holders.ZERO, A, 5, 1)]) == 1 and bal == {A: 5}


def test_rows_with_holders_upload_and_read_back(client, auth):
    row = watch_row(top10_pct=80.0, holders_as_of="2027-01-02T05:20:00Z", holders_block=123,
                    top_holders=[{"address": A, "pct": 60.5, "kind": "wallet"}, {"address": C, "pct": 19.5, "kind": "contract"}])
    assert client.post("/api/admin/watch", json={"replace": True, "rows": [row]}, headers=auth).json() == {"saved": 1}
    (item,) = client.get("/api/watch").json()["items"]
    assert item["top_holders"][1] == {"address": C, "pct": 19.5, "kind": "contract"} and item["holders_block"] == 123
    bad = watch_row(top_holders=[{"address": "nope", "pct": 1, "kind": "wallet"}])
    assert client.post("/api/admin/watch", json={"rows": [bad]}, headers=auth).status_code == 422
