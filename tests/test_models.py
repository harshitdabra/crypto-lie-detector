import pytest
from pydantic import ValidationError

from backend.models import ClaimCreate, ClaimUpdate, validate_https_url
from tests.conftest import claim_payload


def test_valid_claim():
    m = ClaimCreate.model_validate(claim_payload())
    assert m.slug == "test-project-supply"


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com", "javascript:alert(1)", "ftp://x.com", "https://", "https://user:pw@example.com",
        "data:text/html,hi", "https://exa mple.com", "https://example.com/\nfoo",
    ],
)
def test_bad_urls(url):
    with pytest.raises(ValueError):
        validate_https_url(url)


@pytest.mark.parametrize(
    "field,value",
    [
        ("slug", "Bad Slug"), ("slug", "a--b"), ("slug", "<script>"), ("chain", "Eth Main"),
        ("claim_date", "10/01/2026"), ("claimed_value", float("nan")), ("claimed_value", float("inf")),
        ("token_address", "0x123"), ("evidence_links", ["https://a.com", "https://a.com"]),
        ("evidence_links", [f"https://a.com/{i}" for i in range(11)]), ("confidence", "very high"),
        ("project_name", "x" * 121), ("metric", "price"),
    ],
)
def test_rejects_bad_fields(field, value):
    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(claim_payload(**{field: value}))


def test_unknown_fields_rejected():
    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(claim_payload(approved=True))
    with pytest.raises(ValidationError):
        ClaimUpdate.model_validate({"verdict": "matches"})


def test_metric_needs_addresses():
    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(claim_payload(metric="erc20_total_supply"))
    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(
            claim_payload(metric="erc20_balance", token_address="0x" + "a" * 40)
        )
    ok = ClaimCreate.model_validate(claim_payload(metric="erc20_total_supply", token_address="0x" + "A" * 40))
    assert ok.token_address == "0x" + "a" * 40


def test_required_fields():
    data = claim_payload()
    del data["source_url"]
    with pytest.raises(ValidationError):
        ClaimCreate.model_validate(data)
