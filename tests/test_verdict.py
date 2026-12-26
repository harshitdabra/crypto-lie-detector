import math

import pytest

from backend.verdict import (
    CANNOT_VERIFY,
    DOES_NOT_MATCH,
    MATCHES,
    PARTLY_MATCHES,
    compute_verdict,
    deviation_pct,
)


@pytest.mark.parametrize(
    "claimed,measured,expected",
    [
        (100, 100, MATCHES),
        (100, 110, MATCHES),        # exactly 10% is a match
        (100, 90, MATCHES),
        (100, 110.0001, PARTLY_MATCHES),
        (100, 130, PARTLY_MATCHES),  # exactly 30% is partly
        (100, 70, PARTLY_MATCHES),
        (100, 130.01, DOES_NOT_MATCH),
        (100, 0, DOES_NOT_MATCH),
        (100, 500, DOES_NOT_MATCH),
        (-100, -105, MATCHES),       # negative claims use the absolute size
    ],
)
def test_verdict_bands(claimed, measured, expected):
    assert compute_verdict(claimed, measured, 10, 30).verdict == expected


def test_deviation_value():
    assert deviation_pct(200, 150) == pytest.approx(25.0)
    assert compute_verdict(200, 150, 10, 30).deviation_pct == pytest.approx(25.0)


@pytest.mark.parametrize("claimed,measured", [(None, 5), (5, None), (None, None), (0, 5), (math.inf, 5), (5, math.nan)])
def test_cannot_verify_when_data_missing_or_bad(claimed, measured):
    r = compute_verdict(claimed, measured, 10, 30)
    assert r.verdict == CANNOT_VERIFY
    assert r.deviation_pct is None


def test_force_cannot_verify():
    assert compute_verdict(100, 100, 10, 30, force_cannot_verify=True).verdict == CANNOT_VERIFY


def test_thresholds_are_configurable():
    assert compute_verdict(100, 115, 20, 40).verdict == MATCHES
    assert compute_verdict(100, 115, 5, 12).verdict == DOES_NOT_MATCH


@pytest.mark.parametrize("m,p", [(30, 10), (10, 10), (-1, 10)])
def test_bad_thresholds_rejected(m, p):
    with pytest.raises(ValueError):
        compute_verdict(100, 100, m, p)
