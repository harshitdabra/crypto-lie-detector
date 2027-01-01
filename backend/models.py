"""Input validation. Every admin write goes through these models."""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .wording import check_wording

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PAGE_RE = re.compile(r"^#/[A-Za-z0-9/_.\-]{0,180}$")
CHAIN_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
TRON_ADDRESS_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")
SOLANA_ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
METRIC_REF_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,79}$")

Metric = Literal[
    "manual", "erc20_total_supply", "erc20_balance", "erc20_cap",
    "native_balance", "spl_total_supply", "spl_balance", "tvl_usd",
    "fees_usd", "revenue_usd", "dex_volume_usd", "listed_circulating",
]
Bound = Literal["about", "at_least", "at_most"]
Origin = Literal["manual", "auto"]
Confidence = Literal["high", "medium", "low"]
ReplyStatus = Literal["not_contacted", "awaiting_reply", "replied", "no_reply"]


def validate_https_url(value: str) -> str:
    value = value.strip()
    if len(value) > 2000:
        raise ValueError("link is too long")
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("link must start with https://")
    if parts.username or parts.password:
        raise ValueError("link must not contain a user name or password")
    if any(ch.isspace() for ch in value) or any(ord(ch) < 32 for ch in value):
        raise ValueError("link must not contain spaces or control characters")
    return value


def validate_iso_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError("date must be YYYY-MM-DD") from exc


