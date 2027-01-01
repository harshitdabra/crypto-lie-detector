"""Small, careful HTTP helpers used by the on-chain readers and the claim finder.

Only https is allowed, every response has a size cap and a timeout, and error
messages never include the address that was called (it may hold a key).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable

USER_AGENT = "crypto-lie-detector/1.0"


class FetchError(Exception):
    pass


GetBytes = Callable[[str, float, int], bytes]


def get_bytes(url: str, timeout: float, max_bytes: int) -> bytes:
    if not url.startswith("https://"):
        raise FetchError("only https addresses are allowed")
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https enforced above)
            raw = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise FetchError(f"request answered {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError("request failed") from exc
    if len(raw) > max_bytes:
        raise FetchError("response too large")
    return raw


def get_json(url: str, timeout: float, max_bytes: int, getter: GetBytes = get_bytes) -> Any:
    raw = getter(url, timeout, max_bytes)
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise FetchError("response was not JSON") from exc
