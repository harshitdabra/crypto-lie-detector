// Pure helpers for the review page. No DOM, so they can be tested with node --test.
import { formatDate, formatNumber, formatPct } from "./format.js";

// Splits the admin list into the queues shown on the review page. Clear-cut
// automatic results publish themselves; everything in "review" is private.
export function groupClaims(items) {
  const groups = { hidden: [], review: [], waiting: [], published: [], rejected: [] };
  for (const c of Array.isArray(items) ? items : []) {
    if (!c || typeof c !== "object") continue;
    if (c.rejected) groups.rejected.push(c);
    else if (c.hidden) groups.hidden.push(c);
    else if (c.approved) groups.published.push(c);
    else if (c.preapproved) groups.waiting.push(c);
    else groups.review.push(c);
  }
  return groups;
}

export function boundWord(bound) {
  if (bound === "at_least") return "at least ";
  if (bound === "at_most") return "at most ";
  return "";
}

export function compareLine(c) {
  const unit = c.metric_unit ? ` ${c.metric_unit}` : "";
  const claimed = `${boundWord(c.claim_bound)}${formatNumber(c.claimed_value)}${unit}`;
  const measured = `${formatNumber(c.measured_value)}${unit}`;
  return `Claimed ${claimed}, measured ${measured}, gap ${formatPct(c.deviation_pct)}`;
}

// A short, neutral note the reviewer can send to the project before approving.
export function draftNote(c, days) {
  const unit = c.metric_unit ? ` ${c.metric_unit}` : "";
  const when = formatDate(c.measured_at) || "today";
  return [
    `Hi ${c.project_name} team,`,
    "",
    "I run a public site that compares figures crypto projects share with what on-chain data shows.",
    "",
    `Your figure: "${c.claim_quote}" (${c.source_url})`,
    `What I measured on ${when}: ${formatNumber(c.measured_value)}${unit}.`,
    `How: ${c.method}`,
    "",
    `If this reading misses something, please reply within ${days} working days and your reply will be shown next to the result.`,
    "",
    "Thanks",
  ].join("\n");
}

export const TOKEN_KEY = "cld_admin_token";

export function looksLikeToken(value) {
  return typeof value === "string" && value.trim().length >= 32 && !/\s/.test(value.trim());
}
