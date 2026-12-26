from datetime import date

import pytest

from backend.workdays import add_working_days, reply_window_open


def test_five_working_days_skip_weekend():
    # Thursday 1 Jan 2026 + 5 working days (Sat and Sun off) = Thursday 8 Jan
    assert add_working_days(date(2026, 1, 1), 5) == date(2026, 1, 8)


def test_start_on_friday():
    assert add_working_days(date(2026, 1, 2), 1) == date(2026, 1, 5)


def test_custom_weekend():
    # Friday and Saturday off: Thursday + 1 = Sunday
    assert add_working_days(date(2026, 1, 1), 1, (4, 5)) == date(2026, 1, 4)


def test_zero_days():
    assert add_working_days(date(2026, 1, 1), 0) == date(2026, 1, 1)


def test_bad_inputs():
    with pytest.raises(ValueError):
        add_working_days(date(2026, 1, 1), -1)
    with pytest.raises(ValueError):
        add_working_days(date(2026, 1, 1), 1, (0, 1, 2, 3, 4, 5, 6))


def test_window():
    d = date(2026, 1, 8)
    assert reply_window_open(d, date(2026, 1, 8))
    assert not reply_window_open(d, date(2026, 1, 9))
    assert not reply_window_open(None, date(2026, 1, 9))
