"""Who a claim is about, and which on-chain addresses belong to them.

Three sources, all public:
- data/watchlist.json: projects listed by hand, with their token, and the
  treasury and burn addresses the project itself has published.
- The automatic list (autolist.py), rebuilt on every run from free public
  coin lists, with each contract checked on-chain before it is used.
- Token lists in the common JSON format ({"tokens": [{chainId, address,
  symbol, name}]}), from TOKEN_LIST_URLS.

Only contract addresses and addresses a project published as its own are ever
used. Addresses found in news text are never used, so no private person's
wallet is looked up or shown.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..models import CHAIN_RE, METRIC_REF_RE, address_fits_chain
from ..net import FetchError, GetBytes, get_bytes, get_json

CHAIN_IDS = {
    1: "ethereum", 10: "optimism", 56: "bsc", 137: "polygon", 8453: "base",
    42161: "arbitrum", 43114: "avalanche", 101: "solana", 728126428: "tron",
}
NATIVE_SYMBOLS = {
    "ethereum": "ETH", "optimism": "ETH", "arbitrum": "ETH", "base": "ETH", "bsc": "BNB",
    "polygon": "POL", "avalanche": "AVAX", "solana": "SOL", "tron": "TRX",
}
SYMBOL_RE = re.compile(r"^[A-Za-z0-9]{1,12}$")
MAX_LIST_BYTES = 25_000_000


@dataclass(frozen=True)
class Project:
    name: str
    symbol: str
    chain: str
    token: str | None
    aliases: tuple[str, ...] = ()
    treasury: tuple[str, ...] = ()
    burn: tuple[str, ...] = ()
    tvl_ref: str | None = None
    from_watchlist: bool = True
    auto: bool = False  # came from the automatic list, so its contract is checked on-chain before use

    def named_in(self, sentence: str) -> bool:
        return any(_word_in(n, sentence) for n in (self.name, *self.aliases) if len(n) >= 3)


def _word_in(name: str, sentence: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", sentence, re.IGNORECASE) is not None


def _addresses(values: Any, chain: str) -> tuple[str, ...]:
    if not isinstance(values, list):
        return ()
    out = []
    for v in values[:20]:
        if isinstance(v, str) and address_fits_chain(v, chain):
            out.append(v.lower() if v.startswith("0x") else v)
    return tuple(out)


def load_watchlist(path: Path) -> list[Project]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    projects = []
    for entry in data.get("projects", []):
        if not isinstance(entry, dict):
            continue
        chain = entry.get("chain", "")
        name, symbol = entry.get("name", ""), entry.get("symbol", "")
        if not (isinstance(chain, str) and CHAIN_RE.match(chain) and isinstance(name, str) and name.strip()
                and isinstance(symbol, str) and SYMBOL_RE.match(symbol)):
            raise ValueError(f"watchlist entry is missing a valid name, symbol or chain: {name!r}")
        token = entry.get("token")
        if token is not None and not (isinstance(token, str) and address_fits_chain(token, chain)):
            raise ValueError(f"watchlist token address doesn't fit chain {chain}: {name}")
        ref = entry.get("tvl_ref")
        if ref is not None and not (isinstance(ref, str) and METRIC_REF_RE.match(ref)):
            raise ValueError(f"watchlist tvl_ref is not valid: {name}")
        aliases = tuple(a for a in entry.get("aliases", []) if isinstance(a, str) and a.strip())[:10]
        projects.append(Project(
            name=name.strip()[:120], symbol=symbol, chain=chain,
            token=(token.lower() if token and token.startswith("0x") else token),
            aliases=aliases, treasury=_addresses(entry.get("treasury"), chain),
            burn=_addresses(entry.get("burn"), chain), tvl_ref=ref,
        ))
    return projects


def parse_token_list(data: Any) -> list[Project]:
    tokens = data.get("tokens") if isinstance(data, dict) else None
    if not isinstance(tokens, list):
        return []
    out = []
    for t in tokens[:100_000]:
        if not isinstance(t, dict):
            continue
        chain = CHAIN_IDS.get(t.get("chainId"))
        addr, sym, name = t.get("address"), t.get("symbol"), t.get("name")
        if not (chain and isinstance(addr, str) and isinstance(sym, str) and isinstance(name, str)):
            continue
        if not SYMBOL_RE.match(sym) or not address_fits_chain(addr, chain):
            continue
        out.append(Project(
            name=name.strip()[:120] or sym, symbol=sym, chain=chain,
            token=addr.lower() if addr.startswith("0x") else addr, from_watchlist=False,
        ))
    return out


def load_token_lists(urls: list[str], getter: GetBytes = get_bytes) -> tuple[list[Project], int]:
    out: list[Project] = []
    failed = 0
    for url in urls:
        try:
            out += parse_token_list(get_json(url, 30.0, MAX_LIST_BYTES, getter))
        except FetchError:
            failed += 1
    return out, failed


def listing_key(symbol: str, name: str) -> tuple[str, str]:
    return symbol.upper(), re.sub(r"[^a-z0-9]", "", name.lower())


@dataclass
class Registry:
    watchlist: list[Project] = field(default_factory=list)
    tokens: list[Project] = field(default_factory=list)
    tvl_protocols: list[dict[str, str]] = field(default_factory=list)
    verified: dict = field(default_factory=dict)  # on-chain contract checks already done this run
    # circulating supply from two listings, by listing_key: {"first", "second", "links"}
    circulating: dict = field(default_factory=dict)

    def listed_circulating(self, project: Project) -> dict | None:
        return self.circulating.get(listing_key(project.symbol, project.name))

    def project_for(self, symbol: str | None, sentence: str) -> Project | None:
        """The one project the sentence is about, or None when it isn't clear."""
        named = [p for p in self.watchlist if p.named_in(sentence)]
        if symbol:
            by_symbol = [p for p in self.watchlist if p.symbol.upper() == symbol.upper()]
            hits = [p for p in by_symbol if p in named] or by_symbol
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                return None
        elif len(named) == 1:
            return named[0]
        if not symbol:
            return None
        listed = {(p.chain, p.token): p for p in self.tokens if p.symbol.upper() == symbol.upper()}
        options = list(listed.values())
        if len(options) > 1:
            options = [p for p in options if p.named_in(sentence)]
        return options[0] if len(options) == 1 else None

    def named_project(self, sentence: str) -> Project | None:
        """The one watchlist project named in the sentence by name or alias."""
        named = [p for p in self.watchlist if p.named_in(sentence)]
        return named[0] if len(named) == 1 else None

    def token_on_chain(self, symbol: str, chain: str) -> Project | None:
        hits = {p.token: p for p in self.watchlist + self.tokens if p.chain == chain and p.symbol == symbol and p.token}
        return next(iter(hits.values())) if len(hits) == 1 else None

    def tvl_ref_for(self, sentence: str) -> tuple[str, str] | None:
        """(protocol reference, display name) for the one protocol named in the sentence."""
        named = [p for p in self.watchlist if p.tvl_ref and p.named_in(sentence)]
        if len(named) == 1:
            return named[0].tvl_ref, named[0].name
        if named:
            return None
        hits = {}
        for proto in self.tvl_protocols:
            if len(proto["name"]) >= 4 and _word_in(proto["name"], sentence):
                hits[proto["slug"]] = proto["name"]
        # Drop names that are part of a longer matched name ("Aave" inside "Aave V3").
        names = list(hits.items())
        keep = {s: n for s, n in names if not any(n != other and n.lower() in other.lower() for _, other in names)}
        return next(iter(keep.items())) if len(keep) == 1 else None
