"""Exit 0 when today's run already saved its summary on the site, so a backup start can stop."""

import os
import sys
from datetime import datetime, timezone

import _path  # noqa: F401

from backend.net import FetchError, get_json


def main() -> int:
    base = os.environ.get("CLD_API_URL", "").strip().rstrip("/")
    if not base.startswith("https://"):
        return 1
    try:
        summary = get_json(f"{base}/api/summary", 15.0, 100_000)
    except FetchError:
        return 1
    today = datetime.now(timezone.utc).date().isoformat()
    return 0 if isinstance(summary, dict) and summary.get("day") == today else 1


if __name__ == "__main__":
    sys.exit(main())
