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
