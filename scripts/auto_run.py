"""Find, measure and queue new claims. Run by the scheduled GitHub Actions job.

    python scripts/auto_run.py              # full run; the site publishes clear-cut results, keeps the rest private
    python scripts/auto_run.py --dry-run    # no site needed; prints counts
    python scripts/auto_run.py --dry-run --show   # also prints the drafts (local use only)
    python scripts/auto_run.py --dry-run --survey out.json   # writes every supply comparison to a file

Needs CLD_API_URL and ADMIN_TOKEN for a full run. Optional: CLAIM_FEEDS,
TOKEN_LIST_URLS, TVL_API_URL, RPC_URL_<CHAIN>, EXPLORER_URL_<CHAIN>,
CLAIM_MAX_AGE_DAYS, CLAIM_MAX_PER_RUN. See .env.example.
Only counts are printed by default, because job logs on a public repo are public.
"""

import json
import os
import sys
from dataclasses import asdict

import _path  # noqa: F401

from backend.finder.runner import AdminApi, ApiError, run


def main(argv: list[str]) -> int:
    dry = "--dry-run" in argv
    show = "--show" in argv
    survey = argv[argv.index("--survey") + 1] if "--survey" in argv and argv.index("--survey") + 1 < len(argv) else None
    if os.environ.get("GITHUB_ACTIONS") == "true":
        show = False  # never print drafts into public logs
    api = None
    if not dry:
        try:
            api = AdminApi(os.environ.get("CLD_API_URL", ""), os.environ.get("ADMIN_TOKEN", ""))
        except ApiError as exc:
            print(f"Can't start: {exc}.")
            return 2
    try:
        report = run(api=api)
    except ApiError as exc:
        print(f"Stopped: {exc}.")
        return 1
    for line in report.lines():
        print(line)
    if show:
        print(json.dumps(report.drafts, indent=2))
    if survey:
        # Written to a file, never printed, because job logs on a public repo are public.
        rows = sorted((asdict(f) for f in report.findings), key=lambda r: -(r["gap_pct"] or 0))
        with open(survey, "w", encoding="utf-8") as fh:
            json.dump({"findings": rows, "drafts": report.drafts}, fh, indent=2)
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
