"""Second public node for on-chain figures, and circulating supply from two listings."""

from datetime import date

import pytest

from backend.autopublish import hold_reasons
from backend.finder import supply
from backend.finder.extract import extract
from backend.finder.registry import Registry, listing_key, load_watchlist
from backend.measure import evm
from backend.measure.dispatch import NodesDisagree, NotMeasurable, Readers, measure, measure_checked
from backend.models import ClaimCreate
from tests.test_autopublish import as_row, auto_claim
from tests.test_finder import Rpc, cand, run_build, settings, watchlist  # noqa: F401

TOKEN = "0x" + "1" * 40
CLAIM = {"metric": "erc20_total_supply", "chain": "ethereum", "token_address": TOKEN}


class ByUrl:
    """A different fake node per endpoint."""

    def __init__(self, nodes):
        self.nodes = nodes

    def __call__(self, url, payload, timeout):
        node = self.nodes.get(url)
        if node is None:
            raise evm.MeasureError("down")
        return node(url, payload, timeout)


@pytest.fixture
def two_nodes(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://one.example")
    monkeypatch.setenv("PUBLIC_RPC_DEFAULTS", "1")
    from backend import config
    monkeypatch.setitem(config.DEFAULT_RPC_URLS, "ethereum", ("https://two.example",))


def test_two_nodes_that_agree(two_nodes):
    rpc = ByUrl({"https://one.example": Rpc(supply=1_000_000), "https://two.example": Rpc(supply=1_000_000)})
    assert measure_checked(CLAIM, settings(), Readers(rpc=rpc)) == (1_000_000, "agreed")


def test_two_nodes_that_disagree(two_nodes):
    rpc = ByUrl({"https://one.example": Rpc(supply=1_000_000), "https://two.example": Rpc(supply=900_000)})
    with pytest.raises(NodesDisagree):
        measure_checked(CLAIM, settings(), Readers(rpc=rpc))


def test_one_node_down(two_nodes):
    rpc = ByUrl({"https://two.example": Rpc(supply=5)})
    assert measure_checked(CLAIM, settings(), Readers(rpc=rpc)) == (5, "second_missing")


def test_only_one_node_set_up(monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://one.example")
    assert measure_checked(CLAIM, settings(), Readers(rpc=Rpc(supply=7))) == (7, "single")


def test_claim_waits_when_second_node_is_down(watchlist, two_nodes):  # noqa: F811
    reg = Registry(watchlist=load_watchlist(watchlist))
    rpc = ByUrl({"https://one.example": Rpc(supply=1_000_000)})
    out = run_build(cand("total_supply", 1_000_000, "EXM", "Example total supply is 1,000,000 EXM."), reg, rpc)
    assert out.payload["confidence"] == "medium"


def test_claim_notes_both_nodes(watchlist, two_nodes):  # noqa: F811
    reg = Registry(watchlist=load_watchlist(watchlist))
    rpc = ByUrl({"https://one.example": Rpc(supply=1_000_000), "https://two.example": Rpc(supply=1_000_000)})
    out = run_build(cand("total_supply", 1_000_000, "EXM", "Example total supply is 1,000,000 EXM."), reg, rpc)
    assert out.payload["confidence"] == "high"
    assert "two separate public nodes" in out.payload["method"]


def test_claim_skipped_when_nodes_disagree(watchlist, two_nodes):  # noqa: F811
    reg = Registry(watchlist=load_watchlist(watchlist))
    rpc = ByUrl({"https://one.example": Rpc(supply=1_000_000), "https://two.example": Rpc(supply=800_000)})
    out = run_build(cand("total_supply", 1_000_000, "EXM", "Example total supply is 1,000,000 EXM."), reg, rpc)
    assert out.payload is None and out.reason == "two public nodes gave different figures"


# -- circulating supply -------------------------------------------------------

def test_circulating_claim_is_spotted():
    (c,) = extract("Its circulating supply reached about 480 million EXM this week.")
    assert c.kind == "circulating_supply" and c.value == 480e6 and c.symbol == "EXM" and c.approx


TOP = [{"id": "example-labs", "symbol": "exm", "name": "Example Labs", "circulating_supply": 480_000_000}]
TOP_URLS = ["https://list-one.example/api/v3/coins/markets?vs_currency=usd"]


def second(value):
    return [{"id": "exm-example-labs", "symbol": "EXM", "name": "Example Labs", "circulating_supply": value}]


def test_circulating_index_keeps_both_figures_and_links():
    index = supply.circulating_index(TOP, second(482_000_000), TOP_URLS, "https://list-two.example/v1/tickers")
    entry = index[listing_key("EXM", "Example Labs")]
    assert entry["first"] == 480e6 and entry["second"] == 482e6
    assert entry["links"] == ["https://list-one.example/api/v3/coins/example-labs",
                              "https://list-two.example/v1/tickers/exm-example-labs"]


def circ_build(watchlist_path, second_value, value=480e6):  # noqa: F811
    reg = Registry(watchlist=load_watchlist(watchlist_path))
    reg.circulating = supply.circulating_index(TOP, second(second_value), TOP_URLS, "https://list-two.example/v1/tickers")
    return run_build(cand("circulating_supply", value, "EXM", "Example circulating supply is 480 million EXM."), reg)


def test_circulating_claim_uses_agreeing_listings(watchlist):  # noqa: F811
    out = circ_build(watchlist, 482e6)
    p = out.payload
    assert out.reason == "ok" and p["metric"] == "listed_circulating" and p["measured_value"] == 480e6
    assert len([link for link in p["evidence_links"] if link != p["source_url"]]) == 2
    ClaimCreate.model_validate(p)


def test_circulating_claim_skipped_when_listings_disagree(watchlist):  # noqa: F811
    out = circ_build(watchlist, 520e6)
    assert out.payload is None and out.reason == "the two listings show different circulating supply"


def test_listed_figure_never_read_as_on_chain():
    with pytest.raises(NotMeasurable):
        measure({"metric": "listed_circulating", "chain": "ethereum"}, settings())


def test_listed_match_publishes_gap_waits():
    s = settings()
    row = as_row(auto_claim(metric="listed_circulating", token_address=None))
    assert hold_reasons(row, s) == []
    gap = as_row(auto_claim(metric="listed_circulating", token_address=None),
                 verdict="partly_matches", deviation_pct=15.0, confirm_value=1, confirm_at=date.today().isoformat())
    reasons = hold_reasons(gap, s)
    assert any("no later on-chain reading can confirm" in r for r in reasons)
