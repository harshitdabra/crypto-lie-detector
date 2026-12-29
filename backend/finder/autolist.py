"""A watchlist that fills itself on every run, so no project has to be added by hand.

Two free public lists from a market-data service, set as https addresses:
- TOP_COINS_URLS: coins ranked by market value ([{"id", "symbol", "name"}, ...]),
  one address per page.
- COIN_PLATFORMS_URL: every coin with its contract address on each chain
  ([{"id", "symbol", "name", "platforms": {chain: address}}, ...]).

Rules, so an address is only used when it can be trusted:
- Only coins that live on exactly one chain are taken. For a coin spread over
  several chains, the supply on one chain is not the whole supply.
- The address must be valid for that chain.
- Before a claim is measured, the contract itself is checked on-chain (its
  symbol must match, or for Solana the mint must exist). See verify_contract.
- Coins in the top list count as listed projects (high confidence possible).
  Other coins can still be matched to a claim, but only with lower
  confidence, so their results stay private.
- A project in data/watchlist.json always wins over an automatic entry.
"""

from __future__ import annotations

import re
import time
from typing import Any

from ..config import Settings
from ..measure import evm, solana
from ..measure.dispatch import Readers, _evm_address
from ..measure.evm import MeasureError
from ..models import address_fits_chain
from ..net import FetchError, GetBytes, get_bytes, get_json
from .registry import SYMBOL_RE, Project

# Platform names used by the market-data lists, mapped to the chain names used here.
PLATFORM_CHAINS = {
    "ethereum": "ethereum",
    "solana": "solana",
    "tron": "tron",
    "binance-smart-chain": "bsc",
    "base": "base",
    "arbitrum-one": "arbitrum",
    "polygon-pos": "polygon",
    "optimistic-ethereum": "optimism",
    "avalanche": "avalanche",
}
MAX_CHAINS = 6
MAX_TOP_BYTES = 5_000_000
MAX_PLATFORMS_BYTES = 40_000_000
NAME_RE = re.compile(r"^[^\x00-\x1f<>]{2,80}$")


def _single_chain(platforms: Any) -> tuple[str, str] | None:
    """(chain, address) for a coin that lives on exactly one chain, else None."""
    if not isinstance(platforms, dict):
        return None
    filled = {k: v for k, v in platforms.items() if isinstance(k, str) and k and isinstance(v, str) and v.strip()}
    if len(filled) != 1:
        return None
    (platform, address), = filled.items()
    chain = PLATFORM_CHAINS.get(platform)
    address = address.strip()
    if chain is None or not address_fits_chain(address, chain):
        return None
    if chain == "tron" and not address.startswith("T"):
        return None
    return chain, (address.lower() if address.startswith("0x") else address)


def multi_chain(top_ids: list[str], platforms: Any, top_size: int) -> dict[str, list[tuple[str, str]]]:
    """Top coins spread over two or more chains, each one supported here: id -> [(chain, address)].

    A coin with any contract on a chain that isn't supported is left out, because its supply
    can't be added up in full.
    """
    if not isinstance(platforms, list):
        return {}
    top = set(top_ids[:top_size])
    out: dict[str, list[tuple[str, str]]] = {}
    for coin in platforms[:100_000]:
        if not isinstance(coin, dict) or coin.get("id") not in top or not isinstance(coin.get("platforms"), dict):
            continue
        filled = {k: v.strip() for k, v in coin["platforms"].items()
                  if isinstance(k, str) and k and isinstance(v, str) and v.strip()}
        if not 2 <= len(filled) <= MAX_CHAINS:
            continue
        pairs = []
        for platform, address in filled.items():
            chain = PLATFORM_CHAINS.get(platform)
            if chain is None or not address_fits_chain(address, chain) or (chain == "tron" and not address.startswith("T")):
                pairs = []
                break
            pairs.append((chain, address.lower() if address.startswith("0x") else address))
        if pairs and len({c for c, _ in pairs}) == len(pairs):
            out[coin["id"]] = sorted(pairs)
    return out


def parse_top(data: Any) -> list[str]:
    """Coin ids from a ranked list, best first."""
    if not isinstance(data, list):
        return []
    return [c["id"] for c in data[:1000] if isinstance(c, dict) and isinstance(c.get("id"), str)]


