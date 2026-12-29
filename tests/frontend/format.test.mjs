import { test } from "node:test";
import assert from "node:assert/strict";
import {
  VERDICT_LABELS,
  filterSupply,
  filterWatch,
  watchFlags,
  controllerLabel,
  formatChange,
  formatUsd,
  mergeTokens,
  supplyPicture,
  worthALook,
  WATCH_HELP,
  WATCH_LABELS,
  formatCompact,
  paginate,
  sortSupply,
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
  assert.deepEqual(parseRoute("#/watch"), { name: "watch" });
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


test("supply helpers", () => {
  assert.equal(formatCompact(10000000000), "10B");
  assert.equal(formatCompact(9876543210), "9.88B");
  assert.equal(formatCompact(999982323572764.8), "999.98T");
  assert.equal(formatCompact(1500), "1.5K");
  assert.equal(formatCompact(null), "None");
  const items = [
    { name: "Beta", symbol: "B", chain: "solana", contract_supply: 5 },
    { name: "alpha", symbol: "A", chain: "ethereum", contract_supply: 9 },
    { name: "Gamma", symbol: "GMA", chain: "ethereum", contract_supply: 1 },
  ];
  assert.deepEqual(filterSupply(items, " gma ").map((r) => r.name), ["Gamma"]);
  assert.deepEqual(filterSupply(items, "SOLANA").map((r) => r.name), ["Beta"]);
  assert.equal(filterSupply(items, "").length, 3);
  assert.deepEqual(sortSupply(items, "name").map((r) => r.name), ["alpha", "Beta", "Gamma"]);
  assert.deepEqual(sortSupply(items, "supply_desc").map((r) => r.name), ["alpha", "Beta", "Gamma"]);
  assert.deepEqual(sortSupply(items, "supply_asc").map((r) => r.name), ["Gamma", "Beta", "alpha"]);
  assert.deepEqual(sortSupply(items, "bogus").map((r) => r.name), ["alpha", "Beta", "Gamma"]);
  const p = paginate(Array.from({ length: 45 }, (_, i) => i), 9, 20);
  assert.deepEqual([p.page, p.pages, p.items.length, p.total], [3, 3, 5, 45]);
  assert.deepEqual(paginate([], 1, 20), { items: [], page: 1, pages: 1, total: 0 });
});

test("token watch labels and filters", () => {
  assert.deepEqual(watchFlags({ chain: "ethereum", can_mint: true, can_pause: true, can_block: true, upgradeable: true }),
    ["Can create new tokens", "Can pause transfers", "Can block wallets", "Code can be changed"]);
  assert.deepEqual(watchFlags({ chain: "solana", can_mint: true, can_block: true }), ["Can create new tokens", "Can freeze holders' tokens"]);
  assert.deepEqual(watchFlags({}), []);
  assert.equal(controllerLabel("wallet"), "One wallet (a single key)");
  assert.match(controllerLabel("weird"), /^No owner listed in the contract/);
  assert.match(controllerLabel("wallet", "solana"), /one wallet or a multisig vault/);
  assert.deepEqual(filterWatch([{ name: "S", chain: "solana", controller: "wallet" }], "", "wallet"), []);
  const items = [{ name: "A", symbol: "A", chain: "x", can_mint: true }, { name: "B", symbol: "B", chain: "x" }];
  assert.deepEqual(filterWatch(items, "", "can_mint").map((r) => r.name), ["A"]);
  assert.deepEqual(filterWatch(items, "", "none").map((r) => r.name), ["B"]);
  assert.deepEqual(filterWatch(items, "b", "bogus").map((r) => r.name), ["B"]);
});

test("every token watch label has a plain explanation", () => {
  for (const label of Object.values(WATCH_LABELS)) assert.ok(WATCH_HELP[label]?.length > 20, label);
});

test("token context helpers", () => {
  assert.equal(formatUsd(2.8e9), "$2.8B");
  assert.equal(formatUsd(0.91234), "$0.9123");
  assert.equal(formatUsd(null), "Not available");
  assert.equal(formatChange(2.44), "+2.4%");
  assert.equal(formatChange(-0.05), "-0.1%");
  const p = supplyPicture({ circulating: 400, total: 1000, market_cap: 10, fdv: 25 });
  assert.equal(p.against, "total");
  assert.equal(Math.round(p.remainingPct), 60);
  assert.equal(p.fdvRatio, 2.5);
  assert.equal(supplyPicture({ circulating: 5 }), null);
  assert.equal(supplyPicture({ circulating: 2000, max: 1000 }).remaining, 0);
  assert.deepEqual(parseRoute("#/token/ethereum/0x" + "a".repeat(40)), { name: "token", chain: "ethereum", address: "0x" + "a".repeat(40) });
  assert.deepEqual(parseRoute("#/token/Eth/<x>"), { name: "not_found" });
});

test("tokens join and fact lists", () => {
  const big = { chain: "ethereum", token_address: "0xA", name: "Big", symbol: "B", market: { market_cap: 2e9, circulating: 10, max: 100 } };
  const small = { chain: "ethereum", token_address: "0xb", name: "Small", symbol: "S", market: { market_cap: 5, circulating: 90, max: 100 } };
  const tokens = mergeTokens([big, small], [{ chain: "ethereum", token_address: "0xa", name: "Big", symbol: "B",
    can_mint: true, controller: "wallet", upgradeable: true, market: {} }]);
  assert.equal(tokens.length, 2);
  assert.equal(tokens[0].watch.can_mint, true);
  assert.equal(tokens[0].market.market_cap, 2e9); // an empty market never replaces a full one
  tokens.push({ chain: "bsc", token_address: "0xc", name: "Tiny", symbol: "T", market: { rank: 950, market_cap: 1e7, circulating: 1, max: 100 } });
  const look = worthALook(tokens);
  assert.deepEqual(look.notCirculating.map((x) => x.t.name), ["Big"]);
  assert.deepEqual(look.mintByOneWallet.map((t) => t.name), ["Big"]);
  assert.deepEqual(look.changeable.map((t) => t.name), ["Big"]);
});
