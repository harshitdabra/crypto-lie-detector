"""Read SPL token supply and wallet balances from a Solana JSON-RPC endpoint.

The endpoint comes from RPC_URL_SOLANA. Same transport shape as the EVM reader.
"""

from __future__ import annotations

import math
import re

from .evm import MeasureError, Transport, _http_transport

SOLANA_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def _check(addr: str) -> str:
    if not SOLANA_RE.match(addr or ""):
        raise MeasureError("bad address")
    return addr


def _call(url: str, method: str, params: list, timeout: float, transport: Transport):
    reply = transport(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout)
    if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
        raise MeasureError("RPC returned an error")
    return reply["result"]


def _ui_amount(value: dict) -> float:
    """Exact amount from the integer string and decimals, never a rounded float field."""
    try:
        amount = int(value["amount"])
        decimals = int(value["decimals"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MeasureError("unexpected RPC result") from exc
    if amount < 0 or not 0 <= decimals <= 30:
        raise MeasureError("unexpected RPC result")
    out = amount / (10 ** decimals)
    if not math.isfinite(out):
        raise MeasureError("unexpected RPC result")
    return out


def read_total_supply(url: str, mint: str, timeout: float = 10.0, transport: Transport = _http_transport) -> float:
    result = _call(url, "getTokenSupply", [_check(mint)], timeout, transport)
    if not isinstance(result, dict) or not isinstance(result.get("value"), dict):
        raise MeasureError("unexpected RPC result")
    return _ui_amount(result["value"])


def read_balance(
    url: str, mint: str, owner: str, timeout: float = 10.0, transport: Transport = _http_transport
) -> float:
    """Sum of every token account of this mint owned by the wallet."""
    result = _call(
        url,
        "getTokenAccountsByOwner",
        [_check(owner), {"mint": _check(mint)}, {"encoding": "jsonParsed"}],
        timeout,
        transport,
    )
    accounts = result.get("value") if isinstance(result, dict) else None
    if not isinstance(accounts, list):
        raise MeasureError("unexpected RPC result")
    total = 0.0
    for acc in accounts[:500]:
        try:
            info = acc["account"]["data"]["parsed"]["info"]
            if info.get("mint") != mint:
                continue
            total += _ui_amount(info["tokenAmount"])
        except (KeyError, TypeError) as exc:
            raise MeasureError("unexpected RPC result") from exc
    return total


def read_native_balance(url: str, owner: str, timeout: float = 10.0, transport: Transport = _http_transport) -> float:
    result = _call(url, "getBalance", [_check(owner)], timeout, transport)
    value = result.get("value") if isinstance(result, dict) else None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise MeasureError("unexpected RPC result")
    return value / 1e9
