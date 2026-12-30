// Pure helpers. No DOM, so they can be tested with node --test.

export const VERDICT_LABELS = Object.freeze({
  matches: "Data matches the claim",
  partly_matches: "Data partly matches the claim",
  does_not_match: "Data doesn't match the claim",
  cannot_verify: "Can't verify",
});

export const CONFIDENCE_LABELS = Object.freeze({
  high: "High confidence",
  medium: "Medium confidence",
  low: "Low confidence",
});

export const REPLY_LABELS = Object.freeze({
  not_contacted: "No reply on file. The project can reply using the link below.",
  awaiting_reply: "Waiting for the project to reply",
  replied: "Project replied",
  no_reply: "Project did not reply in time",
});

export function verdictLabel(verdict) {
  return Object.hasOwn(VERDICT_LABELS, verdict) ? VERDICT_LABELS[verdict] : "Unknown";
}

export function verdictClass(verdict) {
  return Object.hasOwn(VERDICT_LABELS, verdict) ? `verdict-${verdict.replaceAll("_", "-")}` : "verdict-unknown";
}

// Only plain https links are ever turned into clickable links.
export function safeHttpsUrl(value) {
  if (typeof value !== "string" || value.length > 2000) return null;
  let url;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username || url.password || !url.hostname) return null;
  return url.href;
}

export function formatNumber(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Not measured";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value);
}

// "at least 1,000" for claims worded "over 1,000", "at most" for "capped at".
export function formatClaimed(value, bound) {
  const prefix = bound === "at_least" ? "At least " : bound === "at_most" ? "At most " : "";
  const text = formatNumber(value);
  return text === "Not measured" ? "Not given" : prefix + text;
}

export function formatPct(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Not available";
  return `${value.toFixed(1)}%`;
}