def validate_number(value: float | None) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        raise ValueError("number must be finite")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClaimFields(_Strict):
    """Fields shared by create and update. All optional here; ClaimCreate requires some."""

    slug: str | None = Field(default=None, min_length=3, max_length=80)
    project_name: str | None = Field(default=None, min_length=1, max_length=120)
    claim_quote: str | None = Field(default=None, min_length=1, max_length=2000)
    source_url: str | None = None
    claim_date: str | None = None
    metric: Metric | None = None
    metric_label: str | None = Field(default=None, min_length=1, max_length=120)
    metric_unit: str | None = Field(default=None, max_length=40)
    claimed_value: float | None = None
    claim_bound: Bound | None = None
    metric_ref: str | None = None
    chain: str | None = Field(default=None, min_length=2, max_length=32)
    token_address: str | None = None
    holder_address: str | None = None
    method: str | None = Field(default=None, max_length=4000)
    measured_value: float | None = None
    force_cannot_verify: bool | None = None
    confidence: Confidence | None = None
    verdict_summary: str | None = Field(default=None, max_length=4000)
    evidence_links: list[str] | None = Field(default=None, max_length=10)
    reply_status: ReplyStatus | None = None
    project_reply: str | None = Field(default=None, max_length=4000)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v is not None and not SLUG_RE.match(v):
            raise ValueError("slug may use lower-case letters, numbers and single hyphens")
        return v

    @field_validator("chain")
    @classmethod
    def _chain(cls, v: str | None) -> str | None:
        if v is not None and not CHAIN_RE.match(v):
            raise ValueError("chain may use lower-case letters, numbers and hyphens")
        return v

    @field_validator("source_url")
    @classmethod
    def _source(cls, v: str | None) -> str | None:
        return validate_https_url(v) if v is not None else None

    @field_validator("evidence_links")
    @classmethod
    def _evidence(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned = [validate_https_url(link) for link in v]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("evidence links must not repeat")
        return cleaned

    @field_validator("claim_date")
    @classmethod
    def _date(cls, v: str | None) -> str | None:
        return validate_iso_date(v) if v is not None else None

    @field_validator("token_address", "holder_address")
    @classmethod
    def _address(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if ADDRESS_RE.match(v):
            return v.lower()
        if TRON_ADDRESS_RE.match(v) or SOLANA_ADDRESS_RE.match(v):
            return v  # base58 addresses are case sensitive
        raise ValueError("address must be 0x followed by 40 hex characters, or a Tron or Solana address")

    @field_validator("metric_ref")
    @classmethod
    def _ref(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not METRIC_REF_RE.match(v):
            raise ValueError("metric_ref may use lower-case letters, numbers, dots and hyphens")
        return v

    @field_validator("claimed_value", "measured_value")
    @classmethod
    def _finite(cls, v: float | None) -> float | None:
        return validate_number(v)

    @field_validator("verdict_summary")
    @classmethod
    def _summary_words(cls, v: str | None) -> str | None:
        check_wording(v, "verdict_summary")
        return v

    @field_validator("method")
    @classmethod
    def _method_words(cls, v: str | None) -> str | None:
        check_wording(v, "method")
        return v

    @field_validator("metric_label")
    @classmethod
    def _label_words(cls, v: str | None) -> str | None:
        check_wording(v, "metric_label")
        return v


class ClaimCreate(ClaimFields):
    origin: Origin = "manual"
    slug: str = Field(min_length=3, max_length=80)
    project_name: str = Field(min_length=1, max_length=120)
    claim_quote: str = Field(min_length=1, max_length=2000)
    source_url: str
    claim_date: str
    metric_label: str = Field(min_length=1, max_length=120)
    chain: str = Field(min_length=2, max_length=32)

    @model_validator(mode="after")
    def _metric_needs(self) -> "ClaimCreate":
        _check_metric_targets(
            self.metric or "manual", self.token_address, self.holder_address, self.chain, self.metric_ref
        )
        return self


class ClaimUpdate(ClaimFields):
    pass


EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def _plain_text(value: str, name: str) -> str:
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in value) or "\x7f" in value:
        raise ValueError(f"{name} must not contain control characters")
    return value


class CorrectionCreate(_Strict):
    """A request sent from the public site. Stored privately, never shown on the site."""

    slug: str | None = Field(default=None, min_length=3, max_length=80)
    page: str = Field(default="", max_length=200)
    kind: Literal["correction", "takedown", "reply"]
    relation: Literal["project", "other"]
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    message: str = Field(min_length=10, max_length=4000)
    website: str = Field(default="", max_length=200)  # left empty by people; bots fill it in

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v is not None and not SLUG_RE.match(v):
            raise ValueError("unknown page")
        return v

    @field_validator("page")
    @classmethod
    def _page(cls, v: str) -> str:
        if v and not PAGE_RE.match(v):
            raise ValueError("unknown page")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        if not EMAIL_RE.match(v):
            raise ValueError("enter a valid email address")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if "\n" in v or "\t" in v:
            raise ValueError("name must be on one line")
        return _plain_text(v, "name")

    @field_validator("message")
    @classmethod
    def _message(cls, v: str) -> str:
        return _plain_text(v, "message")


class SupplyContract(_Strict):
    chain: str = Field(min_length=2, max_length=32)
    address: str = Field(min_length=10, max_length=64)
    link: str = Field(default="", max_length=2000)

    @field_validator("link")
    @classmethod
    def _link(cls, v: str) -> str:
        return validate_https_url(v) if v else ""

    @model_validator(mode="after")
    def _fits(self) -> "SupplyContract":
        if not CHAIN_RE.match(self.chain) or not address_fits_chain(self.address, self.chain):
            raise ValueError("contract address doesn't fit the chain")
        return self


class Market(_Strict):
    """Market context for one token on the day it was checked. Every field is optional."""
    rank: int | None = Field(default=None, ge=1, le=100_000)
    price: float | None = None
    market_cap: float | None = None
    fdv: float | None = None
    circulating: float | None = None
    total: float | None = None
    max: float | None = None
    change_24h: float | None = None

    @field_validator("price", "market_cap", "fdv", "circulating", "total", "max")
    @classmethod
    def _amount(cls, v: float | None) -> float | None:
        if v is not None and (not math.isfinite(v) or v < 0):
            raise ValueError("number must be finite, zero or more")
        return v

    @field_validator("change_24h")
    @classmethod
    def _change(cls, v: float | None) -> float | None:
        if v is not None and (not math.isfinite(v) or not -100 <= v <= 100_000):
            raise ValueError("change out of range")
        return v


SUMMARY_KEYS = (
    "supply_compared", "supply_matched", "contracts_read", "can_mint", "one_wallet", "stories_read",
    "official_sites", "official_posts", "claims_spotted", "claims_saved",
)


class RunSummary(_Strict):
    day: str
    counts: dict[str, int]

    @field_validator("day")
    @classmethod
    def _day(cls, v: str) -> str:
        return validate_iso_date(v)

    @field_validator("counts")
    @classmethod
    def _counts(cls, v: dict[str, int]) -> dict[str, int]:
        if set(v) - set(SUMMARY_KEYS) or any(not 0 <= n <= 10_000_000 for n in v.values()):
            raise ValueError("unknown count or count out of range")
        return v


class SupplyRow(_Strict):
    symbol: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    chain: str = Field(min_length=2, max_length=32)
    token_address: str
    listed_max: float | None = None
    listed_total: float | None = None
    contract_supply: float
    status: Literal["within_max", "matches_total"]
    links: list[str] = Field(min_length=1, max_length=3)
    contracts: list[SupplyContract] = Field(default_factory=list, max_length=8)
    checked_on: str
    market: Market | None = None

    @field_validator("chain")
    @classmethod
    def _chain(cls, v: str) -> str:
        if not CHAIN_RE.match(v):
            raise ValueError("bad chain")
        return v

    @field_validator("listed_max", "listed_total", "contract_supply")
    @classmethod
    def _finite(cls, v: float | None) -> float | None:
        if v is not None and (not math.isfinite(v) or v < 0):
            raise ValueError("number must be finite, zero or more")
        return v

    @field_validator("links")
    @classmethod
    def _links(cls, v: list[str]) -> list[str]:
        return [validate_https_url(x) for x in v]

    @field_validator("checked_on")
    @classmethod
    def _date(cls, v: str) -> str:
        return validate_iso_date(v)

    @field_validator("symbol", "name")
    @classmethod
    def _plain(cls, v: str) -> str:
        if any(ord(ch) < 32 for ch in v) or "<" in v or ">" in v:
            raise ValueError("plain text only")
        return v

    @model_validator(mode="after")
    def _address(self) -> "SupplyRow":
        if self.chain == "multi-chain":
            if len(self.contracts) < 2 or self.token_address not in {c.address for c in self.contracts}:
                raise ValueError("a token on several chains needs its contracts")
        elif not address_fits_chain(self.token_address, self.chain):
            raise ValueError("token_address doesn't fit the chain")
        return self


class TopHolder(_Strict):
    address: str = Field(pattern=r"^0x[0-9a-f]{40}$")
    pct: float = Field(ge=0, le=100)
    kind: Literal["contract", "wallet", "unknown"]


class WatchRow(_Strict):
    symbol: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    chain: str = Field(min_length=2, max_length=32)
    token_address: str
    can_mint: bool
    can_pause: bool
    can_block: bool
    upgradeable: bool
    controller: Literal["none", "wallet", "contract", "unknown"]
    controller_address: str = Field(default="", max_length=64)
    top10_pct: float | None = None
    link: str = Field(default="", max_length=2000)
    checked_on: str
    market: Market | None = None
    top_holders: list[TopHolder] = Field(default_factory=list, max_length=10)
    holders_as_of: str = Field(default="", max_length=25)
    holders_block: int | None = Field(default=None, ge=0)
    holders_note: str = Field(default="", max_length=300)

    @field_validator("holders_as_of")
    @classmethod
    def _as_of(cls, v: str) -> str:
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", v):
            raise ValueError("holders_as_of must look like 2027-01-02T05:20:00Z")
        return v

    @field_validator("holders_note")
    @classmethod
    def _note(cls, v: str) -> str:
        if any(ord(ch) < 32 for ch in v) or "<" in v or ">" in v:
            raise ValueError("plain text only")
        return v

    @field_validator("symbol", "name")
    @classmethod
    def _plain(cls, v: str) -> str:
        if any(ord(ch) < 32 for ch in v) or "<" in v or ">" in v:
            raise ValueError("plain text only")
        return v

    @field_validator("link")
    @classmethod
    def _link(cls, v: str) -> str:
        return validate_https_url(v) if v else ""

    @field_validator("top10_pct")
    @classmethod
    def _pct(cls, v: float | None) -> float | None:
        if v is not None and (not math.isfinite(v) or not 0 <= v <= 100):
            raise ValueError("share must be 0 to 100")
        return v

    @field_validator("checked_on")
    @classmethod
    def _date(cls, v: str) -> str:
        return validate_iso_date(v)

    @model_validator(mode="after")
    def _addresses(self) -> "WatchRow":
        if not CHAIN_RE.match(self.chain) or not address_fits_chain(self.token_address, self.chain):
            raise ValueError("token_address doesn't fit the chain")
        if self.controller_address and not (
            address_fits_chain(self.controller_address, self.chain) or ADDRESS_RE.match(self.controller_address)
        ):
            raise ValueError("controller_address doesn't fit the chain")
        return self


class WatchUpload(_Strict):
    replace: bool = False
    rows: list[WatchRow] = Field(max_length=50)


class SupplyUpload(_Strict):
    replace: bool = False
    rows: list[SupplyRow] = Field(max_length=50)


class SecondReading(_Strict):
    measured_value: float

    @field_validator("measured_value")
    @classmethod
    def _finite(cls, v: float) -> float:
        out = validate_number(v)
        if out is None or out < 0:
            raise ValueError("measured_value must be a finite number, zero or more")
        return out


class ContactRequest(_Strict):
    contacted_on: str | None = None

    @field_validator("contacted_on")
    @classmethod
    def _date(cls, v: str | None) -> str | None:
        return validate_iso_date(v) if v is not None else None


NEEDS_TOKEN = ("erc20_total_supply", "erc20_balance", "erc20_cap", "spl_total_supply", "spl_balance")
NEEDS_HOLDER = ("erc20_balance", "spl_balance", "native_balance")
SOLANA_METRICS = ("spl_total_supply", "spl_balance")


def address_fits_chain(address: str, chain: str) -> bool:
    if chain == "solana":
        return bool(SOLANA_ADDRESS_RE.match(address)) and not address.startswith("0x")
    if chain == "tron":
        return bool(TRON_ADDRESS_RE.match(address) or ADDRESS_RE.match(address))
    return bool(ADDRESS_RE.match(address))


def _check_metric_targets(
    metric: str,
    token: str | None,
    holder: str | None,
    chain: str | None = None,
    metric_ref: str | None = None,
) -> None:
    if metric in NEEDS_TOKEN and not token:
        raise ValueError("token_address is needed for this metric")
    if metric in NEEDS_HOLDER and not holder:
        raise ValueError(f"holder_address is needed for {metric}")
    if metric == "tvl_usd" and not metric_ref:
        raise ValueError("metric_ref (the protocol name used by the TVL service) is needed for tvl_usd")
    if metric in ("fees_usd", "revenue_usd", "dex_volume_usd"):
        protocol, _, period = (metric_ref or "").rpartition(".")
        if not protocol or period not in ("24h", "7d", "30d", "all"):
            raise ValueError("metric_ref must be the protocol name, a dot and 24h, 7d, 30d or all")
    if metric in SOLANA_METRICS and chain is not None and chain != "solana":
        raise ValueError(f"{metric} only works on chain 'solana'")
    if metric.startswith("erc20_") and chain == "solana":
        raise ValueError("use spl_total_supply or spl_balance on Solana")
    if chain is not None:
        for name, addr in (("token_address", token), ("holder_address", holder)):
            if addr and not address_fits_chain(addr, chain):
                raise ValueError(f"{name} is not a valid address for chain '{chain}'")


check_metric_targets = _check_metric_targets
