"""Largest holders of EVM tokens, added up from each token's own transfer records.

The first time a token is seen, its transfer history is read from a free public node a block range at a
time, and every account's balance is added up. The work is saved between runs, so a long history is
finished over several days, and later runs only read the transfers since the last block read.

A result is only shown when it checks out on-chain: all balances together must come to the total
supply, and each of the 10 largest balances must match what two separate nodes report for that account.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import Settings
from ..measure.dispatch import Readers
from ..measure.evm import SEL_BALANCE_OF, SEL_TOTAL_SUPPLY, MeasureError

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"  # secret-scan: allow (public event topic, keccak of Transfer(address,address,uint256))
ZERO = "0x" + "0" * 40
BURN = frozenset({ZERO, "0x000000000000000000000000000000000000dead"})
CHAINS = ("ethereum", "bsc", "base", "arbitrum", "polygon", "optimism", "avalanche")
# Blocks kept back from the newest one, so a reorganised block is never counted.
SAFE_LAG = {"polygon": 256, "bsc": 30}
DEFAULT_LAG = 30
ISSUER_BACKED = frozenset({"USDT", "USDC", "BUSD", "DAI", "XAUT", "PAXG", "TUSD", "USDP", "FDUSD", "PYUSD"})

MAX_LOGS = 3_000_000       # transfers read for one token before it is left out
MAX_HOLDERS = 400_000      # accounts kept for one token before it is left out
SUPPLY_AGREE_PCT = 0.5     # balances added up against the contract's total supply
BALANCE_AGREE_PCT = 1.0    # one large balance against the same account read on-chain
START_RANGE, MIN_RANGE, MAX_RANGE = 50_000, 50, 2_000_000
ADDRESS_RE = re.compile(r"^0x[0-9a-f]{40}$")
TOPIC_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


@dataclass
class HolderReport:
    ready: int = 0
    reading: int = 0
    left_out: Counter = field(default_factory=Counter)
    transfers_read: int = 0

    def lines(self) -> list[str]:
        out = [f"largest holders shown (EVM, from transfer records): {self.ready}",
               f"tokens whose transfer history is still being read: {self.reading}",
               f"transfers read this run: {self.transfers_read}"]
        out += [f"largest holders left out ({why}): {n}" for why, n in sorted(self.left_out.items())]
        return out


# -- saved work -------------------------------------------------------------------

def _path(state_dir: Path, chain: str, token: str) -> Path:
    return state_dir / f"{chain}-{token.lower()}.json.gz"


def load_state(state_dir: Path, chain: str, token: str) -> dict[str, Any]:
    p = _path(state_dir, chain, token)
    try:
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("balances"), dict):
            data["balances"] = {k: int(v) for k, v in data["balances"].items()}
            return data
    except (OSError, ValueError):
        pass
    return {"status": "new", "balances": {}, "logs": 0, "rescans": 0}


def save_state(state_dir: Path, chain: str, token: str, state: dict[str, Any]) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = _path(state_dir, chain, token).with_suffix(".tmp")
    data = {**state, "balances": {k: str(v) for k, v in state["balances"].items()}}
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    os.replace(tmp, _path(state_dir, chain, token))


# -- node calls -------------------------------------------------------------------

def _result(reply: Any) -> Any:
    if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
        raise MeasureError("RPC returned an error")
    return reply["result"]


def _call(readers: Readers, url: str, method: str, params: list, timeout: float, logs: bool = False) -> Any:
    transport = readers.logs if logs else readers.rpc
    return _result(transport(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout))


def _int(value: Any) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,64}", value):
        raise MeasureError("unexpected RPC result")
    return int(value, 16)


def latest_block(readers: Readers, url: str, timeout: float) -> int:
    return _int(_call(readers, url, "eth_blockNumber", [], timeout))


def first_block(readers: Readers, url: str, token: str, latest: int, timeout: float) -> int:
    """The block the contract was created in, found by halving; 0 when the node keeps no old state."""
    lo, hi = 0, latest
    try:
        while lo < hi:
            mid = (lo + hi) // 2
            code = _call(readers, url, "eth_getCode", [token, hex(mid)], timeout)
            if isinstance(code, str) and len(code) > 2:
                hi = mid
            else:
                lo = mid + 1
    except MeasureError:
        return 0
    return lo


def _raw(readers: Readers, url: str, token: str, data: str, timeout: float) -> int:
    return _int(_call(readers, url, "eth_call", [{"to": token, "data": data}, "latest"], timeout))


def _two(readers: Readers, urls: list[str], token: str, data: str, timeout: float) -> int:
    """One figure read from the first two nodes; both must answer and agree within BALANCE_AGREE_PCT."""
    values = [_raw(readers, url, token, data, timeout) for url in urls[:2]]
    if len(values) < 2:
        raise MeasureError("a second node is needed")
    a, b = values
    high = max(a, b)
    if high and abs(a - b) / high * 100 > BALANCE_AGREE_PCT:
        raise MeasureError("nodes disagree")
    return a


# -- reading transfers -------------------------------------------------------------

def apply_logs(balances: dict[str, int], logs: list[Any]) -> int:
    """Add a page of Transfer records to the balances. Returns how many were used."""
    used = 0
    for log in logs:
        if not isinstance(log, dict) or log.get("removed"):
            continue
        topics = log.get("topics")
        data = log.get("data")
        # ERC-20 transfers have exactly three topics; NFT transfers put the token id in a fourth.
        if not isinstance(topics, list) or len(topics) != 3 or not all(isinstance(t, str) and TOPIC_RE.match(t) for t in topics):
            continue
        if not isinstance(data, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,64}", data):
            continue
        value = int(data, 16)
        src, dst = "0x" + topics[1][-40:].lower(), "0x" + topics[2][-40:].lower()
        if value:
            if src != ZERO:
                left = balances.get(src, 0) - value
                if left:
                    balances[src] = left
                else:
                    balances.pop(src, None)
            if dst != ZERO:
                balances[dst] = balances.get(dst, 0) + value
        used += 1
    return used


def scan(readers: Readers, url: str, token: str, state: dict[str, Any], until: int, deadline: float,
         timeout: float) -> int:
    """Read transfers from state["next_block"] up to `until`, changing the range size to suit the node."""
    read = 0
    size = int(state.get("range") or START_RANGE)
    ceiling = int(state.get("ceiling") or MAX_RANGE)  # largest range this node has accepted
    while state["next_block"] <= until and time.monotonic() < deadline:
        start = state["next_block"]
        end = min(start + size - 1, until)
        try:
            logs = _call(readers, url, "eth_getLogs",
                         [{"address": token, "topics": [TRANSFER_TOPIC], "fromBlock": hex(start), "toBlock": hex(end)}],
                         max(timeout, 30.0), logs=True)
            if not isinstance(logs, list):
                raise MeasureError("unexpected RPC result")
        except MeasureError:
            if size <= MIN_RANGE:
                raise
            ceiling = max(MIN_RANGE, size - 1)
            state["ceiling"] = ceiling
            size = max(MIN_RANGE, size // 4)
            continue
        read += apply_logs(state["balances"], logs)
        state["logs"] = state.get("logs", 0) + len(logs)
        state["next_block"] = end + 1
        if len(logs) < 2_000:
            size = min(ceiling, size * 2)
        elif len(logs) > 8_000:
            size = max(MIN_RANGE, size // 2)
        state["range"] = size
        if state["logs"] > MAX_LOGS or len(state["balances"]) > MAX_HOLDERS:
            break
    return read


# -- checking and showing ----------------------------------------------------------

def _kind(readers: Readers, url: str, address: str, timeout: float) -> str:
    try:
        code = _call(readers, url, "eth_getCode", [address, "latest"], timeout)
    except MeasureError:
        return "unknown"
    return "contract" if isinstance(code, str) and len(code) > 2 else "wallet"


def check(readers: Readers, urls: list[str], token: str, state: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Top 10 holders if the added-up balances match the chain, else a reason they don't."""
    supply = _two(readers, urls, token, SEL_TOTAL_SUPPLY, timeout)
    if supply <= 0:
        return {"reason": "the contract reports no supply"}
    balances = state["balances"]
    added = sum(balances.values())
    if abs(added - supply) / supply * 100 > SUPPLY_AGREE_PCT:
        return {"reason": "balances from transfers don't add up to the total supply"}
    burned = sum(v for a, v in balances.items() if a in BURN)
    counted = supply - burned
    if counted <= 0:
        return {"reason": "the contract reports no supply"}
    top = sorted(((v, a) for a, v in balances.items() if a not in BURN and v > 0), reverse=True)[:10]
    holders = []
    for value, addr in top:
        onchain = _two(readers, urls, token, SEL_BALANCE_OF + addr[2:].rjust(64, "0"), timeout)
        high = max(onchain, value)
        if high and abs(onchain - value) / high * 100 > BALANCE_AGREE_PCT:
            return {"reason": "a large balance didn't match the chain", "mismatch": True}
        holders.append({"address": addr, "pct": round(onchain / counted * 100, 4),
                        "kind": _kind(readers, urls[0], addr, timeout)})
    return {"holders": holders, "top10_pct": round(min(sum(h["pct"] for h in holders), 100.0), 2)}


