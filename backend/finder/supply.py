"""Daily supply check: listed supply against the token contract, no news needed.

For every top coin that lives on one chain, two public market-data listings
give a maximum supply and a total supply. When both listings agree with each
other (within 1%), that figure is compared with the total supply read straight
from the token contract. Only one kind of gap is saved: the contract's total supply is above the
maximum supply both listings show. A gap against the listed total supply is
counted but never saved, because listings count burned, locked and unissued
tokens in different ways.

Each number is checked against a second source before anything is saved: the
listed figure against a second listing, and the contract (its symbol) on-chain.
The site then reads the contract again on a later day before a gap can go
public (see autopublish.py). The wording only compares numbers.

Sources, set as https addresses:
- TOP_COINS_URLS: ranked coins with "id", "symbol", "name", "total_supply" and
  "max_supply" (the same list the self-filling watchlist uses).
- SUPPLY_CHECK_URL: a second listing, a list of coins with "id", "symbol",
  "name", "total_supply" and "max_supply". Each coin's own record is at
  SUPPLY_CHECK_URL/<id>, which is used as its evidence link.
"""

from __future__ import annotations

import math
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..config import Settings
from ..measure.dispatch import NotMeasurable, Readers, measure
from ..measure.evm import MeasureError
from ..verdict import compute_verdict, MATCHES
from .autolist import verify_contract
from .pipeline import CHAIN_NAMES, claim_slug, fmt, summary_text
from .registry import Project, listing_key

AGREE_PCT = 1.0
# Standard burn addresses. Listings usually leave out tokens sent there; a contract's total supply counts them.
BURN_ADDRESSES = ("0x000000000000000000000000000000000000dead", "0x0000000000000000000000000000000000000000")
FAR_BELOW = 0.5  # contract supply under half the listing: most likely an old or bridged copy of the token
MARKETS_PATH = re.compile(r"^(https://[^?#]+?)/coins/markets(?:[?#].*)?$")


@dataclass(frozen=True)
class Listing:
    id: str
    symbol: str
    name: str
    total: float | None
    max: float | None


@dataclass
class Finding:
    """One comparison, saved or not. Used for counts and for a private survey file."""
    symbol: str
    name: str
    chain: str
    kind: str
    listed: float
    onchain: float
    gap_pct: float | None
    verdict: str
    links: list[str] = field(default_factory=list)
    token: str = ""
    contracts: list = field(default_factory=list)  # [{"chain", "address", "link"}]


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value > 0 else None


def _key(symbol: str, name: str) -> tuple[str, str]:
    return listing_key(symbol, name)


def parse_listings(rows: Any) -> list[Listing]:
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        cid, sym, name = r.get("id"), r.get("symbol"), r.get("name")
        if not (isinstance(cid, str) and isinstance(sym, str) and isinstance(name, str) and cid and sym and name):
            continue
        out.append(Listing(cid, sym.upper(), name.strip(), _num(r.get("total_supply")), _num(r.get("max_supply"))))
    return out


def index_second(rows: Any) -> dict[tuple[str, str], Listing]:
    """Second listing by (symbol, name). A pair that appears twice is dropped as unclear."""
    seen: dict[tuple[str, str], Listing | None] = {}
    for item in parse_listings(rows):
        k = _key(item.symbol, item.name)
        seen[k] = None if k in seen else item
    return {k: v for k, v in seen.items() if v is not None}


def agree(a: float | None, b: float | None) -> float | None:
    """The first figure, if both exist and are within AGREE_PCT of each other."""
    if a is None or b is None:
        return None
    return a if abs(a - b) / max(a, b) * 100 <= AGREE_PCT else None


def expand_pages(urls: list[str], size: int) -> list[str]:
    """One ranked-list address with page=1 and per_page=N becomes enough pages to cover size coins."""
    if len(urls) != 1:
        return urls
    url = urls[0]
    per = re.search(r"[?&]per_page=(\d+)", url)
    if not per or not re.search(r"[?&]page=1(?:&|$)", url) or int(per.group(1)) <= 0:
        return urls
    pages = max(1, min(8, math.ceil(size / int(per.group(1)))))
    return [re.sub(r"([?&])page=1(?=&|$)", rf"\g<1>page={n}", url) for n in range(1, pages + 1)]


