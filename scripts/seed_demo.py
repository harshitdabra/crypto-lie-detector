"""Add or remove demo claims so the site has something to show.

Every demo project is made up, and every demo claim is marked is_demo,
which the site shows with a clear DEMO label. Never use this on real data.

    python scripts/seed_demo.py          # add demo claims
    python scripts/seed_demo.py --remove # delete them again
"""

import json
import sys

import _path  # noqa: F401

from backend.config import load_settings
from backend.db import Database
from backend.repository import now_iso
from backend.verdict import compute_verdict

DEMO = [
    {
        "slug": "demo-example-chain-alpha-supply",
        "project_name": "Example Chain Alpha (demo, not a real project)",
        "claim_quote": "Our total token supply is fixed at 1,000,000 tokens.",
        "source_url": "https://example.com/demo/alpha-announcement",
        "claim_date": "2026-01-15",
        "metric_label": "Total token supply",
        "metric_unit": "tokens",
        "claimed_value": 1_000_000,
        "measured_value": 1_040_000,
        "chain": "demo-chain",
        "method": "Demo only. Read the token's total supply at the latest block and compared it with the claim.",
        "confidence": "high",
        "verdict_summary": "Demo only. The measured supply is 4% above the stated figure, inside the 10% limit.",
        "evidence_links": ["https://example.com/demo/alpha-evidence"],
        "reply_status": "replied",
        "project_reply": "Demo only. The extra tokens are from a scheduled reward release.",
    },
    {
        "slug": "demo-sample-protocol-beta-treasury",
        "project_name": "Sample Protocol Beta (demo, not a real project)",
        "claim_quote": "The treasury holds 500,000 tokens for the community.",
        "source_url": "https://example.com/demo/beta-post",
        "claim_date": "2026-02-02",
        "metric_label": "Tokens held in treasury",
        "metric_unit": "tokens",
        "claimed_value": 500_000,
        "measured_value": 380_000,
        "chain": "demo-chain",
        "method": "Demo only. Read the treasury wallet balance and compared it with the claim.",
        "confidence": "medium",
        "verdict_summary": "Demo only. The treasury balance is 24% below the stated figure.",
        "evidence_links": ["https://example.com/demo/beta-evidence"],
        "reply_status": "no_reply",
        "project_reply": "",
    },
    {
        "slug": "demo-placeholder-dao-gamma-users",
        "project_name": "Placeholder DAO Gamma (demo, not a real project)",
        "claim_quote": "We have 50,000 monthly active wallets.",
        "source_url": "https://example.com/demo/gamma-thread",
        "claim_date": "2026-03-10",
        "metric_label": "Monthly active wallets",
        "metric_unit": "wallets",
        "claimed_value": 50_000,
        "measured_value": 12_000,
        "chain": "demo-chain",
        "method": "Demo only. Counted unique wallets that sent a transaction to the app's contracts in 30 days.",
        "confidence": "low",
        "verdict_summary": "Demo only. The measured count is 76% below the stated figure. Some activity may sit on contracts not yet mapped.",
        "evidence_links": ["https://example.com/demo/gamma-evidence"],
        "reply_status": "replied",
        "project_reply": "Demo only. The team says its figure also counts another network.",
    },
]


def main() -> None:
    settings = load_settings()
    db = Database(settings.database_url)
    if "--remove" in sys.argv:
        n = db.execute("DELETE FROM claims WHERE is_demo = :yes", {"yes": True})
        print(f"Removed {n} demo claims.")
        return
    added = 0
    for item in DEMO:
        if db.fetch_one("SELECT id FROM claims WHERE slug = :slug", {"slug": item["slug"]}):
            continue
        result = compute_verdict(
            item["claimed_value"], item["measured_value"], settings.match_max_pct, settings.partly_max_pct
        )
        stamp = now_iso()
        row = {
            **item,
            "evidence_links": json.dumps(item["evidence_links"]),
            "metric": "manual",
            "verdict": result.verdict,
            "deviation_pct": result.deviation_pct,
            "measured_at": stamp,
            "approved": True,
            "approved_at": stamp,
            "is_demo": True,
            "created_at": stamp,
            "updated_at": stamp,
        }
        cols = list(row)
        db.execute(
            f"INSERT INTO claims ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})",
            row,
        )
        added += 1
    print(f"Added {added} demo claims.")


if __name__ == "__main__":
    main()