def _left_out(row: dict[str, Any]) -> str | None:
    if row.get("symbol", "").upper() in ISSUER_BACKED:
        return "issuer-backed token"
    price = (row.get("market") or {}).get("price")
    if isinstance(price, (int, float)) and math.isfinite(price) and 0.985 <= price <= 1.015:
        return "stablecoin"
    return None


NOTES = {
    "issuer-backed token": "Largest holders are not listed for issuer-backed tokens, whose supply moves with deposits and redemptions.",
    "stablecoin": "Largest holders are not listed for stablecoins, whose supply moves with deposits and redemptions.",
    "too many transfers": "Largest holders are not listed: this token has more transfers than free public nodes can read.",
    "too many holders": "Largest holders are not listed: this token has more holders than the free storage used here can keep.",
    "balances from transfers don't add up to the total supply":
        "Largest holders are not listed: this token changes balances without transfer records, so they can't be added up.",
}


def update_token(row: dict[str, Any], settings: Settings, readers: Readers, state_dir: Path, deadline: float,
                 now: datetime, report: HolderReport) -> None:
    chain, token = row["chain"], row["token_address"].lower()
    why = _left_out(row)
    if why:
        row["holders_note"] = NOTES[why]
        report.left_out[why] += 1
        return
    urls = settings.rpc_urls_for(chain)
    if len(urls) < 2:
        report.left_out["no second node"] += 1
        return
    timeout = settings.rpc_timeout_seconds
    state = load_state(state_dir, chain, token)
    was_ready = state.get("status") == "ready"
    until: int | None = None
    if state.get("status") == "left_out":
        reason = state.get("reason", "")
        row["holders_note"] = NOTES.get(reason, "Largest holders are not listed for this token.")
        report.left_out[reason] += 1
        return
    try:
        latest = latest_block(readers, urls[0], timeout)
        until = latest - SAFE_LAG.get(chain, DEFAULT_LAG)
        if state.get("status") == "new":
            state.update(start_block=first_block(readers, urls[0], token, until, timeout), status="reading")
            state["next_block"] = state["start_block"]
        for url in urls[:2]:  # the second node takes over if the first one won't give transfer records
            try:
                report.transfers_read += scan(readers, url, token, state, until, deadline, timeout)
                break
            except MeasureError:
                state.pop("ceiling", None)
                state["range"] = START_RANGE
    except MeasureError:
        pass  # kept as it is and picked up again next run
    if state.get("logs", 0) > MAX_LOGS or len(state["balances"]) > MAX_HOLDERS:
        reason = "too many transfers" if state.get("logs", 0) > MAX_LOGS else "too many holders"
        state.update(status="left_out", reason=reason, balances={})
        save_state(state_dir, chain, token, state)
        row["holders_note"] = NOTES[reason]
        report.left_out[reason] += 1
        return
    caught_up = until is not None and state.get("next_block", 0) > until
    if not caught_up and not was_ready:
        save_state(state_dir, chain, token, state)
        start, nxt = state.get("start_block", 0), state.get("next_block", 0)
        share = (nxt - start) / max(1, until - start) * 100 if until is not None else 0.0
        row["holders_note"] = f"Largest holders will show once this token's transfer history is read ({min(share, 99):.0f}% done)."
        report.reading += 1
        return
    try:
        result = check(readers, urls, token, state, timeout)
    except MeasureError:
        result = {"reason": "the chain couldn't be read to check them"}
    if "holders" in result:
        state["status"] = "ready"
        save_state(state_dir, chain, token, state)
        row.update(top10_pct=result["top10_pct"], top_holders=result["holders"],
                   holders_as_of=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   holders_block=state.get("next_block", 1) - 1, holders_note="")
        report.ready += 1
        return
    if result.get("mismatch") and state.get("rescans", 0) < 1:
        state.update(status="new", balances={}, logs=0, rescans=state.get("rescans", 0) + 1)
        save_state(state_dir, chain, token, state)
        row["holders_note"] = "Largest holders will show once this token's transfer history is read again."
        report.reading += 1
        return
    reason = result["reason"]
    if reason in NOTES:
        state.update(status="left_out", reason=reason, balances={})
        row["holders_note"] = NOTES[reason]
    else:
        row["holders_note"] = "Largest holders couldn't be checked against the chain on this run."
    save_state(state_dir, chain, token, state)
    report.left_out[reason] += 1


def update(rows: list[dict[str, Any]], settings: Settings, readers: Readers, state_dir: Path, budget_seconds: float,
           now: datetime) -> HolderReport:
    """Fill top holders on EVM token watch rows, one worker per chain, within the time budget."""
    report = HolderReport()
    deadline = time.monotonic() + budget_seconds
    by_chain: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("chain") in CHAINS and ADDRESS_RE.match(str(row.get("token_address", "")).lower()):
            by_chain.setdefault(row["chain"], []).append(row)

    def order(row: dict[str, Any]) -> tuple[int, str]:
        status = load_state(state_dir, row["chain"], row["token_address"]).get("status")
        return ({"ready": 0, "reading": 1}.get(status, 2), row["token_address"].lower())

    def one_chain(chain_rows: list[dict[str, Any]]) -> HolderReport:
        part = HolderReport()
        for row in sorted(chain_rows, key=order):
            update_token(row, settings, readers, state_dir, deadline, now, part)
        return part

    if by_chain:
        with ThreadPoolExecutor(max_workers=len(by_chain)) as pool:
            for part in pool.map(one_chain, by_chain.values()):
                report.ready += part.ready
                report.reading += part.reading
                report.transfers_read += part.transfers_read
                report.left_out.update(part.left_out)
    return report
