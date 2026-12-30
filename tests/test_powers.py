"""Token watch: contract powers read from the chain. All network calls are faked."""

import pytest

from backend.config import Settings
from backend.finder import powers
from backend.finder.runner import AdminApi, RunReport, upload_board, watch_rows
from backend.finder.supply import Finding
from backend.measure.dispatch import Readers
from backend.measure.evm import MeasureError
from tests.conftest import ADMIN_TOKEN
from tests.keccak_ref import keccak256
from tests.test_runner import opener_for

TOKEN = "0x" + "5" * 40
IMPL = "0x" + "7" * 40
OWNER = "0x" + "8" * 40
MINT = "So1anaMint1111111111111111111111111111111111"
AUTH = "So1anaAuth1111111111111111111111111111111111"


def sel(signature):
    return keccak256(signature.encode()).hex()[:8]


def test_keccak_reference_is_right():
    assert keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    assert sel("totalSupply()") == "18160ddd"


@pytest.mark.parametrize("const, signatures", [
    (powers.MINT_SELECTORS, ["mint(address,uint256)", "mint(uint256)", "mintTo(address,uint256)", "issue(uint256)"]),
    (powers.PAUSE_SELECTORS, ["pause()"]),
    (powers.BLOCK_SELECTORS, ["blacklist(address)", "addBlackList(address)", "addToBlacklist(address)", "freeze(address)"]),
])
def test_selectors_match_their_signatures(const, signatures):
    assert list(const) == [sel(s) for s in signatures]


def test_owner_and_slot_constants():
    assert powers.OWNER_SELECTOR == "0x" + sel("owner()")
    assert powers.GET_OWNER_SELECTOR == "0x" + sel("getOwner()")
    impl = int.from_bytes(keccak256(b"eip1967.proxy.implementation"), "big") - 1
    beacon = int.from_bytes(keccak256(b"eip1967.proxy.beacon"), "big") - 1
    assert powers.IMPLEMENTATION_SLOTS[0] == "0x" + impl.to_bytes(32, "big").hex()
    assert powers.IMPLEMENTATION_SLOTS[1] == "0x" + keccak256(b"org.zeppelinos.proxy.implementation").hex()
    assert powers.BEACON_SLOT == "0x" + beacon.to_bytes(32, "big").hex()


def code_with(*selectors):
    return "0x6080" + "".join("63" + s for s in selectors) + "00"


def word(address=None):
    return "0x" + ("0" * 24 + address[2:] if address else "0" * 64)


def evm_rpc(codes, storage=None, owner=None):
    storage = storage or {}

    def rpc(url, payload, timeout):
        m, p = payload["method"], payload["params"]
        if m == "eth_getCode":
            return {"result": codes.get(p[0], "0x")}
        if m == "eth_getStorageAt":
            return {"result": storage.get((p[0], p[1]), word())}
        if m == "eth_call" and p[0]["data"] == powers.OWNER_SELECTOR and owner is not None:
            return {"result": word(owner) if owner else word()}
        return {"error": {"message": "execution reverted"}}
    return rpc


def settings(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example")
    monkeypatch.setenv("RPC_URL_SOLANA", "https://sol.example")
    return Settings(database_url="sqlite:///:memory:", admin_token="")


def test_plain_token_has_no_powers(monkeypatch):
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=evm_rpc({TOKEN: code_with("18160ddd")}, owner="")),
                           "ethereum", TOKEN)
    assert (p.can_mint, p.can_pause, p.can_block, p.upgradeable, p.controller) == (False, False, False, False, "none")


def test_mint_and_pause_owned_by_one_wallet(monkeypatch):
    rpc = evm_rpc({TOKEN: code_with("40c10f19", "8456cb59")}, owner=OWNER)
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=rpc), "ethereum", TOKEN)
    assert p.can_mint and p.can_pause and not p.can_block
    assert p.controller == "wallet" and p.controller_address == OWNER


@pytest.mark.parametrize("dead", ["0x000000000000000000000000000000000000dead", "0x" + "0" * 39 + "1"])
def test_owner_handed_to_a_dead_address_counts_as_no_owner(monkeypatch, dead):
    rpc = evm_rpc({TOKEN: code_with("40c10f19")}, owner=dead)
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=rpc), "ethereum", TOKEN)
    assert p.controller == "none"


