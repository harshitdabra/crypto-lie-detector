import pytest

from backend.verdict import CANNOT_VERIFY, DOES_NOT_MATCH, MATCHES, PARTLY_MATCHES, compute_verdict


def v(claimed, measured, bound):
    return compute_verdict(claimed, measured, 10, 30, False, bound)


def test_at_least_met_is_zero_gap():
    r = v(1_000_000, 1_500_000, "at_least")
    assert r.verdict == MATCHES and r.deviation_pct == 0.0


def test_at_least_missed_uses_normal_gap():
    assert v(1_000_000, 850_000, "at_least").verdict == PARTLY_MATCHES
    assert v(1_000_000, 500_000, "at_least").verdict == DOES_NOT_MATCH


def test_at_most_met_and_missed():
    assert v(21_000_000, 19_900_000, "at_most").verdict == MATCHES
    assert v(21_000_000, 30_000_000, "at_most").verdict == DOES_NOT_MATCH


def test_about_is_unchanged():
    assert v(100, 150, "about").verdict == DOES_NOT_MATCH
    assert v(100, 95, "about").deviation_pct == 5.0


def test_bad_bound_rejected():
    with pytest.raises(ValueError):
        v(1, 1, "roughly")


def test_missing_values_still_cannot_verify():
    assert v(None, 5, "at_least").verdict == CANNOT_VERIFY
    assert v(0, 5, "at_most").verdict == CANNOT_VERIFY
