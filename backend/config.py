"""Settings, read once from environment variables.

Nothing secret lives in the code. Copy .env.example to .env for local work.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

MIN_ADMIN_TOKEN_LENGTH = 32

# Free public endpoints that need no account or key, two per chain so one can stand in for the other.
# RPC_URL_<CHAIN> in the environment is tried first. PUBLIC_RPC_DEFAULTS=0 turns these off.
# Hosts many projects share, so a link there is never taken as a project's own site.
SHARED_HOSTS = frozenset({
    "github.com", "github.io", "medium.com", "substack.com", "mirror.xyz", "notion.site", "gitbook.io",
    "linktr.ee", "x.com", "twitter.com", "t.me", "telegram.me", "discord.gg", "discord.com", "reddit.com",
    "youtube.com", "facebook.com", "instagram.com", "linkedin.com", "google.com", "coingecko.com",
    "coinmarketcap.com", "coinpaprika.com", "etherscan.io", "bscscan.com", "solscan.io", "tronscan.org",
    "vercel.app", "netlify.app", "pages.dev", "webflow.io", "wordpress.com", "blogspot.com", "carrd.co",
})


# Free public news feeds read for claims, added to CLAIM_FEEDS. PUBLIC_FEED_DEFAULTS=0 turns these off.
DEFAULT_CLAIM_FEEDS = (
    "https://cointelegraph.com/rss",
    "https://decrypt.co/feed",
    "https://www.theblock.co/rss.xml",
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
)


def claim_feeds(extra: list[str]) -> list[str]:
    """CLAIM_FEEDS first, then the built-in free feeds, each once."""
    out = list(dict.fromkeys(extra))
    if os.environ.get("PUBLIC_FEED_DEFAULTS", "1").strip() != "0":
        out += [u for u in DEFAULT_CLAIM_FEEDS if u not in out]
    return out


DEFAULT_RPC_URLS = {
    "ethereum": ("https://ethereum-rpc.publicnode.com", "https://eth.llamarpc.com"),
    "bsc": ("https://bsc-rpc.publicnode.com", "https://bsc-dataseed.bnbchain.org"),
    "base": ("https://base-rpc.publicnode.com", "https://mainnet.base.org"),
    "arbitrum": ("https://arbitrum-one-rpc.publicnode.com", "https://arb1.arbitrum.io/rpc"),
    "polygon": ("https://polygon-bor-rpc.publicnode.com", "https://polygon-rpc.com"),
    "optimism": ("https://optimism-rpc.publicnode.com", "https://mainnet.optimism.io"),
    "avalanche": ("https://avalanche-c-chain-rpc.publicnode.com", "https://api.avax.network/ext/bc/C/rpc"),
    "solana": ("https://api.mainnet-beta.solana.com", "https://solana-rpc.publicnode.com"),
    "tron": ("https://api.trongrid.io/jsonrpc", "https://tron-rpc.publicnode.com/jsonrpc"),
}
# Public explorers that list a token's largest holders. Only the list of addresses is taken from them;
# every balance is then read on-chain. Off unless HOLDER_LISTS=1, because they turn away requests from
# the daily run without a key.
DEFAULT_HOLDER_APIS = {
    "ethereum": "https://eth.blockscout.com",
    "base": "https://base.blockscout.com",
    "optimism": "https://optimism.blockscout.com",
    "arbitrum": "https://arbitrum.blockscout.com",
    "polygon": "https://polygon.blockscout.com",
}


def holder_api_for(chain: str) -> str | None:
    if os.environ.get("HOLDER_LISTS", "0").strip() != "1":
        return None
    return DEFAULT_HOLDER_APIS.get(chain)


# Public pages for an address, used as the "View contract" link.
DEFAULT_EXPLORER_URLS = {
    "ethereum": "https://etherscan.io/address/{address}",
    "bsc": "https://bscscan.com/address/{address}",
    "base": "https://basescan.org/address/{address}",
    "arbitrum": "https://arbiscan.io/address/{address}",
    "polygon": "https://polygonscan.com/address/{address}",
    "optimism": "https://optimistic.etherscan.io/address/{address}",
    "avalanche": "https://snowtrace.io/address/{address}",
    "solana": "https://solscan.io/account/{address}",
    "tron": "https://tronscan.org/#/address/{address}",
}


# Raw list records mapped to the public page a person can open to check the same figure.
PUBLIC_PAGES = (
    (re.compile(r"^https://api\.coingecko\.com/api/v3/coins/([a-z0-9-]+)$"), "https://www.coingecko.com/en/coins/{id}"),
    (re.compile(r"^https://api\.coinpaprika\.com/v1/tickers/([a-z0-9-]+)$"), "https://coinpaprika.com/coin/{id}/"),
)


def public_page(url: str) -> str:
    """The page a person can open for a raw list record, or the address unchanged."""
    if not isinstance(url, str):
        return url
    for pattern, page in PUBLIC_PAGES:
        m = pattern.match(url)
        if m:
            return page.replace("{id}", m.group(1))
    return url


def _defaults_on() -> bool:
    return os.environ.get("PUBLIC_RPC_DEFAULTS", "1").strip() != "0"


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

    def rpc_urls_for(self, chain: str) -> list[str]:
        """Endpoints for a chain, in the order to try them: RPC_URL_<CHAIN> first, then the free defaults."""
        key = "RPC_URL_" + chain.upper().replace("-", "_")
        urls = []
        own = os.environ.get(key, "").strip()
        if own.startswith("https://"):
            urls.append(own)
        if _defaults_on():
            urls += [u for u in DEFAULT_RPC_URLS.get(chain, ()) if u not in urls]
        return urls

    def rpc_url_for(self, chain: str) -> str | None:
        """First endpoint for a chain, or None when there is none. Only https is accepted."""
        urls = self.rpc_urls_for(chain)
        return urls[0] if urls else None

    def tvl_api_url(self) -> str | None:
        """Base address of a free TVL data service, from TVL_API_URL. Only https is accepted."""
        url = os.environ.get("TVL_API_URL", "").strip().rstrip("/")
        return url if url.startswith("https://") else None

    def explorer_url_for(self, chain: str, address: str) -> str | None:
        """Evidence link for an address, from EXPLORER_URL_<CHAIN> holding {address}."""
        key = "EXPLORER_URL_" + chain.upper().replace("-", "_")
        template = os.environ.get(key, "").strip()
        if not template.startswith("https://") or "{address}" not in template:
            template = DEFAULT_EXPLORER_URLS.get(chain, "") if _defaults_on() else ""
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
