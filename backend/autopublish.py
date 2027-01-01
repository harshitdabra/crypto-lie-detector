"""Rules for publishing a claim with no person in the loop.

A claim found by the automatic finder goes public by itself only when the
result is clear-cut: one direct on-chain reading (or a match with a figure two
separate listings agree on), high confidence, a link to
the on-chain record, neutral wording, and, for any result that isn't a match,
a second reading on a later day that gives the same verdict. Anything else
stays private. Nothing here is ever deleted; a held claim simply isn't shown.

Pure functions, no database.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .config import Settings
from .verdict import CANNOT_VERIFY, DOES_NOT_MATCH, MATCHES, PARTLY_MATCHES, compute_verdict
from .wording import find_blocked_words

# One read of one number from a contract or wallet. Sums of several wallets are
# stored as "manual", and TVL comes from an outside tracker, so neither is here.
DIRECT_METRICS = frozenset({
    "erc20_total_supply", "erc20_cap", "erc20_balance",
    "spl_total_supply", "spl_balance", "native_balance",
})

# A figure two separate listings agree on. Only a match goes out by itself: a listed figure can't be
# read again on-chain later, so a gap always waits for a person.
TWO_LISTING_METRICS = frozenset({"listed_circulating"})

# Results that say a figure is off need a second, later reading that agrees.
NEEDS_SECOND_READING = frozenset({PARTLY_MATCHES, DOES_NOT_MATCH})

WAITING_FOR_SECOND = "waiting for a second reading on a later day"
TEXT_FIELDS = ("claim_quote", "project_name", "metric_label", "method", "verdict_summary")


def _day(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def second_reading_agrees(claim: dict[str, Any], settings: Settings) -> bool:
    """True when a second reading exists, was taken on a later day, and gives the same verdict."""
    second = claim.get("confirm_value")
    first_day, second_day = _day(claim.get("measured_at")), _day(claim.get("confirm_at"))
    if second is None or first_day is None or second_day is None or second_day <= first_day:
        return False
    again = compute_verdict(
        claim.get("claimed_value"), second, settings.match_max_pct, settings.partly_max_pct,
        False, claim.get("claim_bound") or "about",
    )
    return again.verdict == claim.get("verdict")


def needs_second_reading(claim: dict[str, Any], settings: Settings) -> bool:
    """True for an automatic claim that is only waiting for its second reading."""
    return (
        claim.get("origin") == "auto"
        and not claim.get("approved")
        and not claim.get("rejected")
        and not claim.get("hidden")
        and claim.get("verdict") in NEEDS_SECOND_READING
        and claim.get("metric") in DIRECT_METRICS
        and claim.get("confirm_value") is None
    )


def hold_reasons(claim: dict[str, Any], settings: Settings, today: date | None = None) -> list[str]:
    """Why a claim can't go public by itself. An empty list means it can."""
    today = today or date.today()
    out: list[str] = []
    if claim.get("origin") != "auto":
        out.append("added by hand, so it needs your review")
    if claim.get("rejected"):
        out.append("rejected")
    if claim.get("hidden"):
        out.append("hidden after a correction request")
    if claim.get("confidence") != "high":
        out.append("confidence is not high")
    verdict = claim.get("verdict")
    listed = claim.get("metric") in TWO_LISTING_METRICS
    if listed and verdict not in (MATCHES, CANNOT_VERIFY):
        out.append("a gap against listed figures, which no later on-chain reading can confirm")
    elif not listed and claim.get("metric") not in DIRECT_METRICS:
        out.append("not a single direct on-chain reading")
    if verdict == CANNOT_VERIFY or claim.get("deviation_pct") is None:
        out.append("no clear result")
    if claim.get("claimed_value") is None or claim.get("measured_value") is None:
        out.append("a number is missing")
    gap = claim.get("deviation_pct")
    if gap is not None and gap > settings.auto_max_gap_pct:
        out.append(f"gap above {settings.auto_max_gap_pct:g}%, which is more often a reading mistake")
    source = claim.get("source_url")
    links = [link for link in (claim.get("evidence_links") or []) if link and link != source]
    if not source:
        out.append("no link to where the claim was made")
    if not links:
        out.append("no link to the on-chain record")
    if not (claim.get("method") or "").strip() or not (claim.get("verdict_summary") or "").strip():
        out.append("method or summary missing")
    for field in TEXT_FIELDS:
        if find_blocked_words(claim.get(field)):
            out.append(f"{field.replace('_', ' ')} uses words about intent or wrongdoing")
    claim_day, read_day = _day(claim.get("claim_date")), _day(claim.get("measured_at"))
    if claim_day is None or read_day is None:
        out.append("claim or reading date missing")
    elif (read_day - claim_day).days > settings.auto_max_claim_age_days:
        out.append(f"read more than {settings.auto_max_claim_age_days} days after the claim")
    elif claim_day > today:
        out.append("claim date is in the future")
    if claim.get("reply_status") in ("awaiting_reply", "replied"):
        out.append("you contacted the project, so it follows the reply window")
    if verdict in NEEDS_SECOND_READING and not listed:
        if claim.get("confirm_value") is None:
            out.append(WAITING_FOR_SECOND)
        elif not second_reading_agrees(claim, settings):
            out.append("second reading didn't agree with the first")
    if not settings.auto_publish:
        out.append("automatic publishing is switched off")
    return out
