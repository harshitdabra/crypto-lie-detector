import os
import re

import pytest

from backend.models import ClaimCreate
from backend.verdict import VERDICT_LABELS
from backend.wording import BLOCKED_STEMS, find_blocked_words
from tests.conftest import claim_payload

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize(
    "text",
    [
        "This is a scam", "SCAM", "Scammers moved funds", "fraudulent numbers", "Fraud",
        "fake volume", "faked data", "the team lied", "they lie", "lying about supply",
        "a liar", "lies", "scammy project", "faking it",
    ],
)
def test_blocked_words_found(text):
    assert find_blocked_words(text)


@pytest.mark.parametrize(
    "text",
    [
        "Measured supply is 5% above the stated figure.",
        "underlie", "believe", "client", "family", "fakeroot-free", "scampi" ,
        "The value falls within 10%.", "", None,
    ],
)
def test_normal_words_pass(text):
    # "fakeroot-free" splits on the hyphen into "fakeroot", which is allowed
    assert find_blocked_words(text) == []


@pytest.mark.parametrize("field", ["verdict_summary", "method", "metric_label"])
def test_model_rejects_blocked_words(field):
    with pytest.raises(ValueError):
        ClaimCreate.model_validate(claim_payload(**{field: "This looks like a scam"}))


def test_claim_quote_is_not_filtered():
    # The quote is the project's own words, so it is stored exactly as said.
    m = ClaimCreate.model_validate(claim_payload(claim_quote="We are not a scam, supply is 1M."))
    assert "scam" in m.claim_quote


def test_verdict_labels_are_clean():
    for label in VERDICT_LABELS.values():
        assert find_blocked_words(label) == []


def test_frontend_labels_are_clean():
    path = os.path.join(ROOT, "public", "assets", "format.js")
    text = open(path, encoding="utf-8").read()
    labels = re.findall(r':\s*"([^"]+)"', text)
    assert labels, "expected labels in format.js"
    for label in labels:
        assert find_blocked_words(label) == [], label


def test_stems_listed():
    assert set(BLOCKED_STEMS) == {"fraud", "scam", "fake", "lie"}


@pytest.mark.parametrize(
    "text",
    [
        "they misled holders", "misleading supply", "a rug pull", "rugpull", "the team rugged",
        "price manipulation", "a ponzi", "stolen funds", "dishonest team", "illegal sale",
        "false claims", "falsely said", "deceptive", "they cheated", "defrauded",
    ],
)
def test_intent_words_found(text):
    assert find_blocked_words(text)


@pytest.mark.parametrize("text", ["stealth launch", "falsehood-free", "illegible", "the claim is not true to the data"])
def test_intent_check_leaves_plain_words(text):
    assert find_blocked_words(text) == []


def test_site_copy_is_clean():
    for rel in ("public/index.html", "public/assets/app.js", "README.md"):
        text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        # the site name is the one place these words may appear
        text = text.replace("Crypto Lie Detector", "").replace("crypto-lie-detector", "")
        assert find_blocked_words(text) == [], (rel, find_blocked_words(text))
