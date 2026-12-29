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

// Token watch: plain labels for what a token's contract can do. None of them says a power will be used.
export const WATCH_FILTERS = Object.freeze({
  all: { label: "All tokens", test: () => true },
  can_mint: { label: "Can create new tokens", test: (r) => r?.can_mint === true },
  can_pause: { label: "Can pause transfers", test: (r) => r?.can_pause === true },
  can_block: { label: "Can block or freeze holders", test: (r) => r?.can_block === true },
  upgradeable: { label: "Code can be changed", test: (r) => r?.upgradeable === true },
  wallet: { label: "Controlled by one wallet", test: (r) => r?.controller === "wallet" && r?.chain !== "solana" },
  none: { label: "No powers found", test: (r) => watchFlags(r).length === 0 },
});

const CONTROLLER_LABELS = Object.freeze({
  none: "No owner",
  wallet: "Controlled by one wallet",
  contract: "Controlled by a contract (often a multisig)",
  unknown: "Owner not shown in the contract",
});

// On Solana a plain account can still be a multisig vault, so it is never called "one wallet" there.
const SOLANA_CONTROLLER_LABELS = Object.freeze({
  none: "No mint or freeze authority",
  wallet: "Authority held by an account",
  contract: "Authority held by a program",
  unknown: "Authority holder not known",
});

export function controllerLabel(value, chain) {
  const labels = chain === "solana" ? SOLANA_CONTROLLER_LABELS : CONTROLLER_LABELS;
  return labels[value] ?? labels.unknown;
}

export function watchFlags(r) {
  const solana = r?.chain === "solana";
  const out = [];
  if (r?.can_mint === true) out.push(solana ? "Mint authority set" : "Can create new tokens");
  if (r?.can_pause === true) out.push("Can pause transfers");
  if (r?.can_block === true) out.push(solana ? "Freeze authority set" : "Can block addresses");
  if (r?.upgradeable === true) out.push("Code can be changed");
  return out;
}

export function filterWatch(items, query, flag) {
  const f = Object.hasOwn(WATCH_FILTERS, flag) ? WATCH_FILTERS[flag] : WATCH_FILTERS.all;
  return filterSupply(items, query).filter((r) => f.test(r));
}
