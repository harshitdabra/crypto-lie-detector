"""Fees, revenue and trading volume in US dollars, from the same free data service as TVL.

The service's base address comes from TVL_API_URL. It must answer
GET {base}/summary/fees/{protocol}?dataType=dailyFees (or dailyRevenue) and
GET {base}/summary/dexs/{protocol} with an object that holds total24h,
total7d, total30d and totalAllTime. No key is needed.
"""

from __future__ import annotations

import math

from ..net import FetchError, GetBytes, get_bytes, get_json
from .evm import MeasureError
from .tvl import REF_RE

METRICS = {
    "fees_usd": "/summary/fees/{ref}?dataType=dailyFees",
    "revenue_usd": "/summary/fees/{ref}?dataType=dailyRevenue",
    "dex_volume_usd": "/summary/dexs/{ref}?",
}
FIELDS = {"24h": "total24h", "7d": "total7d", "30d": "total30d", "all": "totalAllTime"}
PERIOD_WORDS = {"24h": "past 24 hours", "7d": "past 7 days", "30d": "past 30 days", "all": "all time"}
KIND_METRIC = {"fees": "fees_usd", "revenue": "revenue_usd", "volume": "dex_volume_usd"}


def make_ref(protocol: str, period: str) -> str:
    return f"{protocol}.{period}"


def split_ref(ref: str) -> tuple[str, str]:
    protocol, _, period = (ref or "").rpartition(".")
    if period not in FIELDS or not REF_RE.match(protocol or ""):
        raise MeasureError("bad protocol or period")
    return protocol, period


def read_flow(base: str, metric: str, ref: str, timeout: float = 15.0, getter: GetBytes = get_bytes) -> float:
    if metric not in METRICS:
        raise MeasureError("unknown metric")
    protocol, period = split_ref(ref)
    path = METRICS[metric].format(ref=protocol)
    sep = "&" if not path.endswith("?") else ""
    url = f"{base}{path}{sep}excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true"
    try:
        data = get_json(url, timeout, 5_000_000, getter)
    except FetchError as exc:
        raise MeasureError("request failed") from exc
    value = data.get(FIELDS[period]) if isinstance(data, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise MeasureError("unexpected result")
    return float(value)