export function formatDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}/.test(value)) return "";
  const d = new Date(`${value.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function isValidSlug(slug) {
  return typeof slug === "string" && slug.length <= 80 && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug);
}

// "#/claim/some-slug" -> { name: "claim", slug: "some-slug" }
export function parseRoute(hash) {
  const path = (hash || "").replace(/^#/, "") || "/";
  if (path === "/" || path === "") return { name: "list" };
  if (path === "/method") return { name: "method" };
  if (path === "/corrections") return { name: "corrections" };
  if (path === "/supply") return { name: "supply" };
  if (path === "/watch") return { name: "watch" };
  const t = path.match(/^\/token\/([a-z0-9-]{2,32})\/([A-Za-z0-9]{20,64})$/);
  if (t) return { name: "token", chain: t[1], address: t[2] };
  const c = path.match(/^\/correct\/([^/?#]+)$/);
  if (c) {
    let slug;
    try {
      slug = decodeURIComponent(c[1]);
    } catch {
      return { name: "not_found" };
    }
    return isValidSlug(slug) ? { name: "correct", slug } : { name: "not_found" };
  }
  const m = path.match(/^\/claim\/([^/?#]+)$/);
  if (m) {
    let slug;
    try {
      slug = decodeURIComponent(m[1]);
    } catch {
      return { name: "not_found" };
    }
    return isValidSlug(slug) ? { name: "claim", slug } : { name: "not_found" };
  }
  return { name: "not_found" };
}

// Short numbers for headlines: 10,000,000,000 -> "10B".
export function formatCompact(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "None";
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(value);
}

export const SUPPLY_STATUS = Object.freeze({
  within_max: "Within listed maximum",
  matches_total: "Matches listed total",
});

export function filterSupply(items, query) {
  const list = Array.isArray(items) ? items : [];
  const q = typeof query === "string" ? query.trim().toLowerCase() : "";
  if (!q) return list;
  return list.filter((r) => [r?.name, r?.symbol, r?.chain].some((v) => typeof v === "string" && v.toLowerCase().includes(q)));
}

const byName = (a, b) => String(a?.name ?? "").localeCompare(String(b?.name ?? ""), "en", { sensitivity: "base" });
const supplyOf = (r) => (typeof r?.contract_supply === "number" ? r.contract_supply : 0);

export const SUPPLY_SORTS = Object.freeze({
  name: { label: "Name, A to Z", compare: byName },
  supply_desc: { label: "Supply, largest first", compare: (a, b) => supplyOf(b) - supplyOf(a) || byName(a, b) },
  supply_asc: { label: "Supply, smallest first", compare: (a, b) => supplyOf(a) - supplyOf(b) || byName(a, b) },
  chain: { label: "Chain", compare: (a, b) => String(a?.chain).localeCompare(String(b?.chain)) || byName(a, b) },
});

export function sortSupply(items, key) {
  const sort = Object.hasOwn(SUPPLY_SORTS, key) ? SUPPLY_SORTS[key] : SUPPLY_SORTS.name;
  return [...(Array.isArray(items) ? items : [])].sort(sort.compare);
}

export function paginate(items, page, perPage) {
  const list = Array.isArray(items) ? items : [];
  const per = Math.max(1, Math.floor(perPage) || 20);
  const pages = Math.max(1, Math.ceil(list.length / per));
  const current = Math.min(Math.max(1, Math.floor(page) || 1), pages);
  return { items: list.slice((current - 1) * per, current * per), page: current, pages, total: list.length };
}

// "4,910,000,000 COTI (4.91B)": the exact figure, then a short one people can read at a glance.
export function withCompact(value, unit = "") {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Not available";
  const u = unit ? ` ${unit}` : "";
  return `${formatNumber(value)}${u} (${formatCompact(value)})`;
}

// The site name from a link ("example.com"), so a source is named by the site a person will land on.
export function siteName(url) {
  const safe = safeHttpsUrl(url);
  if (!safe) return "";
  return new URL(safe).hostname.replace(/^www\./, "");
}

// Results from the daily supply check compare a listed figure, not words a project wrote.
export function isListedResult(c) {
  return typeof c?.metric_label === "string" && c.metric_label.endsWith("as listed");
}

export function claimText(c) {
  if (!isListedResult(c)) return `"${c?.claim_quote ?? ""}"`;
  const what = c.metric_label.replace(/ as listed$/, "").toLowerCase();
  const prefix = c.claim_bound === "at_most" ? "at most " : "";
  return `Listed ${what}: ${prefix}${withCompact(c.claimed_value, c.metric_unit)}`;
}

export const WATCH_LABELS = Object.freeze({
  mint: "Can create new tokens",
  pause: "Can pause transfers",
  block: "Can block wallets",
  freeze: "Can freeze holders' tokens",
  upgrade: "Code can be changed",
  clean: "No admin controls found",
});

export const WATCH_HELP = Object.freeze({
  [WATCH_LABELS.mint]: "The contract has a function that adds new tokens to the supply.",
  [WATCH_LABELS.pause]: "The contract has a function that can stop all transfers for a while.",
  [WATCH_LABELS.block]: "The contract has a function that can stop chosen wallets from moving their tokens.",
  [WATCH_LABELS.freeze]: "A freeze authority is set, so chosen holders' tokens can be frozen.",
  [WATCH_LABELS.upgrade]: "The contract is a proxy, so the code behind it can be swapped for new code.",
  [WATCH_LABELS.clean]: "None of the four controls above was found in the contract code.",
});

export const WATCH_FILTERS = Object.freeze({
  all: { label: "All tokens", test: () => true },
  can_mint: { label: WATCH_LABELS.mint, test: (r) => r?.can_mint === true },
  can_pause: { label: WATCH_LABELS.pause, test: (r) => r?.can_pause === true },
  can_block: { label: "Can block wallets or freeze tokens", test: (r) => r?.can_block === true },
  upgradeable: { label: WATCH_LABELS.upgrade, test: (r) => r?.upgradeable === true },
  wallet: { label: "Controlled by one wallet", test: (r) => r?.controller === "wallet" && r?.chain !== "solana" },
  none: { label: WATCH_LABELS.clean, test: (r) => watchFlags(r).length === 0 },
});

const CONTROLLER_LABELS = Object.freeze({
  none: "No owner. Control was given up",
  wallet: "One wallet (a single key)",
  contract: "Another contract, often a multisig that needs several signers",
  unknown: "No owner listed in the contract. Control may be set by roles instead",
});

const SOLANA_CONTROLLER_LABELS = Object.freeze({
  none: "No one. Nobody can create new tokens or freeze holders",
  wallet: "An account, which can be one wallet or a multisig vault",
  contract: "A program",
  unknown: "Could not be read",
});

export function controllerLabel(value, chain) {
  const labels = chain === "solana" ? SOLANA_CONTROLLER_LABELS : CONTROLLER_LABELS;
  return labels[value] ?? labels.unknown;
}

export function watchFlags(r) {
  const out = [];
  if (r?.can_mint === true) out.push(WATCH_LABELS.mint);
  if (r?.can_pause === true) out.push(WATCH_LABELS.pause);
  if (r?.can_block === true) out.push(r?.chain === "solana" ? WATCH_LABELS.freeze : WATCH_LABELS.block);
  if (r?.upgradeable === true) out.push(WATCH_LABELS.upgrade);
  return out;
}

export function filterWatch(items, query, flag) {
  const f = Object.hasOwn(WATCH_FILTERS, flag) ? WATCH_FILTERS[flag] : WATCH_FILTERS.all;
  return filterSupply(items, query).filter((r) => f.test(r));
}

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);

export function formatUsd(value) {
  const v = num(value);
  if (v === null) return "Not available";
  if (v >= 100000) return `$${formatCompact(v)}`;
  const digits = v >= 1 ? 2 : v >= 0.01 ? 4 : 8;
  return `$${new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(v)}`;
}

export function formatChange(value) {
  const v = num(value);
  if (v === null) return "Not available";
  return `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
}

