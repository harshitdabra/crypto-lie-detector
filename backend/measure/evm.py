"""Read ERC-20 numbers from any EVM chain over JSON-RPC.

The endpoint comes from RPC_URL_<CHAIN> in the environment. It is never taken
from a request and never shown in responses or logs, because it may hold a key.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Callable

ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
MAX_RESPONSE_BYTES = 65_536

SEL_TOTAL_SUPPLY = "0x18160ddd"
SEL_DECIMALS = "0x313ce567"
SEL_BALANCE_OF = "0x70a08231"
SEL_CAP = "0x355274ea"
SEL_SYMBOL = "0x95d89b41"


class MeasureError(Exception):
    pass


Transport = Callable[[str, dict, float], dict]


def _http_transport(url: str, payload: dict, timeout: float) -> dict:
    return _post(url, payload, timeout, MAX_RESPONSE_BYTES)


# A page of transfer records can be several megabytes.
MAX_LOGS_BYTES = 40_000_000


def logs_transport(url: str, payload: dict, timeout: float) -> dict:
    return _post(url, payload, timeout, MAX_LOGS_BYTES)


def _post(url: str, payload: dict, timeout: float, max_bytes: int) -> dict:
    if not url.startswith("https://"):
        raise MeasureError("RPC endpoint must use https")
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https enforced above)
            raw = resp.read(max_bytes + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MeasureError("RPC request failed") from exc
    if len(raw) > max_bytes:
        raise MeasureError("RPC response too large")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MeasureError("RPC response was not JSON") from exc


def _check_address(addr: str) -> str:
    if not ADDRESS_RE.match(addr or ""):
        raise MeasureError("bad address")
    return addr.lower()


def _eth_call(url: str, to: str, data: str, timeout: float, transport: Transport) -> int:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "eth_call",
        "params": [{"to": to, "data": data}, "latest"],
    }
    reply = transport(url, payload, timeout)
    if not isinstance(reply, dict) or "error" in reply:
        raise MeasureError("RPC returned an error")
    result = reply.get("result")
    if not isinstance(result, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,64}", result):
        raise MeasureError("unexpected RPC result")
    return int(result, 16)


def _decimals(url: str, token: str, timeout: float, transport: Transport) -> int:
    value = _eth_call(url, token, SEL_DECIMALS, timeout, transport)
    if value > 77:
        raise MeasureError("token decimals look wrong")
    return value


def read_total_supply(url: str, token: str, timeout: float = 10.0, transport: Transport = _http_transport) -> float:
    token = _check_address(token)
    raw = _eth_call(url, token, SEL_TOTAL_SUPPLY, timeout, transport)
    return raw / (10 ** _decimals(url, token, timeout, transport))


def read_balance(
    url: str, token: str, holder: str, timeout: float = 10.0, transport: Transport = _http_transport
) -> float:
    token = _check_address(token)
    holder = _check_address(holder)
    data = SEL_BALANCE_OF + holder[2:].rjust(64, "0")
    raw = _eth_call(url, token, data, timeout, transport)
    return raw / (10 ** _decimals(url, token, timeout, transport))


def read_cap(url: str, token: str, timeout: float = 10.0, transport: Transport = _http_transport) -> float:
    """cap() on tokens that have a hard maximum. Fails on tokens without it."""
    token = _check_address(token)
    raw = _eth_call(url, token, SEL_CAP, timeout, transport)
    return raw / (10 ** _decimals(url, token, timeout, transport))


def read_native_balance(
    url: str, holder: str, decimals: int = 18, timeout: float = 10.0, transport: Transport = _http_transport
) -> float:
    holder = _check_address(holder)
    payload = {"jsonrpc": "2.0", "id": 1, "method": "eth_getBalance", "params": [holder, "latest"]}
    reply = transport(url, payload, timeout)
    if not isinstance(reply, dict) or "error" in reply:
        raise MeasureError("RPC returned an error")
    result = reply.get("result")
    if not isinstance(result, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,64}", result):
        raise MeasureError("unexpected RPC result")
    return int(result, 16) / (10 ** decimals)


def read_symbol(url: str, token: str, timeout: float = 10.0, transport: Transport = _http_transport) -> str:
    """symbol() of a token, as a string. Handles the usual string return and old bytes32 tokens."""
    token = _check_address(token)
    payload = {"jsonrpc": "2.0", "id": 1, "method": "eth_call", "params": [{"to": token, "data": SEL_SYMBOL}, "latest"]}
    reply = transport(url, payload, timeout)
    if not isinstance(reply, dict) or "error" in reply:
        raise MeasureError("RPC returned an error")
    result = reply.get("result")
    if not isinstance(result, str) or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2}){1,512}", result):
        raise MeasureError("unexpected RPC result")
    raw = bytes.fromhex(result[2:])
    try:
        if len(raw) == 32:  # bytes32 symbol
            text = raw.rstrip(b"\x00").decode("utf-8")
        else:
            offset = int.from_bytes(raw[0:32], "big")
            length = int.from_bytes(raw[offset:offset + 32], "big")
            if offset + 32 + length > len(raw) or length > 64:
                raise MeasureError("unexpected RPC result")
            text = raw[offset + 32:offset + 32 + length].decode("utf-8")
    except (UnicodeDecodeError, ValueError) as exc:
        raise MeasureError("unexpected RPC result") from exc
    return text.strip()
