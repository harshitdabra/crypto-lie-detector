import pytest

from backend.finder.extract import extract, parse_amount


@pytest.mark.parametrize("num,unit,expected", [
    ("1.881", "billion", 1.881e9), ("1,000,000", None, 1e6), ("5.2", "B", 5.2e9),
    ("370", "million", 3.7e8), ("12", "k", 12e3), ("3", "bn", 3e9),
])
def test_parse_amount(num, unit, expected):
    assert parse_amount(num, unit) == pytest.approx(expected)


def one(text):
    found = extract(text)
    assert len(found) == 1, found
    return found[0]


def test_total_burned():
    c = one("TRON ECO said it has burned a total of 1.881 billion JST.")
    assert (c.kind, c.value, c.symbol, c.bound, c.usd) == ("total_burned", 1.881e9, "JST", "about", False)


def test_burned_so_far_with_floor():
    c = one("Over 2,000,000 PUMP tokens have been burned so far.")
    assert (c.kind, c.bound, c.symbol) == ("total_burned", "at_least", "PUMP")


def test_single_burn_event_is_not_a_total():
    assert extract("The team burned 5 million ABC yesterday.") == []


def test_tvl_with_verb_floor():
    c = one("Aave's TVL surpassed $40 billion on Monday.")
    assert (c.kind, c.value, c.bound, c.usd) == ("tvl", 4e10, "at_least", True)


def test_tvl_of_is_about():
    assert one("Uniswap TVL of $5.2B was reported.").bound == "about"


def test_max_supply_and_hedge():
    c = one("The token has a maximum supply of 21 million BTC.")
    assert (c.kind, c.value, c.symbol) == ("max_supply", 21e6, "BTC")
    c = one("The protocol's total supply is about 1B XYZ.")
    assert (c.kind, c.approx) == ("total_supply", True)


def test_treasury_in_dollars_flagged():
    c = one("The treasury holds $50 million in stablecoins.")
    assert c.usd is True and c.kind == "treasury"


def test_capped_supply_ceiling_word():
    c = one("Supply is capped at up to 100 million XYZ.")
    assert c.bound == "at_most"


def test_not_a_ticker():
    c = one("Total supply of 10 million USD stablecoins.")
    assert c.symbol is None


def test_noise_gives_nothing():
    assert extract("In 2025 BTC rallied while ETH lagged.") == []
    assert extract("") == []


def test_number_without_digits_before_unit_is_ignored():
    assert extract("Total supply of B tokens") == []