export function tokenKey(chain, address) {
  return `${String(chain)}:${String(address).toLowerCase()}`;
}

export function tokenHref(chain, address) {
  return `#/token/${encodeURIComponent(chain)}/${encodeURIComponent(address)}`;
}

export function supplyPicture(market) {
  const circulating = num(market?.circulating);
  const max = num(market?.max);
  const total = num(market?.total);
  const cap = max ?? total;
  if (circulating === null || cap === null || cap <= 0) return null;
  const share = Math.min(circulating / cap, 1);
  const mc = num(market?.market_cap);
  const fdv = num(market?.fdv);
  return {
    circulating,
    cap,
    against: max !== null ? "maximum" : "total",
    circulatingPct: share * 100,
    remainingPct: (1 - share) * 100,
    remaining: Math.max(cap - circulating, 0),
    fdvRatio: mc && fdv && mc > 0 ? fdv / mc : null,
  };
}

export function mergeTokens(supplyItems, watchItems) {
  const map = new Map();
  const add = (row, kind) => {
    if (!row || typeof row.chain !== "string" || typeof row.token_address !== "string") return;
    const key = tokenKey(row.chain, row.token_address);
    const t = map.get(key) ?? { chain: row.chain, token_address: row.token_address, name: row.name, symbol: row.symbol,
      market: {}, supply: null, watch: null };
    t[kind] = row;
    if (row.market && Object.keys(row.market).length) t.market = row.market;
    map.set(key, t);
  };
  (Array.isArray(supplyItems) ? supplyItems : []).forEach((r) => add(r, "supply"));
  (Array.isArray(watchItems) ? watchItems : []).forEach((r) => add(r, "watch"));
  return [...map.values()];
}

const capOf = (t) => num(t?.market?.market_cap) ?? 0;
const isLarge = (t) => (num(t?.market?.rank) !== null ? t.market.rank <= 300 : capOf(t) >= 1e8);

export function worthALook(tokens, size = 5) {
  const list = Array.isArray(tokens) ? tokens : [];
  const notCirculating = list
    .map((t) => ({ t, p: supplyPicture(t.market) }))
    .filter(({ t, p }) => p && p.remainingPct >= 30 && isLarge(t) && !classifyToken(t, t.watch).issuerLike)
    .sort((a, b) => b.p.remainingPct - a.p.remainingPct || capOf(b.t) - capOf(a.t))
    .slice(0, size);
  const mintByOneWallet = list
    .filter((t) => !classifyToken(t, t.watch).expected)
    .filter((t) => t.watch?.can_mint === true && t.watch?.controller === "wallet" && t.chain !== "solana")
    .sort((a, b) => capOf(b) - capOf(a))
    .slice(0, size);
  const changeable = list
    .filter((t) => t.watch?.upgradeable === true && t.watch?.controller === "wallet" && t.chain !== "solana")
    .filter((t) => !classifyToken(t, t.watch).expected)
    .sort((a, b) => capOf(b) - capOf(a))
    .slice(0, size);
  return { notCirculating, mintByOneWallet, changeable };
}

