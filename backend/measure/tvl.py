"""Total value locked, in US dollars, from a free TVL data service.

The service's base address comes from TVL_API_URL. It must answer
GET {base}/tvl/{protocol} with a plain number and GET {base}/protocols with a
list of {"name", "slug", "symbol"} objects.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ..net import FetchError, GetBytes, get_bytes, get_json
from .evm import MeasureError

REF_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,79}$")


def read_tvl(base: str, protocol: str, timeout: float = 10.0, getter: GetBytes = get_bytes) -> float:
    if not REF_RE.match(protocol or ""):
        raise MeasureError("bad protocol name")
    try:
        value = get_json(f"{base}/tvl/{protocol}", timeout, 4096, getter)
    except FetchError as exc:
        raise MeasureError("TVL request failed") from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise MeasureError("unexpected TVL result")
    return float(value)


def list_protocols(base: str, timeout: float = 20.0, getter: GetBytes = get_bytes) -> list[dict[str, Any]]:
    try:
        data = get_json(f"{base}/protocols", timeout, 30_000_000, getter)
    except FetchError as exc:
        raise MeasureError("TVL protocol list failed") from exc
    if not isinstance(data, list):
        raise MeasureError("unexpected TVL protocol list")
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name, slug = item.get("name"), item.get("slug")
        if isinstance(name, str) and isinstance(slug, str) and REF_RE.match(slug):
            symbol = item.get("symbol") if isinstance(item.get("symbol"), str) else ""
            url = item.get("url") if isinstance(item.get("url"), str) and item["url"].startswith("https://") else ""
            tvl = item.get("tvl")
            tvl = float(tvl) if isinstance(tvl, (int, float)) and not isinstance(tvl, bool) and math.isfinite(tvl) else 0.0
            category = item.get("category") if isinstance(item.get("category"), str) else ""
            out.append({"name": name[:120], "slug": slug, "symbol": symbol[:20], "url": url[:300], "tvl": tvl,
                        "category": category[:40]})
    return out
