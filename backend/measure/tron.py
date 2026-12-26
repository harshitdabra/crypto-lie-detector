"""Tron address helpers. Tron's JSON-RPC accepts the same calls as EVM chains
once a base58 address (T...) is turned into its 20-byte hex form."""

from __future__ import annotations

import hashlib
import re

_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
TRON_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")
HEX_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


class TronAddressError(ValueError):
    pass


def _b58decode(text: str) -> bytes:
    num = 0
    for ch in text:
        idx = _ALPHABET.find(ch)
        if idx < 0:
            raise TronAddressError("bad character")
        num = num * 58 + idx
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    pad = len(text) - len(text.lstrip("1"))
    return b"\x00" * pad + raw


def _b58encode(raw: bytes) -> str:
    num = int.from_bytes(raw, "big")
    out = ""
    while num:
        num, rem = divmod(num, 58)
        out = _ALPHABET[rem] + out
    pad = len(raw) - len(raw.lstrip(b"\x00"))
    return "1" * pad + out


def to_hex(address: str) -> str:
    """T... or 0x... -> 0x + 40 hex characters (lower case)."""
    if HEX_RE.match(address):
        return address.lower()
    if not TRON_RE.match(address):
        raise TronAddressError("not a Tron address")
    raw = _b58decode(address)
    if len(raw) != 25 or raw[0] != 0x41:
        raise TronAddressError("not a Tron address")
    body, checksum = raw[:21], raw[21:]
    if hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4] != checksum:
        raise TronAddressError("Tron address checksum is wrong")
    return "0x" + body[1:].hex()


def from_hex(address: str) -> str:
    """0x + 40 hex -> T... (used in tests and for showing addresses)."""
    if not HEX_RE.match(address):
        raise TronAddressError("not a hex address")
    body = b"\x41" + bytes.fromhex(address[2:])
    checksum = hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4]
    return _b58encode(body + checksum)
