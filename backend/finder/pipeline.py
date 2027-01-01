"""Turn one candidate claim into a claim the site can check and publish if clear-cut.

Every number in the result comes either from the source text (the claim) or
from a chain or TVL reading (the measurement). Text written here is plain and
neutral: it says how far apart the two numbers are, never what that means
about the project.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ..config import Settings
from ..measure import flows
from ..measure.dispatch import NodesDisagree, NotMeasurable, Readers, measure_checked
from ..measure.evm import MeasureError
from ..verdict import deviation_pct
from .autolist import verify_contract
from .extract import Candidate
from .feeds import FeedItem
from .registry import NATIVE_SYMBOLS, Project, Registry

CHAIN_NAMES = {
    "ethereum": "Ethereum", "optimism": "Optimism", "arbitrum": "Arbitrum", "base": "Base", "bsc": "BNB Chain",
    "polygon": "Polygon", "avalanche": "Avalanche", "solana": "Solana", "tron": "Tron",
}
LABELS = {
    "total_supply": "Total supply",
    "max_supply": "Maximum supply",
    "circulating_supply": "Circulating supply",
    "total_burned": "Tokens burned in total",
    "treasury": "Held in treasury",
    "tvl": "Total value locked",
    "fees": "Fees",
    "revenue": "Revenue",
    "volume": "Trading volume",
}
FLOW_WORDS = {"fees": "fees paid by users", "revenue": "revenue kept by the protocol", "volume": "trading volume"}
LEVELS = {3: "high", 2: "medium", 1: "low"}
LISTINGS_AGREE_PCT = 1.0


@dataclass(frozen=True)
class Outcome:
    payload: dict[str, Any] | None
    reason: str  # why it was skipped, or "ok"


def skip(reason: str) -> Outcome:
    return Outcome(None, reason)


def fmt(value: float) -> str:
    if abs(value) >= 1e6:
        return f"{value:,.0f}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return re.sub(r"-{2,}", "-", s)[:30].strip("-") or "claim"


def claim_slug(base: str, kind: str, link: str, value: float) -> str:
    digest = hashlib.sha256(f"{link}|{kind}|{value!r}".encode()).hexdigest()[:8]
    return f"{slugify(base)}-{kind.replace('_', '-')}-{digest}"


def confidence(project: Project | None, cand: Candidate, cap_fallback: bool) -> str:
    level = 3
    if project is not None and not project.from_watchlist:
        level -= 1
    if project is not None and project.auto and not project.named_in(cand.sentence):
        level -= 1  # an automatic entry matched on ticker alone needs the name too for high confidence
    if cand.kind in ("treasury", "tvl", "fees", "revenue", "volume") or cap_fallback:
        level = min(level, 2)
    if cand.approx:
        level -= 1
    return LEVELS[max(level, 1)]


def summary_text(claimed: float, measured: float, bound: str, unit: str, on: date) -> str:
    u = f" {unit}" if unit else ""
    lead = f"The figure read on {on.isoformat()} is {fmt(measured)}{u}"
    if bound == "at_least" and measured >= claimed:
        return f"{lead}, at or above the stated {fmt(claimed)}{u}."
    if bound == "at_most" and measured <= claimed:
        return f"{lead}, at or below the stated limit of {fmt(claimed)}{u}."
    gap = deviation_pct(claimed, measured) or 0.0
    side = "above" if measured > claimed else "below"
    if gap < 0.05:
        return f"{lead}, the same as the stated {fmt(claimed)}{u}."
    return f"{lead}, {gap:.1f}% {side} the stated {fmt(claimed)}{u}."


def _read(claim: dict[str, Any], settings: Settings, readers: Readers, nodes: list[str] | None = None) -> float:
    value, how = measure_checked(claim, settings, readers)
    if nodes is not None:
        nodes.append(how)
    return value


def _sum_balances(base: dict[str, Any], holders: tuple[str, ...], settings: Settings, readers: Readers,
                  nodes: list[str] | None = None) -> float:
    return sum(_read({**base, "holder_address": h}, settings, readers, nodes) for h in holders)


def build(
    cand: Candidate,
    item: FeedItem,
    registry: Registry,
    settings: Settings,
    readers: Readers,
    today: date,
) -> Outcome:
    if cand.value <= 0:
        return skip("no usable number")
    claim_date = item.published.date() if isinstance(item.published, datetime) else today
    evidence = [item.link]
    note = " The claim is worded as in the linked source."
    cap_fallback = False
    bound = cand.bound
    project: Project | None = None
    base: dict[str, Any] = {}
    label = LABELS[cand.kind]
    nodes: list[str] = []  # how each on-chain reading was confirmed

    if cand.kind in ("fees", "revenue", "volume"):
        if not cand.usd or cand.period not in flows.FIELDS:
            return skip("needs a dollar figure and a time window")
        found = registry.tvl_ref_for(cand.sentence)
        if found is None:
            return skip("protocol not clear")
        ref, name = found
        base = {"metric": flows.KIND_METRIC[cand.kind], "chain": "multi-chain",
                "metric_ref": flows.make_ref(ref, cand.period)}
        try:
            measured = _read(base, settings, readers)
        except (NotMeasurable, MeasureError):
            return skip("could not measure")
        unit = "USD"
        window = flows.PERIOD_WORDS[cand.period]
        label = f"{LABELS[cand.kind]}, {window}"
        method = (
            f"Automatic check on {today.isoformat()}: read the protocol's {FLOW_WORDS[cand.kind]} in US dollars "
            f"for the {window} from a public DeFi data service, counting all chains it runs on. A claim about a "
            f"month or a week is compared with the latest full window, which can be a few days off the dates the "
            f"source meant, and trackers can differ in what they count, so treat small gaps with care.{note}"
        )
        display = name
        label_symbol = slugify(name)
    elif cand.kind == "tvl":
        if not cand.usd:
            return skip("TVL claim without a dollar figure")
        found = registry.tvl_ref_for(cand.sentence)
        if found is None:
            return skip("protocol not clear")
        ref, name = found
        base = {"metric": "tvl_usd", "chain": "multi-chain", "metric_ref": ref}
        try:
            measured = _read(base, settings, readers)
        except (NotMeasurable, MeasureError):
            return skip("could not measure")
        unit = "USD"
        method = (
            f"Automatic check on {today.isoformat()}: read the protocol's current total value locked in US dollars "
            f"from a public TVL data service, counting all chains the protocol runs on. Trackers can differ in "
            f"what they count, so treat small gaps with care.{note}"
        )
        display = name
        label_symbol = slugify(name)
    elif cand.kind == "circulating_supply":
        if cand.usd:
            return skip("dollar figure for tokens; only token counts are compared")
        project = registry.project_for(cand.symbol, cand.sentence)
        if project is None:
            return skip("project or token not clear")
        symbol = cand.symbol or project.symbol
        if symbol.upper() != project.symbol.upper():
            return skip("symbol doesn't match the project's token")
        listed = registry.listed_circulating(project)
        if listed is None or len(listed["links"]) < 2:
            return skip("circulating supply not in both listings")
        first, second = listed["first"], listed["second"]
        if abs(first - second) / max(first, second) * 100 > LISTINGS_AGREE_PCT:
            return skip("the two listings show different circulating supply")
        measured = first
        base = {"metric": "listed_circulating", "chain": project.chain or "multi-chain"}
        unit = symbol
        display = project.name
        label_symbol = project.symbol
        evidence += [link for link in listed["links"] if link not in evidence]
        method = (
            f"Automatic check on {today.isoformat()}: took the circulating supply of {symbol} from two separate "
            f"public market-data listings and used it only because the two agree within "
            f"{LISTINGS_AGREE_PCT:g}%. Listings decide for themselves which wallets count as locked, so a "
            f"circulating figure is less exact than a contract reading.{note}"
        )
    else:
        if cand.usd:
            return skip("dollar figure for tokens; only token counts are compared")
        project = None
        if cand.kind == "treasury":  # a treasury can hold other coins, so the project is found by name
            project = registry.named_project(cand.sentence)
        project = project or registry.project_for(cand.symbol, cand.sentence)
        if project is None:
            return skip("project or token not clear")
        if not verify_contract(project, settings, readers, registry.verified):
            return skip("contract check failed")
        chain = project.chain
        cname = CHAIN_NAMES.get(chain, chain)
        symbol = cand.symbol or project.symbol
        unit = symbol
        display = project.name
        label_symbol = project.symbol
        token = project.token
        solana = chain == "solana"

        if cand.kind in ("total_supply", "max_supply"):
            if not token:
                return skip("token address unknown")
            if symbol.upper() != project.symbol.upper():
                return skip("symbol doesn't match the project's token")
            base = {"metric": "spl_total_supply" if solana else "erc20_total_supply", "chain": chain,
                    "token_address": token}
            what = "total supply"
            if cand.kind == "max_supply" and not solana:
                try:
                    measured = _read({**base, "metric": "erc20_cap"}, settings, readers, nodes)
                    base["metric"] = "erc20_cap"
                    what = "hard cap set in the contract"
                except NodesDisagree:
                    return skip("two public nodes gave different figures")
                except MeasureError:
                    cap_fallback = True
                except NotMeasurable:
                    return skip("could not measure")
            elif cand.kind == "max_supply":
                cap_fallback = True
            if base["metric"] != "erc20_cap":
                try:
                    measured = _read(base, settings, readers, nodes)
                except NodesDisagree:
                    return skip("two public nodes gave different figures")
                except (NotMeasurable, MeasureError):
                    return skip("could not measure")
            if cap_fallback:
                bound = "at_most"  # a maximum is met when the supply so far is at or under it
            method = (
                f"Automatic check on {today.isoformat()}: read the {what} of token contract {token} on {cname} "
                f"at the latest block, adjusted for the token's decimals."
                + (" The contract has no readable hard cap, so the current supply is compared with the stated "
                   "maximum and any supply at or under it counts as matching." if cap_fallback else "")
                + note
            )
        elif cand.kind == "total_burned":
            if not project.from_watchlist or not project.burn or not token:
                return skip("no published burn address for this project")
            if symbol.upper() != project.symbol.upper():
                return skip("symbol doesn't match the project's token")
            if solana:
                return skip("burns on Solana reduce supply and can't be read from one address")
            base = {"metric": "erc20_balance", "chain": chain, "token_address": token}
            try:
                measured = _sum_balances(base, project.burn, settings, readers, nodes)
            except NodesDisagree:
                return skip("two public nodes gave different figures")
            except (NotMeasurable, MeasureError):
                return skip("could not measure")
            base["holder_address"] = project.burn[0]
            if len(project.burn) > 1:
                base["metric"] = "manual"
            method = (
                f"Automatic check on {today.isoformat()}: added up the {symbol} held at the burn address(es) the "
                f"project lists ({', '.join(project.burn)}) on {cname} at the latest block. Tokens burned by "
                f"other means, such as lowering supply, are not counted here.{note}"
            )
        else:  # treasury
            if not project.from_watchlist or not project.treasury:
                return skip("no published treasury address for this project")
            native = NATIVE_SYMBOLS.get(chain)
            if symbol == native:
                base = {"metric": "native_balance", "chain": chain}
            else:
                held = project if symbol.upper() == project.symbol.upper() else registry.token_on_chain(symbol, chain)
                if held is None or not held.token:
                    return skip("held token not clear")
                metric = "spl_balance" if solana else "erc20_balance"
                base = {"metric": metric, "chain": chain, "token_address": held.token}
            try:
                measured = _sum_balances(base, project.treasury, settings, readers, nodes)
            except NodesDisagree:
                return skip("two public nodes gave different figures")
            except (NotMeasurable, MeasureError):
                return skip("could not measure")
            base["holder_address"] = project.treasury[0]
            if len(project.treasury) > 1:
                base["metric"] = "manual"
            days = (today - claim_date).days
            method = (
                f"Automatic check on {today.isoformat()}: added up the {symbol} held at the treasury address(es) "
                f"the project lists ({', '.join(project.treasury)}) on {cname} at the latest block. Balances move, "
                f"and this reading was taken {days} day(s) after the claim.{note}"
            )
        for addr in (base.get("token_address"), *(project.burn if cand.kind == "total_burned" else ()),
                     *(project.treasury if cand.kind == "treasury" else ())):
            if addr:
                link = settings.explorer_url_for(chain, addr)
                if link and link not in evidence:
                    evidence.append(link)

    level = confidence(project, cand, cap_fallback)
    if "second_missing" in nodes:
        level = "medium" if level == "high" else level  # only one node answered, so it waits for a person
    elif nodes and all(how == "agreed" for how in nodes):
        method += " The same figure was read from two separate public nodes."

    payload = {
        "origin": "auto",
        "slug": claim_slug(label_symbol, cand.kind, item.link, cand.value),
        "project_name": display[:120],
        "claim_quote": cand.sentence[:2000],
        "source_url": item.link,
        "claim_date": claim_date.isoformat(),
        "metric": base["metric"],
        "metric_label": label,
        "metric_unit": unit[:40],
        "claimed_value": cand.value,
        "claim_bound": bound,
        "chain": base["chain"],
        "token_address": base.get("token_address"),
        "holder_address": base.get("holder_address"),
        "metric_ref": base.get("metric_ref"),
        "method": method[:4000],
        "measured_value": measured,
        "confidence": level,
        "verdict_summary": summary_text(cand.value, measured, bound, unit, today),
        "evidence_links": evidence[:10],
    }
    return Outcome(payload, "ok")