def market_index(rows: Any) -> dict[tuple[str, str], dict[str, Any]]:
    """Market context from the ranked list, by (symbol, name): rank, price, market cap and supply."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("symbol"), str) or not isinstance(r.get("name"), str):
            continue
        rank = r.get("market_cap_rank")
        change = r.get("price_change_percentage_24h")
        market = {
            "rank": rank if isinstance(rank, int) and not isinstance(rank, bool) and 1 <= rank <= 100_000 else None,
            "price": _num(r.get("current_price")),
            "market_cap": _num(r.get("market_cap")),
            "fdv": _num(r.get("fully_diluted_valuation")),
            "circulating": _num(r.get("circulating_supply")),
            "total": _num(r.get("total_supply")),
            "max": _num(r.get("max_supply")),
            "change_24h": (float(change) if isinstance(change, (int, float)) and not isinstance(change, bool)
                           and math.isfinite(change) and -100 <= change <= 100_000 else None),
        }
        out.setdefault(_key(r["symbol"].upper(), r["name"].strip()), {k: v for k, v in market.items() if v is not None})
    return out


def with_market(rows: list[dict[str, Any]], index: dict[tuple[str, str], dict[str, Any]]) -> list[dict[str, Any]]:
    """Each row with its market context added, where the ranked list has the token."""
    for r in rows:
        m = index.get(_key(r["symbol"].upper(), r["name"]))
        if m:
            r["market"] = m
    return rows


def board_rows(findings: list[Finding], today: date) -> list[dict[str, Any]]:
    """Rows for the public verified-supply board: tokens whose contract supply matches what both listings show.

    A token is listed when its supply is within the listed maximum, or (with no maximum listed) within
    the match limit of the listed total. Any gap keeps the token off the board.
    """
    by_token: dict[tuple[str, str], dict[str, Finding]] = {}
    for f in findings:
        by_token.setdefault((f.chain, f.token), {})[f.kind] = f
    rows = []
    for (chain, token), kinds in by_token.items():
        if not token or any(f.verdict != MATCHES for f in kinds.values()):
            continue
        mx, tot = kinds.get("max_supply"), kinds.get("total_supply")
        first = mx or tot
        contracts = [c for c in first.contracts if c.get("address")][:8]
        explorer = contracts[0]["link"] if len(contracts) == 1 and contracts[0].get("link") else None
        rows.append({
            "symbol": first.symbol[:20],
            "name": first.name[:120],
            "chain": chain,
            "token_address": token,
            "listed_max": mx.listed if mx else None,
            "listed_total": tot.listed if tot else None,
            "contract_supply": mx.onchain if mx else tot.onchain,
            "status": "within_max" if mx else "matches_total",
            "links": (first.links[:2] + [explorer]) if explorer else first.links[:2],
            "contracts": contracts,
            "checked_on": today.isoformat(),
        })
    rows.sort(key=lambda r: (r["name"].lower(), r["chain"]))
    return rows


def circulating_index(top_rows: Any, second_rows: Any, top_urls: list[str], second_base: str) -> dict:
    """Circulating supply each listing shows, for coins found once in both, with links to both records."""
    second: dict[tuple[str, str], dict | None] = {}
    for r in second_rows if isinstance(second_rows, list) else []:
        if isinstance(r, dict) and isinstance(r.get("symbol"), str) and isinstance(r.get("name"), str):
            k = _key(r["symbol"], r["name"].strip())
            second[k] = None if k in second else r
    out: dict[tuple[str, str], dict] = {}
    seen: set[tuple[str, str]] = set()
    for r in top_rows if isinstance(top_rows, list) else []:
        if not (isinstance(r, dict) and isinstance(r.get("symbol"), str) and isinstance(r.get("name"), str)
                and isinstance(r.get("id"), str)):
            continue
        k = _key(r["symbol"], r["name"].strip())
        if k in seen:
            out.pop(k, None)
            continue
        seen.add(k)
        other = second.get(k)
        first_fig, second_fig = _num(r.get("circulating_supply")), _num((other or {}).get("circulating_supply"))
        if other is None or first_fig is None or second_fig is None or not isinstance(other.get("id"), str):
            continue
        links = [link for link in (coin_link(top_urls, r["id"]), second_link(second_base, other["id"])) if link]
        out[k] = {"first": first_fig, "second": second_fig, "links": links}
    return out


def coin_link(top_urls: list[str], coin_id: str) -> str | None:
    """Per-coin record in the first listing, from the ranked-list address."""
    for url in top_urls:
        m = MARKETS_PATH.match(url)
        if m:
            return f"{m.group(1)}/coins/{coin_id}"
    return None


def second_link(base: str, coin_id: str) -> str:
    return f"{base.rstrip('/')}/{coin_id}"


def _project_for(listing: Listing, projects: dict[tuple[str, str], Project]) -> Project | None:
    return projects.get(_key(listing.symbol, listing.name))


def _read_supply(project: Project, settings: Settings, readers: Readers) -> float:
    metric = "spl_total_supply" if project.chain == "solana" else "erc20_total_supply"
    return measure({"metric": metric, "chain": project.chain, "token_address": project.token}, settings, readers)


def _burned(project: Project, settings: Settings, readers: Readers) -> float:
    if project.chain in ("solana", "tron"):  # on Solana a burn lowers the supply itself
        return 0.0
    total = 0.0
    for addr in BURN_ADDRESSES:
        try:
            total += measure({"metric": "erc20_balance", "chain": project.chain, "token_address": project.token,
                              "holder_address": addr}, settings, readers)
        except (NotMeasurable, MeasureError):
            pass
    return total


def check(
    top_rows: list[dict],
    second_rows: Any,
    projects: list[Project],
    settings: Settings,
    readers: Readers,
    today: date,
    top_urls: list[str],
    second_base: str,
    cache: dict | None = None,
    multi: dict[str, list[tuple[str, str]]] | None = None,
    workers: int = 1,
) -> tuple[list[dict[str, Any]], list[Finding], dict[str, int]]:
    """(claim payloads for the gaps, every comparison made, skip counts).

    Single-chain tokens can produce a saved gap (supply above the listed maximum). Tokens spread over
    several chains are added up across every chain; bridged copies can be counted twice, so for them a
    gap is never saved and only a match is used (for the verified-supply board).
    """
    cache = {} if cache is None else cache
    multi = multi or {}
    second = index_second(second_rows)
    by_key = {_key(p.symbol, p.name): p for p in projects if p.auto and p.from_watchlist and p.token}

    def one(listing: Listing) -> tuple[list[dict[str, Any]], list[Finding], list[str]]:
        project = _project_for(listing, by_key)
        contracts = multi.get(listing.id)
        if project is None and not contracts:
            return [], [], ["not on a supported chain"]
        other = second.get(_key(listing.symbol, listing.name))
        if other is None:
            return [], [], ["not in the second listing"]
        figures = {
            "max_supply": agree(listing.max, other.max),
            "total_supply": agree(listing.total, other.total),
        }
        if not any(figures.values()):
            return [], [], ["listings don't agree or give no supply"]
        first_link = coin_link(top_urls, listing.id)
        if first_link is None:
            return [], [], ["no link to the listing"]
        listing_links = [first_link, second_link(second_base, other.id)]
        if project is not None:
            return _single(listing, project, figures, listing_links)
        return _multi(listing, contracts, figures, listing_links)

    def _single(listing, project, figures, listing_links):
        if settings.rpc_url_for(project.chain) is None:
            return [], [], ["no endpoint for this chain"]
        if not verify_contract(project, settings, readers, cache):
            return [], [], ["contract check failed"]
        try:
            onchain = _read_supply(project, settings, readers)
        except (NotMeasurable, MeasureError):
            return [], [], ["could not read the contract"]
        effective = max(onchain - _burned(project, settings, readers), 0.0)
        reference = figures["total_supply"] or figures["max_supply"]
        if effective < reference * FAR_BELOW:
            return [], [], ["contract supply far below the listing, likely another copy of the token"]
        links = list(listing_links)
        explorer = settings.explorer_url_for(project.chain, project.token)
        if explorer:
            links.append(explorer)
        contracts = [{"chain": project.chain, "address": project.token, "link": explorer or ""}]
        payloads, findings, skips = [], [], []
        for kind, listed in figures.items():
            if listed is None:
                continue
            # A maximum is compared with every token the contract counts (burns never raise it).
            # A listed total is compared with the supply outside the burn addresses, as listings count it.
            value = onchain if kind == "max_supply" else effective
            bound = "at_most" if kind == "max_supply" else "about"
            result = compute_verdict(listed, value, settings.match_max_pct, settings.partly_max_pct, False, bound)
            findings.append(Finding(listing.symbol, listing.name, project.chain, kind, listed, value,
                                    result.deviation_pct, result.verdict, links, project.token or "", contracts))
            if result.verdict == MATCHES:
                continue
            if kind == "total_supply":
                # Listings count burned, locked and unissued tokens in different ways, so a gap here is
                # often about method, not about the token. It is counted, never saved.
                skips.append("total supply differs from the listing (not saved)")
                continue
            payloads.append(_payload(kind, listed, onchain, bound, project, listing, links, today))
        return payloads, findings, skips

    def _multi(listing, pairs, figures, listing_links):
        total = effective = 0.0
        contracts = []
        for chain, address in pairs:
            project = Project(name=listing.name, symbol=listing.symbol, chain=chain, token=address, auto=True)
            if settings.rpc_url_for(chain) is None:
                return [], [], ["no endpoint for one of its chains"]
            if not verify_contract(project, settings, readers, cache):
                return [], [], ["contract check failed on one of its chains"]
            try:
                supply = _read_supply(project, settings, readers)
            except (NotMeasurable, MeasureError):
                return [], [], ["could not read one of its contracts"]
            total += supply
            effective += max(supply - _burned(project, settings, readers), 0.0)
            contracts.append({"chain": chain, "address": address,
                              "link": settings.explorer_url_for(chain, address) or ""})
        findings, skips = [], []
        for kind, listed in figures.items():
            if listed is None:
                continue
            value = total if kind == "max_supply" else effective
            bound = "at_most" if kind == "max_supply" else "about"
            result = compute_verdict(listed, value, settings.match_max_pct, settings.partly_max_pct, False, bound)
            findings.append(Finding(listing.symbol, listing.name, "multi-chain", kind, listed, value,
                                    result.deviation_pct, result.verdict, listing_links, contracts[0]["address"],
                                    contracts))
            if result.verdict != MATCHES:
                skips.append("several chains, totals differ (bridged copies can count twice; not saved)")
        return [], findings, skips

    listings = parse_listings(top_rows)
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, listings))
    else:
        results = [one(listing) for listing in listings]

    payloads: list[dict[str, Any]] = []
    findings: list[Finding] = []
    skipped: dict[str, int] = {}
    for p, f, s in results:
        payloads += p
        findings += f
        for reason in s:
            skipped[reason] = skipped.get(reason, 0) + 1
    return payloads, findings, skipped


def _payload(kind: str, listed: float, onchain: float, bound: str, project: Project, listing: Listing,
             links: list[str], today: date) -> dict[str, Any]:
    sym = listing.symbol
    cname = CHAIN_NAMES.get(project.chain, project.chain)
    what = "maximum supply" if kind == "max_supply" else "total supply"
    quote = f"Two public market-data listings show a {what} of {fmt(listed)} {sym}."
    method = (
        f"Automatic check on {today.isoformat()}: two public market-data listings both give a {what} of "
        f"{fmt(listed)} {sym} (within {AGREE_PCT:g}% of each other; both are linked below). The total supply "
        f"of token contract {project.token} on {cname} was read at the latest block, adjusted for the token's "
        f"decimals, after checking on-chain that the contract is this token. The contract is read again on a "
        f"later day before the result is published. "
        + ("A total supply above a listed maximum can mean the listing is out of date, more tokens were created "
           "after the maximum was set, or the contract counts tokens in a different way. "
           if kind == "max_supply" else
           "Listings can leave out burned, locked or unissued tokens, so a gap can come from how each source "
           "counts supply. ")
        + "This compares numbers only and says nothing about why they differ."
    )
    label = "Maximum supply as listed" if kind == "max_supply" else "Total supply as listed"
    return {
        "origin": "auto",
        "slug": claim_slug(sym, f"listed-{kind}", f"listing:{listing.id}", listed),
        "project_name": listing.name[:120],
        "claim_quote": quote[:2000],
        "source_url": links[0],
        "claim_date": today.isoformat(),
        "metric": "spl_total_supply" if project.chain == "solana" else "erc20_total_supply",
        "metric_label": label,
        "metric_unit": sym[:40],
        "claimed_value": listed,
        "claim_bound": bound,
        "chain": project.chain,
        "token_address": project.token,
        "holder_address": None,
        "metric_ref": None,
        "method": method[:4000],
        "measured_value": onchain,
        "confidence": "high" if len(links) >= 3 else "medium",  # high needs the on-chain record link too
        "verdict_summary": summary_text(listed, onchain, bound, sym, today),
        "evidence_links": links[:10],
    }
