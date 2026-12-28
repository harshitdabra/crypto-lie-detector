import { test } from "node:test";
import assert from "node:assert/strict";
import {
  VERDICT_LABELS,
  formatDate,
  formatNumber,
  formatPct,
  isValidSlug,
  parseRoute,
  safeHttpsUrl,
  verdictClass,
  verdictLabel,
} from "../../public/assets/format.js";

test("verdict labels", () => {
  assert.equal(verdictLabel("matches"), "Data matches the claim");
  assert.equal(verdictLabel("does_not_match"), "Data doesn't match the claim");
  assert.equal(verdictLabel("__proto__"), "Unknown");
  assert.equal(verdictLabel("constructor"), "Unknown");
  assert.equal(verdictClass("partly_matches"), "verdict-partly-matches");
  assert.equal(verdictClass("<img>"), "verdict-unknown");
});

test("labels never use blocked words", () => {
  const blocked = /\b(fraud\w*|scam\w*|fake\w*|faking|lie[sd]?|lying|liars?)\b/i;
  for (const label of Object.values(VERDICT_LABELS)) assert.doesNotMatch(label, blocked);
});

test("only plain https links are allowed", () => {
  assert.equal(safeHttpsUrl("https://example.com/a"), "https://example.com/a");
  for (const bad of [
    "javascript:alert(1)", "JAVASCRIPT:alert(1)", "http://example.com", "data:text/html,x",
    "https://user:pw@example.com", "//example.com", "not a url", null, 42, "https://" + "a".repeat(2001),
  ]) {
    assert.equal(safeHttpsUrl(bad), null, String(bad));
  }
});

test("number and date formatting", () => {
  assert.equal(formatNumber(1234567.5), "1,234,567.5");
  assert.equal(formatNumber(null), "Not measured");
  assert.equal(formatNumber(NaN), "Not measured");
  assert.equal(formatPct(24.04), "24.0%");
  assert.equal(formatPct(undefined), "Not available");
  assert.equal(formatDate("2026-01-15"), "15 Jan 2026");
  assert.equal(formatDate("2026-01-15T10:00:00+00:00"), "15 Jan 2026");
  assert.equal(formatDate("garbage"), "");
});

test("routes", () => {
  assert.deepEqual(parseRoute(""), { name: "list" });
  assert.deepEqual(parseRoute("#/"), { name: "list" });
  assert.deepEqual(parseRoute("#/method"), { name: "method" });
  assert.deepEqual(parseRoute("#/claim/demo-alpha"), { name: "claim", slug: "demo-alpha" });
  assert.deepEqual(parseRoute("#/claim/%3Cscript%3E"), { name: "not_found" });
  assert.deepEqual(parseRoute("#/claim/%E0%A4%A"), { name: "not_found" });
  assert.deepEqual(parseRoute("#/other"), { name: "not_found" });
  assert.deepEqual(parseRoute("#/corrections"), { name: "corrections" });
  assert.deepEqual(parseRoute("#/supply"), { name: "supply" });
  assert.deepEqual(parseRoute("#/correct/demo-alpha"), { name: "correct", slug: "demo-alpha" });
  assert.deepEqual(parseRoute("#/correct/%3Cx%3E"), { name: "not_found" });
  assert.deepEqual(parseRoute("#/correct/%E0%A4%A"), { name: "not_found" });
});

test("slugs", () => {
  assert.ok(isValidSlug("abc-123"));
  assert.ok(!isValidSlug("ABC"));
  assert.ok(!isValidSlug("a--b"));
  assert.ok(!isValidSlug("a".repeat(81)));
});

test("formatClaimed shows floors and ceilings", async () => {
  const { formatClaimed } = await import("../../public/assets/format.js");
  assert.equal(formatClaimed(1000, "at_least"), "At least 1,000");
  assert.equal(formatClaimed(1000, "at_most"), "At most 1,000");
  assert.equal(formatClaimed(1000, "about"), "1,000");
  assert.equal(formatClaimed(null, "about"), "Not given");
});