def build_projects(top_ids: list[str], platforms: Any, top_size: int) -> list[Project]:
    """Projects from the platforms list. Coins in the first top_size of top_ids are listed projects."""
    if not isinstance(platforms, list):
        return []
    top = set(top_ids[:top_size])
    out: list[Project] = []
    for coin in platforms[:100_000]:
        if not isinstance(coin, dict):
            continue
        cid, sym, name = coin.get("id"), coin.get("symbol"), coin.get("name")
        if not (isinstance(cid, str) and isinstance(sym, str) and isinstance(name, str)):
            continue
        if not SYMBOL_RE.match(sym) or not NAME_RE.match(name.strip()):
            continue
        found = _single_chain(coin.get("platforms"))
        if found is None:
            continue
        chain, address = found
        out.append(Project(
            name=name.strip(), symbol=sym.upper(), chain=chain, token=address,
            aliases=(cid,) if cid.replace("-", " ") != name.strip().lower() else (),
            from_watchlist=cid in top, auto=True,
        ))
    return out


def merge(hand: list[Project], auto: list[Project]) -> tuple[list[Project], list[Project]]:
    """(watchlist, extra tokens). Hand entries win; a symbol held by a hand entry is never added again."""
    taken_symbols = {p.symbol.upper() for p in hand}
    taken_tokens = {(p.chain, p.token) for p in hand if p.token}
    listed = list(hand)
    extra: list[Project] = []
    for p in auto:
        if p.symbol.upper() in taken_symbols or (p.chain, p.token) in taken_tokens:
            continue
        (listed if p.from_watchlist else extra).append(p)
    return listed, extra


def fetch_lists(top_urls: list[str], platforms_url: str | None,
                getter: GetBytes = get_bytes, pause: float = 0.0) -> tuple[list[dict], Any, int]:
    """(ranked rows, platforms list or None, how many lists failed to load)."""
    failed = 0
    rows: list[dict] = []
    platforms = None
    if platforms_url:  # the biggest list first, while the free rate limit is still fresh
        platforms = _get_with_retry(platforms_url, 60.0, MAX_PLATFORMS_BYTES, getter, pause)
        if platforms is None:
            failed += 1
    for i, url in enumerate(top_urls):
        if pause and (i or platforms_url):
            time.sleep(pause)  # free lists allow only a few calls a minute
        data = _get_with_retry(url, 30.0, MAX_TOP_BYTES, getter, pause)
        if data is None:
            failed += 1
            continue
        if isinstance(data, list):
            rows += [r for r in data[:1000] if isinstance(r, dict)]
    return rows, platforms, failed


def _get_with_retry(url: str, timeout: float, max_bytes: int, getter: GetBytes, pause: float, tries: int = 3) -> Any:
    """A free list can refuse for a short while when it is busy, so wait longer each time and try again."""
    for attempt in range(tries):
        try:
            return get_json(url, timeout, max_bytes, getter)
        except FetchError:
            if attempt + 1 < tries and pause:
                time.sleep(pause * 4 * (attempt + 1))
    return None


def load(top_urls: list[str], platforms_url: str | None, top_size: int,
         getter: GetBytes = get_bytes) -> tuple[list[Project], int]:
    """Automatic projects and how many of the lists failed to load."""
    rows, platforms, failed = fetch_lists(top_urls, platforms_url, getter)
    if platforms is None:
        return [], failed
    return build_projects(parse_top(rows), platforms, top_size), failed


def verify_contract(project: Project, settings: Settings, readers: Readers, cache: dict | None = None) -> bool:
    """Check on-chain that an automatic entry's address is really that token. Hand entries always pass."""
    if not project.auto:
        return True
    key = (project.chain, project.token)
    if cache is not None and key in cache:
        return cache[key]
    ok = False
    for url in settings.rpc_urls_for(project.chain) if project.token else []:
        try:
            if project.chain == "solana":
                ok = solana.read_total_supply(url, project.token, settings.rpc_timeout_seconds, readers.rpc) > 0
            else:
                symbol = evm.read_symbol(url, _evm_address(project.chain, project.token),
                                         settings.rpc_timeout_seconds, readers.rpc)
                ok = symbol.upper() == project.symbol.upper()
            break  # the endpoint answered; its answer stands
        except MeasureError:
            continue  # try the next endpoint
    if cache is not None:
        cache[key] = ok
    return ok