export const ISSUER_TOKENS = Object.freeze({
  "ethereum:0x68749665ff8d2d112fa859aa293f07a622782f38": { issuer: "Tether", backing: "physical gold" },
  "ethereum:0x45804880de22913dafe09f4980848ece6ecbaf78": { issuer: "Paxos", backing: "physical gold" },
  "ethereum:0xdac17f958d2ee523a2206206994597c13d831ec7": { issuer: "Tether", backing: "US dollar reserves" },
  "ethereum:0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": { issuer: "Circle", backing: "US dollar reserves" },
  "ethereum:0x4fabb145d64652a948d72533023f6e7a623c7c53": { issuer: "Paxos", backing: "US dollar reserves" },
});

const EXCHANGE_TOKENS = new Set(["BNB", "OKB", "LEO", "CRO", "GT", "KCS", "BGB", "HT", "MX", "WBT", "BTSE", "HSK", "NEXO", "BIT"]);

const TYPE_TEXT = Object.freeze({
  issuer: { label: "Issuer-backed", note: (i) => `Issued by ${i.issuer} and backed by ${i.backing}. The issuer creates tokens when people buy, removes them when they redeem, and can update the contract. These controls are how tokens like this are normally run.` },
  stablecoin: { label: "Stablecoin", note: () => "A stablecoin. New tokens are created when people deposit and removed when they redeem, so controls like these are part of how it works." },
  tokenized: { label: "Tokenized asset", note: () => "A token that tracks an asset held by its issuer, such as a share or a commodity. The issuer creates and removes tokens as people buy and redeem." },
  wrapped: { label: "Wrapped or staked", note: () => "A wrapped, bridged or staked version of another asset. Tokens are created when the original is deposited and removed when it is withdrawn, so a mint function is expected." },
  exchange: { label: "Exchange token", note: () => "The token of a crypto exchange, which manages its supply, often with published burn programs." },
  governed: { label: "", note: () => "Its controls are held by another contract, usually a multisig or the project's governance, so no single key can use them alone." },
  renounced: { label: "", note: () => "No owner is set, so owner-only functions can't be used. Other roles in the contract may still hold some controls." },
});

function hasPowers(w) {
  return Boolean(w && (w.can_mint || w.can_pause || w.can_block || w.upgradeable));
}

export function classifyToken(token, watch) {
  const name = String(token?.name ?? "");
  const symbol = String(token?.symbol ?? "").toUpperCase();
  const price = num(token?.market?.price);
  const issuer = ISSUER_TOKENS[tokenKey(token?.chain, token?.token_address)];
  let type = "other";
  if (issuer) type = "issuer";
  else if (/tokenized stock|\(xstock\)|tokenized (gold|silver|treasur)/i.test(name) || (/\bgold\b/i.test(name) && price !== null && price > 500)) type = "tokenized";
  else if (price !== null && Math.abs(price - 1) <= 0.015 && /usd|eur|dai|stable/i.test(`${name} ${symbol}`)) type = "stablecoin";
  else if (/^(wrapped|bridged)\b|\bstaked\b|liquid staking|restaked/i.test(name) || /^(W|CB|ST|R)(BTC|ETH|SOL|BNB)$/.test(symbol)) type = "wrapped";
  else if (EXCHANGE_TOKENS.has(symbol) || /(exchange|platform) token/i.test(name)) type = "exchange";
  const controller = watch?.controller;
  const solana = token?.chain === "solana";
  if (type === "other" && controller === "contract" && !solana) type = "governed";
  if (type === "other" && controller === "none") type = "renounced";
  const text = TYPE_TEXT[type];
  const expected = type !== "other";
  return {
    type,
    label: text?.label ?? "",
    note: text ? text.note(issuer) : "",
    expected,
    issuerLike: ["issuer", "stablecoin", "tokenized", "wrapped"].includes(type),
    review: !expected && hasPowers(watch) && (controller === "unknown" || !controller),
  };
}

export function needsReview(tokens) {
  return (Array.isArray(tokens) ? tokens : []).filter((t) => classifyToken(t, t.watch).review);
}