def test_owner_that_is_a_contract(monkeypatch):
    rpc = evm_rpc({TOKEN: code_with("f9f92be4"), OWNER: "0x6080"}, owner=OWNER)
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=rpc), "ethereum", TOKEN)
    assert p.can_block and p.controller == "contract"


def test_no_owner_function_is_unknown(monkeypatch):
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=evm_rpc({TOKEN: code_with()})), "ethereum", TOKEN)
    assert p.controller == "unknown" and p.controller_address == ""


def test_proxy_reads_the_code_it_runs(monkeypatch):
    codes = {TOKEN: code_with(), IMPL: code_with("40c10f19", "0ecb93c0")}
    storage = {(TOKEN, powers.IMPLEMENTATION_SLOTS[0]): word(IMPL)}
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=evm_rpc(codes, storage)), "ethereum", TOKEN)
    assert p.upgradeable and p.can_mint and p.can_block


def test_older_proxy_slot_and_beacon(monkeypatch):
    s = settings(monkeypatch)
    old = {(TOKEN, powers.IMPLEMENTATION_SLOTS[1]): word(IMPL)}
    p = powers.read_powers(s, Readers(rpc=evm_rpc({TOKEN: code_with(), IMPL: code_with("8456cb59")}, old)), "ethereum", TOKEN)
    assert p.upgradeable and p.can_pause
    beacon = {(TOKEN, powers.BEACON_SLOT): word(IMPL)}
    p = powers.read_powers(s, Readers(rpc=evm_rpc({TOKEN: code_with()}, beacon)), "ethereum", TOKEN)
    assert p.upgradeable and p.notes


def test_no_code_is_an_error(monkeypatch):
    with pytest.raises(MeasureError):
        powers.read_powers(settings(monkeypatch), Readers(rpc=evm_rpc({})), "ethereum", TOKEN)


def sol_rpc(mint_auth, freeze_auth, auth_owner="11111111111111111111111111111111", largest=None):
    def rpc(url, payload, timeout):
        m, p = payload["method"], payload["params"]
        if m == "getAccountInfo" and p[0] == MINT:
            info = {"mintAuthority": mint_auth, "freezeAuthority": freeze_auth, "supply": "1000000000", "decimals": 6}
            return {"result": {"value": {"data": {"parsed": {"info": info}}}}}
        if m == "getAccountInfo" and p[0] == AUTH:
            return {"result": {"value": {"owner": auth_owner, "executable": False}}}
        if m == "getTokenLargestAccounts":
            rows = largest if largest is not None else [{"amount": "100000000", "decimals": 6}] * 3
            return {"result": {"value": rows}}
        return {"error": {}}
    return rpc


def test_solana_authorities_and_top_holders(monkeypatch):
    s = settings(monkeypatch)
    p = powers.read_powers(s, Readers(rpc=sol_rpc(None, None)), "solana", MINT)
    assert not p.can_mint and not p.can_block and p.controller == "none" and p.top10_pct == 30.0
    p = powers.read_powers(s, Readers(rpc=sol_rpc(AUTH, AUTH)), "solana", MINT)
    assert p.can_mint and p.can_block and p.controller == "wallet" and p.controller_address == AUTH
    p = powers.read_powers(s, Readers(rpc=sol_rpc(AUTH, None, auth_owner="SomeProgram1111111111111111111111111111111")), "solana", MINT)
    assert p.controller == "contract"


def test_solana_holders_failing_still_gives_powers(monkeypatch):
    p = powers.read_powers(settings(monkeypatch), Readers(rpc=sol_rpc(None, AUTH, largest="bad")), "solana", MINT)
    assert p.can_block and p.top10_pct is None and p.notes


# -- the run and the API ---------------------------------------------------------------

def finding(symbol, chain, token, kind="max_supply"):
    return Finding(symbol=symbol, name=f"{symbol} Token", chain=chain, kind=kind, listed=1, onchain=1, gap_pct=0,
                   verdict="matches", token=token,
                   contracts=[{"chain": chain, "address": token, "link": f"https://scan.example/token/{token}"}])


