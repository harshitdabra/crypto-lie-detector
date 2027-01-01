"""Token watch: what a token's contract can do, read straight from the chain."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings, holder_api_for
from ..measure import tron
from ..measure.dispatch import Readers
from ..measure.evm import SEL_BALANCE_OF, SEL_TOTAL_SUPPLY, MeasureError
from ..net import FetchError, get_json

HOLDER_AGREE_PCT = 1.0  # balances can move between the list and the on-chain read
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

# 4-byte function selectors (first 4 bytes of the keccak-256 of the signature), checked in tests.
MINT_SELECTORS = ("40c10f19", "a0712d68", "449a52f8", "cc872b66")  # mint(address,uint256), mint(uint256), mintTo, issue
PAUSE_SELECTORS = ("8456cb59",)  # pause()
BLOCK_SELECTORS = ("f9f92be4", "0ecb93c0", "44337ea1", "8d1fdf2f")  # blacklist, addBlackList, addToBlacklist, freeze
OWNER_SELECTOR = "0x8da5cb5b"  # owner()
GET_OWNER_SELECTOR = "0x893d20e8"  # getOwner()

# Standard storage slots that hold the address of the code an upgradeable proxy runs.
IMPLEMENTATION_SLOTS = (
    "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc",  # EIP-1967 implementation  # secret-scan: allow (public storage slot)
    "0x7050c9e0f4ca769c69bd3a8ef740bc37934f8e2c036e5a723fd8ee048ed3f8c3",  # older OpenZeppelin proxies  # secret-scan: allow (public storage slot)
)
BEACON_SLOT = "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"  # EIP-1967 beacon  # secret-scan: allow (public storage slot)
ZERO = "0x" + "0" * 40
DEAD_OWNERS = frozenset({
    "0x000000000000000000000000000000000000dead",
    "0x0000000000000000000000000000000000000001",
    "0xdead000000000000000042069420694206942069",
})
HEX_RE = re.compile(r"^0x[0-9a-fA-F]*$")


@dataclass
class Powers:
    can_mint: bool = False
    can_pause: bool = False
    can_block: bool = False
    upgradeable: bool = False
    controller: str = "unknown"
    controller_address: str = ""
    top10_pct: float | None = None
    notes: list[str] = field(default_factory=list)
    holder_error: str = ""  # why the largest holders couldn't be read, for the run log

    def as_dict(self) -> dict[str, Any]:
        return {
            "can_mint": self.can_mint, "can_pause": self.can_pause, "can_block": self.can_block,
            "upgradeable": self.upgradeable, "controller": self.controller,
            "controller_address": self.controller_address, "top10_pct": self.top10_pct,
        }


def _rpc(settings: Settings, readers: Readers, chain: str, method: str, params: list) -> Any:
    """One call, trying each endpoint for the chain in turn."""
    last: Exception | None = None
    for url in settings.rpc_urls_for(chain):
        try:
            reply = readers.rpc(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                                settings.rpc_timeout_seconds)
        except MeasureError as exc:
            last = exc
            continue
        if isinstance(reply, dict) and "result" in reply and "error" not in reply:
            return reply["result"]
        last = MeasureError("RPC returned an error")
    raise last or MeasureError("no endpoint for this chain")


def has_selector(code: str, selector: str) -> bool:
    """True when the code pushes this 4-byte selector (PUSH4 = 0x63), as a function dispatcher does."""
    return ("63" + selector) in code.lower()


def _address_from_word(word: Any) -> str | None:
    if not isinstance(word, str) or not HEX_RE.match(word) or len(word) < 42:
        return None
    addr = "0x" + word[-40:].lower()
    return None if addr == ZERO else addr


def _code(settings: Settings, readers: Readers, chain: str, address: str) -> str:
    code = _rpc(settings, readers, chain, "eth_getCode", [address, "latest"])
    if not isinstance(code, str) or not HEX_RE.match(code):
        raise MeasureError("unexpected RPC result")
    return code.lower()


def evm_powers(settings: Settings, readers: Readers, chain: str, token: str) -> Powers:
    """Powers of an EVM token contract (Ethereum, BNB Chain, Base and the others)."""
    address = tron.to_hex(token) if chain == "tron" else token.lower()
    p = Powers()
    code = _code(settings, readers, chain, address)
    if len(code) <= 2:
        raise MeasureError("no contract code at this address")

    target_code = code
    for slot in IMPLEMENTATION_SLOTS:
        impl = _address_from_word(_rpc(settings, readers, chain, "eth_getStorageAt", [address, slot, "latest"]))
        if impl:
            p.upgradeable = True
            try:
                target_code = _code(settings, readers, chain, impl)
            except MeasureError:
                p.notes.append("upgradeable; the code it runs could not be read")
            break
    if not p.upgradeable:
        beacon = _address_from_word(_rpc(settings, readers, chain, "eth_getStorageAt", [address, BEACON_SLOT, "latest"]))
        if beacon:
            p.upgradeable = True
            p.notes.append("upgradeable through a beacon; the code it runs was not read")
        elif has_selector(code, "3659cfe6") or has_selector(code, "4f1ef286"):  # upgradeTo, upgradeToAndCall
            p.upgradeable = True

    p.can_mint = any(has_selector(target_code, s) for s in MINT_SELECTORS)
    p.can_pause = any(has_selector(target_code, s) for s in PAUSE_SELECTORS)
    p.can_block = any(has_selector(target_code, s) for s in BLOCK_SELECTORS)

    owner = None
    for selector in (OWNER_SELECTOR, GET_OWNER_SELECTOR):
        try:
            word = _rpc(settings, readers, chain, "eth_call", [{"to": address, "data": selector}, "latest"])
        except MeasureError:
            continue
        if isinstance(word, str) and HEX_RE.match(word) and len(word) == 66:
            owner = _address_from_word(word) or ZERO
            break
    if owner is None:
        p.controller = "unknown"
    elif owner == ZERO or owner in DEAD_OWNERS:
        p.controller = "none"
    else:
        p.controller_address = tron.from_hex(owner) if chain == "tron" else owner
        try:
            owner_code = _code(settings, readers, chain, owner)
            p.controller = "contract" if len(owner_code) > 2 else "wallet"
        except MeasureError:
            p.controller = "unknown"
    if chain != "tron":
        try:
            p.top10_pct = evm_top10(settings, readers, chain, address)
        except MeasureError as exc:
            p.notes.append("largest holders could not be read")
            p.holder_error = str(exc)[:60]
    return p


def _word(settings: Settings, readers: Readers, chain: str, token: str, data: str) -> int:
    raw = _rpc(settings, readers, chain, "eth_call", [{"to": token, "data": data}, "latest"])
    if not isinstance(raw, str) or not HEX_RE.match(raw) or len(raw) < 3:
        raise MeasureError("unexpected RPC result")
    return int(raw, 16)


def evm_top10(settings: Settings, readers: Readers, chain: str, token: str) -> float | None:
    """Share of supply held by the 10 largest accounts.

    The explorer only says which accounts are largest. Each balance and the total supply are read
    on-chain, and the share is dropped when any balance differs from the explorer's by more than
    HOLDER_AGREE_PCT, which means the list is out of date.
    """
    base = holder_api_for(chain)
    if not base:
        return None
    try:
        data = get_json(f"{base}/api/v2/tokens/{token}/holders", 20.0, 3_000_000, readers.http)
    except FetchError as exc:
        raise MeasureError(f"holder list: {exc}") from exc
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise MeasureError("empty holder list")
    holders: list[tuple[str, int]] = []
    for item in items[:10]:
        try:
            addr, listed = item["address"]["hash"], int(item["value"])
        except (KeyError, TypeError, ValueError) as exc:
            raise MeasureError("unexpected holder list") from exc
        if not isinstance(addr, str) or not ADDRESS_RE.match(addr) or listed < 0:
            raise MeasureError("unexpected holder list")
        holders.append((addr.lower(), listed))
    supply = _word(settings, readers, chain, token, SEL_TOTAL_SUPPLY)
    if supply <= 0:
        return None
    top = 0
    for addr, listed in holders:
        onchain = _word(settings, readers, chain, token, SEL_BALANCE_OF + addr[2:].rjust(64, "0"))
        high = max(onchain, listed)
        if high and abs(onchain - listed) / high * 100 > HOLDER_AGREE_PCT:
            raise MeasureError("holder list out of date")
        top += onchain
    return round(min(top / supply * 100, 100.0), 2)


def solana_powers(settings: Settings, readers: Readers, mint: str) -> Powers:
    """Mint and freeze authority of a Solana token, and the top 10 holders' share of supply."""
    p = Powers()
    info = _rpc(settings, readers, "solana", "getAccountInfo", [mint, {"encoding": "jsonParsed"}])
    try:
        parsed = info["value"]["data"]["parsed"]["info"]
    except (KeyError, TypeError) as exc:
        raise MeasureError("unexpected RPC result") from exc
    mint_auth, freeze_auth = parsed.get("mintAuthority"), parsed.get("freezeAuthority")
    p.can_mint = bool(mint_auth)
    p.can_block = bool(freeze_auth)
    authority = mint_auth or freeze_auth
    p.controller = _solana_holder_kind(settings, readers, authority) if authority else "none"
    p.controller_address = authority or ""
    try:
        supply = float(parsed["supply"]) / (10 ** int(parsed["decimals"]))
        largest = _rpc(settings, readers, "solana", "getTokenLargestAccounts", [mint])["value"]
        top = sum(float(a["amount"]) / (10 ** int(a["decimals"])) for a in largest[:10])
        if supply > 0:
            p.top10_pct = round(min(top / supply * 100, 100.0), 2)
    except (KeyError, TypeError, ValueError, MeasureError):
        p.notes.append("largest holders could not be read")
    return p


SYSTEM_PROGRAM = "11111111111111111111111111111111"


def _solana_holder_kind(settings: Settings, readers: Readers, address: str) -> str:
    """wallet when the authority is a plain account, contract when a program owns it, else unknown."""
    try:
        info = _rpc(settings, readers, "solana", "getAccountInfo", [address, {"encoding": "base64"}])
        value = info["value"]
    except (KeyError, TypeError, MeasureError):
        return "unknown"
    if not isinstance(value, dict):
        return "unknown"
    return "wallet" if value.get("owner") == SYSTEM_PROGRAM and not value.get("executable") else "contract"


def read_powers(settings: Settings, readers: Readers, chain: str, token: str) -> Powers:
    if chain == "solana":
        return solana_powers(settings, readers, token)
    return evm_powers(settings, readers, chain, token)
