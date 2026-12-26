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
CHAIN_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

Metric = Literal["manual", "erc20_total_supply", "erc20_balance"]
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
        if not ADDRESS_RE.match(v):
            raise ValueError("address must be 0x followed by 40 hex characters")
        return v.lower()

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
    slug: str = Field(min_length=3, max_length=80)
    project_name: str = Field(min_length=1, max_length=120)
    claim_quote: str = Field(min_length=1, max_length=2000)
    source_url: str
    claim_date: str
    metric_label: str = Field(min_length=1, max_length=120)
    chain: str = Field(min_length=2, max_length=32)

    @model_validator(mode="after")
    def _metric_needs(self) -> "ClaimCreate":
        _check_metric_targets(self.metric or "manual", self.token_address, self.holder_address)
        return self


class ClaimUpdate(ClaimFields):
    pass


class ContactRequest(_Strict):
    contacted_on: str | None = None

    @field_validator("contacted_on")
    @classmethod
    def _date(cls, v: str | None) -> str | None:
        return validate_iso_date(v) if v is not None else None


def _check_metric_targets(metric: str, token: str | None, holder: str | None) -> None:
    if metric in ("erc20_total_supply", "erc20_balance") and not token:
        raise ValueError("token_address is needed for this metric")
    if metric == "erc20_balance" and not holder:
        raise ValueError("holder_address is needed for erc20_balance")


check_metric_targets = _check_metric_targets