def test_watch_rows_from_findings(monkeypatch):
    s = settings(monkeypatch)
    rpc = evm_rpc({TOKEN: code_with("40c10f19")}, owner=OWNER)
    findings = [finding("AAA", "ethereum", TOKEN), finding("AAA", "ethereum", TOKEN, "total_supply"),
                finding("BBB", "multi-chain", TOKEN), finding("CCC", "ethereum", "0x" + "9" * 40)]
    from datetime import date
    report = RunReport()
    rows = watch_rows(findings, s, Readers(rpc=rpc), date(2026, 12, 29), report, workers=2)
    assert [r["symbol"] for r in rows] == ["AAA"]  # multi-chain skipped, CCC has no code so it fails quietly
    assert report.watch_failed == 1
    assert rows[0]["can_mint"] and rows[0]["controller"] == "wallet" and rows[0]["link"].startswith("https://scan.example")


def watch_row(**kw):
    row = {"symbol": "AAA", "name": "AAA Token", "chain": "ethereum", "token_address": TOKEN, "can_mint": True,
           "can_pause": False, "can_block": False, "upgradeable": True, "controller": "wallet",
           "controller_address": OWNER, "top10_pct": None, "link": "https://scan.example/token/x",
           "checked_on": "2026-12-29"}
    row.update(kw)
    return row


def test_watch_api(client, auth):
    assert client.get("/api/watch").json() == {"items": [], "total": 0}
    assert client.post("/api/admin/watch", json={"replace": True, "rows": [watch_row()]}).status_code == 401
    assert client.post("/api/admin/watch", json={"replace": True, "rows": [watch_row()]}, headers=auth).json() == {"saved": 1}
    client.post("/api/admin/watch", json={"rows": [watch_row(symbol="SOL1", name="Sol Coin", chain="solana",
                token_address=MINT, controller_address=AUTH, top10_pct=42.5)]}, headers=auth)
    items = client.get("/api/watch").json()["items"]
    assert [i["symbol"] for i in items] == ["AAA", "SOL1"]
    assert items[0]["can_mint"] is True and items[0]["can_pause"] is False and items[1]["top10_pct"] == 42.5
    client.post("/api/admin/watch", json={"replace": True, "rows": [watch_row()]}, headers=auth)
    assert client.get("/api/watch").json()["total"] == 1


@pytest.mark.parametrize("change", [
    {"controller": "team"}, {"top10_pct": 101}, {"top10_pct": -1}, {"link": "http://x.example"},
    {"token_address": "nope"}, {"controller_address": "bad"}, {"name": "<i>x</i>"}, {"checked_on": "today"},
    {"can_mint": "maybe"}, {"extra": 1},
])
def test_watch_rejects_bad_rows(client, auth, change):
    assert client.post("/api/admin/watch", json={"replace": True, "rows": [watch_row(**change)]}, headers=auth).status_code == 422


def test_watch_upload_in_pieces(client, auth):
    api = AdminApi("https://site.example", ADMIN_TOKEN, pause=0, opener=opener_for(client))
    rows = [watch_row(symbol=f"T{i}", name=f"Token {i:03d}") for i in range(85)]
    report = RunReport()
    upload_board(api, rows, report, path="/api/admin/watch")
    assert report.errors == [] and client.get("/api/watch").json()["total"] == 85


def test_tron_controller_shown_as_tron_address(monkeypatch):
    from backend.measure import tron
    monkeypatch.setenv("RPC_URL_TRON", "https://tron.example")
    token = "TCFLL5dx5ZJdKnWuesXxi1VPwjLVmWZZy9"
    hex_token = tron.to_hex(token)
    s = Settings(database_url="sqlite:///:memory:", admin_token="")
    rpc = evm_rpc({hex_token: code_with("40c10f19")}, owner=OWNER)
    p = powers.read_powers(s, Readers(rpc=rpc), "tron", token)
    assert p.controller == "wallet" and p.controller_address == tron.from_hex(OWNER)
    assert p.controller_address.startswith("T")
