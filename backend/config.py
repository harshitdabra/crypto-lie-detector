"""Settings, read once from environment variables.

Nothing secret lives in the code. Copy .env.example to .env for local work.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

MIN_ADMIN_TOKEN_LENGTH = 32


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return float(raw)


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_token: str
    allowed_origins: list[str] = field(default_factory=list)
    match_max_pct: float = 10.0
    partly_max_pct: float = 30.0
    reply_window_days: int = 5
    weekend_days: tuple[int, ...] = (5, 6)  # Monday is 0, so 5 and 6 are Saturday and Sunday
    public_rate_per_minute: int = 60
    admin_rate_per_minute: int = 30
    failed_auth_limit: int = 5
    failed_auth_lockout_seconds: int = 900
    max_body_bytes: int = 32_768
    trust_proxy: bool = False
    rpc_timeout_seconds: float = 10.0
    # Automatic publishing. Only claims that pass every check in backend/autopublish.py
    # go public by themselves; the rest stay private. AUTO_PUBLISH=0 turns it off.
    auto_publish: bool = True
    auto_max_gap_pct: float = 200.0
    auto_max_claim_age_days: int = 7
    correction_rate_per_hour: int = 5

    @property
    def admin_enabled(self) -> bool:
        return len(self.admin_token) >= MIN_ADMIN_TOKEN_LENGTH

    def rpc_url_for(self, chain: str) -> str | None:
        """RPC endpoint for a chain, from RPC_URL_<CHAIN>. Only https is accepted."""
        key = "RPC_URL_" + chain.upper().replace("-", "_")
        url = os.environ.get(key, "").strip()
        if not url.startswith("https://"):
            return None
        return url

    def tvl_api_url(self) -> str | None:
        """Base address of a free TVL data service, from TVL_API_URL. Only https is accepted."""
        url = os.environ.get("TVL_API_URL", "").strip().rstrip("/")
        return url if url.startswith("https://") else None

    def explorer_url_for(self, chain: str, address: str) -> str | None:
        """Evidence link for an address, from EXPLORER_URL_<CHAIN> holding {address}."""
        key = "EXPLORER_URL_" + chain.upper().replace("-", "_")
        template = os.environ.get(key, "").strip()
        if not template.startswith("https://") or "{address}" not in template:
            return None
        return template.replace("{address}", address)


def load_settings() -> Settings:
    match_max = _float("VERDICT_MATCH_MAX_PCT", 10.0)
    partly_max = _float("VERDICT_PARTLY_MAX_PCT", 30.0)
    if not (0 <= match_max < partly_max):
        raise ValueError("VERDICT_MATCH_MAX_PCT must be at least 0 and below VERDICT_PARTLY_MAX_PCT")
    weekend = tuple(int(d) for d in _list("WEEKEND_DAYS")) or (5, 6)
    if any(d < 0 or d > 6 for d in weekend):
        raise ValueError("WEEKEND_DAYS must use numbers 0 to 6 (Monday is 0)")
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "sqlite:///local.db"),
        admin_token=os.environ.get("ADMIN_TOKEN", ""),
        allowed_origins=_list("ALLOWED_ORIGINS"),
        match_max_pct=match_max,
        partly_max_pct=partly_max,
        reply_window_days=_int("REPLY_WINDOW_WORKING_DAYS", 5),
        weekend_days=weekend,
        public_rate_per_minute=_int("PUBLIC_RATE_PER_MINUTE", 60),
        admin_rate_per_minute=_int("ADMIN_RATE_PER_MINUTE", 30),
        trust_proxy=os.environ.get("TRUST_PROXY", "0") == "1",
        auto_publish=os.environ.get("AUTO_PUBLISH", "1").strip() != "0",
        auto_max_gap_pct=_float("AUTO_MAX_GAP_PCT", 200.0),
        auto_max_claim_age_days=_int("AUTO_MAX_CLAIM_AGE_DAYS", 7),
        correction_rate_per_hour=_int("CORRECTION_RATE_PER_HOUR", 5),
    )
