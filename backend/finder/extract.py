"""Pick testable claims out of plain text.

Only claims that compare like with like are kept: token counts with token
counts, and dollar TVL with dollar TVL. Words around the number decide the
fairest reading ("over 1B" means at least 1B). Nothing here guesses a number:
every value comes from the text itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

KINDS = ("total_supply", "max_supply", "total_burned", "treasury", "tvl", "fees", "revenue", "volume")

UNIT_MULT = {
    "thousand": 1e3, "k": 1e3,
    "million": 1e6, "mn": 1e6, "m": 1e6,
    "billion": 1e9, "bn": 1e9, "b": 1e9,
    "trillion": 1e12, "tn": 1e12, "t": 1e12,
}
AT_LEAST = {"over", "more than", "above", "at least", "surpassed", "surpasses", "crossed", "crosses",
            "exceeded", "exceeds", "topped", "tops", "hit", "hits", "reached", "reaches"}
AT_MOST = {"under", "less than", "below", "up to"}
APPROX = {"nearly", "almost", "about", "around", "roughly", "approximately", "some", "~"}

# Upper-case words that look like tickers but aren't.
NOT_TICKERS = {
    "USD", "TVL", "ETF", "ETFS", "CEO", "CTO", "CFO", "SEC", "DAO", "NFT", "NFTS", "API", "AI", "US", "UK",
    "EU", "UAE", "Q1", "Q2", "Q3", "Q4", "GMT", "UTC", "AM", "PM", "THE", "AND", "FOR", "IPO", "OTC", "KYC",
    "AML", "CEX", "DEX", "L1", "L2", "TPS", "APY", "APR", "ATH", "YTD", "FDV", "PR", "X", "Y", "M", "B", "K",
}

_QUAL = (
    r"(?P<qual>(?i:over|more\s+than|above|at\s+least|nearly|almost|about|around|roughly|"
    r"approximately|some|under|less\s+than|below|up\s+to)|~)?\s*"
)
_NUM = (
    r"(?P<usd>\$|(?i:us\$|usd\s))?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s?(?P<unit>(?i:trillion|billion|million|thousand|bn|tn|mn)|[kmbtKMBT])\b)?"
)
_SYM = r"(?:\s+(?i:worth\s+of\s+|of\s+)?(?:(?i:tokens?|coins?)\s+)?(?:(?i:of)\s+)?)?\s*\$?(?P<sym>[A-Z][A-Z0-9]{1,9})\b"

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("max_supply", re.compile(
        r"(?i:\b(?:max(?:imum)?\s+supply|supply\s+(?:is\s+|will\s+be\s+)?(?:hard[- ]?)?capped)"
        r"\s+(?:of|at|is|to|will\s+be|set\s+at)?\s*)" + _QUAL + _NUM + f"(?:{_SYM})?")),
    ("total_supply", re.compile(
        r"(?i:\b(?:total\s+supply|fixed\s+(?:total\s+)?supply)\s+(?:of|is|at|stands\s+at|now\s+at|of\s+just)?\s*)"
        + _QUAL + _NUM + f"(?:{_SYM})?")),
    ("total_burned", re.compile(
        r"(?i:\b(?:burn(?:ed|t)|destroyed)\s+(?:a\s+total\s+of|in\s+total)\s*)" + _QUAL + _NUM + f"(?:{_SYM})?")),
    ("total_burned", re.compile(
        r"(?i:\btotal(?:\s+tokens?)?\s+(?:burn(?:ed|t)?|destroyed)\s+(?:to\s+date\s+|so\s+far\s+)?"
        r"(?:is\s+|stands\s+at\s+|reach(?:es|ed)\s+|of\s+|at\s+)?)" + _QUAL + _NUM + f"(?:{_SYM})?")),
    ("total_burned", re.compile(
        _QUAL + _NUM + _SYM
        + r"(?i:\s+(?:tokens?\s+)?(?:have|has)\s+(?:now\s+)?been\s+(?:burn(?:ed|t)|destroyed)\s+"
        r"(?:in\s+total|so\s+far|to\s+date))")),
    ("treasury", re.compile(
        r"(?i:\btreasury\s+(?:now\s+)?(?:holds|contains|has|of|with|at|stands\s+at)\s*)" + _QUAL + _NUM + f"(?:{_SYM})?")),
    ("tvl", re.compile(
        r"(?i:\b(?:tvl|total\s+value\s+locked)\s*(?:\(tvl\)\s*)?"
        r"(?P<verb>of|at|hit|hits|reached|reaches|topped|tops|surpassed|surpasses|crossed|crosses|exceeded|"
        r"exceeds|above|over|now\s+at|stands\s+at|climbed\s+to|rose\s+to|grew\s+to|jumped\s+to|fell\s+to|"
        r"dropped\s+to|is)\s*)" + _QUAL + _NUM)),
]

# Fees, revenue and trading volume over a stated window ("monthly revenue of $2M",
# "$40M in fees over the past 30 days"). A figure with no window is not checked,
# because the same words can mean a day, a month or all time.
_PERIOD = (
    r"(?P<period>(?i:daily|weekly|monthly|24[- ]hours?|7[- ]days?|30[- ]days?|seven[- ]days?|thirty[- ]days?|"
    r"all[- ]time|cumulative))"
)
_WHAT = r"(?:(?i:trading|dex|spot|swap)\s+)?(?P<what>(?i:fees|revenue|volume))"
_FLOW_VERB = (
    r"(?P<verb>of|at|hit|hits|reached|reaches|topped|tops|surpassed|surpasses|crossed|crosses|exceeded|"
    r"exceeds|above|over|stands\s+at|climbed\s+to|rose\s+to|grew\s+to|jumped\s+to|fell\s+to|dropped\s+to|"
    r"is|was|totaled|totalled|came\s+in\s+at)"
)
_WINDOW = (
    r"(?:\s+(?i:over|in|during|for)\s+the\s+(?i:past|last|previous)\s+"
    r"(?P<period2>(?i:24\s+hours|day|(?:7|seven)\s+days|week|(?:30|thirty)\s+days|month)))"
)
_PATTERNS += [
    ("flow", re.compile(r"\b" + _PERIOD + r"\s+" + _WHAT + r"\s+(?i:" + _FLOW_VERB + r")\s*" + _QUAL + _NUM)),
    ("flow", re.compile(_QUAL + _NUM + r"(?i:\s+(?:in|of))\s+(?:" + _PERIOD + r"\s+)?" + _WHAT + r"(?:" + _WINDOW + r")?")),
]

PERIODS = {
    "daily": "24h", "24 hour": "24h", "24 hours": "24h", "day": "24h",
    "weekly": "7d", "7 day": "7d", "7 days": "7d", "seven day": "7d", "seven days": "7d", "week": "7d",
    "monthly": "30d", "30 day": "30d", "30 days": "30d", "thirty day": "30d", "thirty days": "30d", "month": "30d",
    "all time": "all", "cumulative": "all",
}


def period_of(text: str | None) -> str | None:
    if not text:
        return None
    return PERIODS.get(" ".join(text.lower().replace("-", " ").split()))


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9$\"'])")


@dataclass(frozen=True)
class Candidate:
    kind: str
    value: float
    bound: str          # about, at_least or at_most
    approx: bool        # the text hedged the number ("about", "nearly")
    usd: bool
    symbol: str | None
    sentence: str
    period: str | None = None  # 24h, 7d, 30d or all, for fees, revenue and volume


def parse_amount(num: str, unit: str | None) -> float | None:
    try:
        value = float(num.replace(",", ""))
    except ValueError:
        return None
    if unit:
        mult = UNIT_MULT.get(unit.lower())
        if mult is None:
            return None
        value *= mult
    return value


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()][:400]


def _bound(qual: str | None, verb: str | None) -> tuple[str, bool]:
    qual_l = " ".join((qual or "").lower().split())
    verb_l = " ".join((verb or "").lower().split())
    if qual_l in AT_MOST:
        return "at_most", False
    if qual_l in APPROX:
        return "about", True
    if qual_l in AT_LEAST or verb_l in AT_LEAST:
        return "at_least", False
    return "about", False


def extract(text: str) -> list[Candidate]:
    found: list[Candidate] = []
    seen: set[tuple] = set()
    for sentence in sentences(text):
        if len(sentence) > 600:
            sentence = sentence[:600]
        for kind, pattern in _PATTERNS:
            for m in pattern.finditer(sentence):
                groups = m.groupdict()
                period = None
                if kind == "flow":
                    period = period_of(groups.get("period")) or period_of(groups.get("period2"))
                    if period is None or not groups.get("usd"):
                        continue  # no clear window, or not a dollar figure
                    kind_found = groups["what"].lower()
                else:
                    kind_found = kind
                value = parse_amount(groups["num"], groups.get("unit"))
                if value is None or value <= 0:
                    continue
                sym = groups.get("sym")
                if sym in NOT_TICKERS:
                    sym = None
                bound, approx = _bound(groups.get("qual"), groups.get("verb"))
                key = (kind_found, value, sym)
                if key in seen:
                    continue
                seen.add(key)
                found.append(Candidate(
                    kind=kind_found, value=value, bound=bound, approx=approx,
                    usd=bool(groups.get("usd")), symbol=sym, sentence=sentence, period=period,
                ))
    return found
