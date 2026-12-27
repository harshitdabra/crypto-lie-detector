"""Verdict math. Pure functions, no database."""

from __future__ import annotations

import math
from dataclasses import dataclass

MATCHES = "matches"
PARTLY_MATCHES = "partly_matches"
DOES_NOT_MATCH = "does_not_match"
CANNOT_VERIFY = "cannot_verify"

BOUNDS = ("about", "at_least", "at_most")

VERDICTS = (MATCHES, PARTLY_MATCHES, DOES_NOT_MATCH, CANNOT_VERIFY)

VERDICT_LABELS = {
    MATCHES: "Data matches the claim",
    PARTLY_MATCHES: "Data partly matches the claim",
    DOES_NOT_MATCH: "Data doesn't match the claim",
    CANNOT_VERIFY: "Can't verify",
}


@dataclass(frozen=True)
class VerdictResult:
    verdict: str
    deviation_pct: float | None


def deviation_pct(claimed: float, measured: float) -> float | None:
    """Gap between measured and claimed, as a percent of the claimed value.

    Returns None when the gap can't be expressed as a percent (claimed is 0)
    or a number isn't finite.
    """
    if not (math.isfinite(claimed) and math.isfinite(measured)):
        return None
    if claimed == 0:
        return None
    return abs(measured - claimed) / abs(claimed) * 100.0


def compute_verdict(
    claimed: float | None,
    measured: float | None,
    match_max_pct: float,
    partly_max_pct: float,
    force_cannot_verify: bool = False,
    bound: str = "about",
) -> VerdictResult:
    """Pick the verdict for a claim.

    Within match_max_pct           -> matches
    Above that, up to partly_max   -> partly matches
    Above partly_max_pct           -> doesn't match
    Missing data or claimed is 0   -> can't verify
    The limits are inclusive: exactly 10.0% is still a match.

    bound gives the fairest reading of words around the number:
    "at_least" ("over 1M holders") counts any measured value at or above the
    claim as a 0% gap, and "at_most" ("capped at 21M") does the same at or below.
    """
    if not (0 <= match_max_pct < partly_max_pct):
        raise ValueError("match limit must be at least 0 and below the partly limit")
    if force_cannot_verify or claimed is None or measured is None:
        return VerdictResult(CANNOT_VERIFY, None)
    if bound not in BOUNDS:
        raise ValueError("bound must be about, at_least or at_most")
    gap = deviation_pct(claimed, measured)
    if gap is not None and (
        (bound == "at_least" and measured >= claimed) or (bound == "at_most" and measured <= claimed)
    ):
        gap = 0.0
    if gap is None:
        return VerdictResult(CANNOT_VERIFY, None)
    gap = round(gap, 4)
    if gap <= match_max_pct:
        return VerdictResult(MATCHES, gap)
    if gap <= partly_max_pct:
        return VerdictResult(PARTLY_MATCHES, gap)
    return VerdictResult(DOES_NOT_MATCH, gap)
