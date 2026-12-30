// Runs the real app.js against a tiny fake page, so rendering errors show up
// in tests without needing a browser.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeNode {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attrs = {};
    this.className = "";
    this.text = "";
    this.value = "";
    this.listeners = {};
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  get textContent() {
    return this.text + this.children.map((c) => c.textContent).join("");
  }
  findAll(pred, out = []) {
    if (pred(this)) out.push(this);
    for (const c of this.children) if (c instanceof FakeNode) c.findAll(pred, out);
    return out;
  }
}
class FakeText extends FakeNode {
  constructor(t) { super("#text"); this.text = t; }
}

const appRoot = new FakeNode("main");
const listeners = {};
let responses = {};
const sent = [];

globalThis.Node = FakeNode;
globalThis.document = {
  getElementById: () => appRoot,
  createElement: (t) => new FakeNode(t),
  createTextNode: (t) => new FakeText(t),
};
globalThis.window = {
  location: { hash: "" },
  addEventListener: (name, fn) => { listeners[name] = fn; },
  scrollTo: () => {},
};
globalThis.fetch = async (path, opts = {}) => {
  if (opts.method === "POST") sent.push({ path, body: JSON.parse(opts.body) });
  const key = Object.keys(responses).find((k) => path.startsWith(k));
  if (!key) return { ok: false, status: 404, json: async () => ({}) };
  const [status, body] = responses[key];
  return { ok: status < 400, status, json: async () => body };
};

const claim = {
  slug: "demo-alpha",
  project_name: "<img src=x onerror=alert(1)>",
  claim_quote: "Supply is 1M",
  source_url: "javascript:alert(1)",
  claim_date: "2026-01-15",
  metric_label: "Total supply",
  metric_unit: "tokens",
  claimed_value: 1000000,
  measured_value: 1040000,
  measured_at: "2026-02-01T00:00:00+00:00",
  chain: "demo-chain",
  verdict: "matches",
  deviation_pct: 4,
  confidence: "high",
  verdict_summary: "4% above.",
  method: "Read supply.",
  evidence_links: ["https://example.com/e", "http://insecure.example"],
  reply_status: "replied",
  project_reply: "Thanks",
  approved_at: "2026-02-02T00:00:00+00:00",
  is_demo: true,
};

const settle = () => new Promise((r) => setTimeout(r, 10));

await import("../../public/assets/app.js");

test("empty state", async () => {
  responses = { "/api/claims": [200, { items: [], total: 0 }] };
  window.location.hash = "#/";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /No gaps published yet/);
  assert.match(appRoot.textContent, /Today's check/);
});

test("list and claim pages render, text stays text, unsafe links are dropped", async () => {
  responses = {
    "/api/claims/demo-alpha": [200, claim],
    "/api/claims": [200, { items: [claim], total: 1 }],
  };
  window.location.hash = "#/";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Data matches the claim/);
  assert.match(appRoot.textContent, /DEMO/);
  assert.match(appRoot.textContent, /not financial, investment or legal advice/);

  window.location.hash = "#/claim/demo-alpha";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /<img src=x onerror=alert\(1\)>/); // shown as plain text
  assert.match(text, /1,040,000 tokens/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes("https://example.com/e"));
  assert.ok(links.includes("#/correct/demo-alpha")); // every result links to the correction form
  assert.match(text, /as shown in the linked source/);
  assert.match(text, /intent or honesty/);
  assert.match(text, /Reviewed and published on/);
  assert.doesNotMatch(text, /\b(lie|lied|fraud|scam)\b/i);
  assert.ok(!links.some((h) => h && (h.startsWith("javascript:") || h.startsWith("http:"))));
  for (const a of appRoot.findAll((n) => n.tagName === "a" && n.attrs.target === "_blank")) {
    assert.match(a.attrs.rel, /noopener/);
  }
});

test("missing claim and errors", async () => {
  responses = { "/api/claims": [500, {}] };
  window.location.hash = "#/claim/missing-one";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Couldn't load|Page not found/);
  window.location.hash = "#/nowhere";
  await listeners.hashchange();
  assert.match(appRoot.textContent, /Page not found/);
});

test("method page uses config", async () => {
  responses = { "/api/config": [200, { verdict_limits_pct: { matches: 12, partly_matches: 35 }, reply_window_working_days: 7 }] };
  window.location.hash = "#/method";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /within 12%/);
  assert.match(appRoot.textContent, /7 working days/);
});

test("method page explains what is published automatically", async () => {
  responses = { "/api/config": [200, { auto_max_gap_pct: 150, reply_window_working_days: 5, auto_publish: true }] };
  window.location.hash = "#/method";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /published automatically only when they are clear-cut/);
  assert.match(appRoot.textContent, /sorted by type/);
  responses = { "/api/config": [200, { auto_max_gap_pct: 150, reply_window_working_days: 5, auto_publish: false }] };
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /looked at by hand before it goes public/);
  assert.match(appRoot.textContent, /under 150%/);
  assert.match(appRoot.textContent, /second time on a later day/);
});

test("an automatic result says so and shows the second reading", async () => {
  const auto = { ...claim, auto_published: true, confirm_value: 1041000, confirm_at: "2026-02-02T00:00:00+00:00" };
  responses = { "/api/claims/demo-alpha": [200, auto] };
  window.location.hash = "#/claim/demo-alpha";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Published automatically on/);
  assert.match(appRoot.textContent, /Second reading/);
  assert.match(appRoot.textContent, /1,041,000 tokens/);
});

test("correction form sends the request and reports a hidden page", async () => {
  responses = {
    "/api/claims/demo-alpha": [200, claim],
    "/api/corrections": [202, { ok: true, hidden: true }],
  };
  window.location.hash = "#/correct/demo-alpha";
  await listeners.hashchange();
  await settle();
  const byId = (id) => appRoot.findAll((n) => n.attrs.id === id)[0];
  byId("kind").value = "takedown";
  byId("relation").value = "project";
  byId("name").value = "Ana";
  byId("email").value = "ana@example.com";
  byId("message").value = "The supply figure is out of date.";
  const button = appRoot.findAll((n) => n.tagName === "button")[0];
  await button.listeners.click();
  await settle();
  const req = sent.at(-1);
  assert.equal(req.path, "/api/corrections");
  assert.deepEqual(req.body, {
    slug: "demo-alpha", kind: "takedown", relation: "project", name: "Ana",
    email: "ana@example.com", message: "The supply figure is out of date.", website: "",
  });
  assert.match(appRoot.textContent, /taken off the site/);
});

test("report page has a form that sends the page you came from", async () => {
  responses = { "/api/watch": [200, { items: [] }], "/api/corrections": [202, { ok: true, hidden: false }] };
  window.location.hash = "#/watch";
  await listeners.hashchange();
  await settle();
  window.location.hash = "#/corrections";
  await listeners.hashchange();
  await settle();
  const byId = (id) => appRoot.findAll((n) => n.attrs.id === id)[0];
  assert.equal(byId("page").attrs.value, "#/watch");
  byId("page").value = "#/watch";
  byId("kind").value = "correction";
  byId("relation").value = "other";
  byId("name").value = "Ana";
  byId("email").value = "ana@example.com";
  byId("message").value = "One of the labels looks wrong to me.";
  await appRoot.findAll((n) => n.tagName === "button")[0].listeners.click();
  await settle();
  assert.deepEqual(sent.at(-1).body, {
    kind: "correction", relation: "other", name: "Ana", email: "ana@example.com",
    message: "One of the labels looks wrong to me.", website: "", page: "#/watch",
  });
  assert.match(appRoot.textContent, /has been received/);
});

test("report page from a result sends that result", async () => {
  responses = { "/api/claims/demo-alpha": [200, claim], "/api/corrections": [202, { ok: true, hidden: false }] };
  window.location.hash = "#/claim/demo-alpha";
  await listeners.hashchange();
  await settle();
  window.location.hash = "#/corrections";
  await listeners.hashchange();
  await settle();
  const byId = (id) => appRoot.findAll((n) => n.attrs.id === id)[0];
  assert.equal(byId("page"), undefined);
  byId("name").value = "Ana";
  byId("email").value = "ana@example.com";
  byId("message").value = "The figure is out of date now.";
  await appRoot.findAll((n) => n.tagName === "button")[0].listeners.click();
  await settle();
  assert.equal(sent.at(-1).body.slug, "demo-alpha");
});

test("corrections page and bad correction links", async () => {
  window.location.hash = "#/corrections";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /never published/);
  window.location.hash = "#/correct/Bad%20Slug";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Page not found/);
});

function supplyItem(i, extra = {}) {
  return {
    symbol: `T${i}`, name: `Token ${String(i).padStart(3, "0")}`, chain: i % 2 ? "solana" : "ethereum",
    token_address: "0x" + "1".repeat(40), listed_max: 10000000000, listed_total: 9876543210,
    contract_supply: 1000000 * (i + 1), status: "within_max", checked_on: "2026-12-28",
    links: ["https://a.example/api/coins/x", "https://b.example/v1/tickers/x", "https://chain.example/address/x"],
    ...extra,
  };
}

test("supply board: cards, readable numbers, only the contract link, no raw listing links", async () => {
  responses = { "/api/supply": [200, { total: 1, items: [supplyItem(1, {
    name: "Ondo", symbol: "ONDO", contract_supply: 10000000000,
    links: ["https://a.example/api/coins/ondo", "https://b.example/v1/tickers/ondo", "javascript:alert(1)"] })] }] };
  window.location.hash = "#/supply";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /Ondo ONDO/);
  assert.match(text, /On-chain supply 10B/);
  assert.match(text, /Max supply10B/);
  assert.match(text, /Total supply9\.88B/);
  assert.doesNotMatch(text, /Listing 1|Listing 2/);
  assert.equal(appRoot.findAll((n) => n.tagName === "table").length, 0); // no wide table
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(!links.some((h) => h && (h.includes("a.example") || h.includes("b.example") || h.startsWith("javascript:"))));
  const exact = appRoot.findAll((n) => n.attrs.title === "10,000,000,000 ONDO");
  assert.ok(exact.length >= 1); // full figure on hover
});

test("supply board: contract link, search, sort and pages", async () => {
  responses = { "/api/supply": [200, { total: 45, items: Array.from({ length: 45 }, (_, i) => supplyItem(i)) }] };
  window.location.hash = "#/supply";
  await listeners.hashchange();
  await settle();
  const cards = () => appRoot.findAll((n) => n.className === "supply-card");
  assert.equal(cards().length, 20);
  assert.match(appRoot.textContent, /Page 1 of 3/);
  assert.match(appRoot.textContent, /Showing 1 to 20 of 45 tokens/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes("https://chain.example/address/x"));
  assert.match(appRoot.textContent, /View contract/);

  const next = appRoot.findAll((n) => n.tagName === "button" && n.textContent === "Next")[0];
  next.listeners.click();
  assert.match(appRoot.textContent, /Page 2 of 3/);

  const search = appRoot.findAll((n) => n.tagName === "input")[0];
  search.value = "token 007";
  search.listeners.input();
  assert.equal(cards().length, 1);
  assert.match(appRoot.textContent, /Page 1 of 1/);
  search.value = "zzz";
  search.listeners.input();
  assert.match(appRoot.textContent, /No token matches/);

  search.value = "";
  search.listeners.input();
  const select = appRoot.findAll((n) => n.tagName === "select")[0];
  select.value = "supply_desc";
  select.listeners.change();
  const first = cards()[0];
  assert.match(first.textContent, /Token 044/);
});

test("empty supply board", async () => {
  responses = { "/api/supply": [200, { total: 0, items: [] }] };
  window.location.hash = "#/supply";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /hasn't finished yet/);
});

test("supply board: token on several chains shows each contract", async () => {
  responses = { "/api/supply": [200, { total: 1, items: [supplyItem(1, {
    name: "Chainlink", symbol: "LINK", chain: "multi-chain", links: ["https://a.example/x", "https://b.example/x"],
    contracts: [
      { chain: "ethereum", address: "0x" + "1".repeat(40), link: "https://eth.example/address/1" },
      { chain: "bsc", address: "0x" + "2".repeat(40), link: "https://bsc.example/address/2" },
    ] })] }] };
  window.location.hash = "#/supply";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /ethereum/);
  assert.match(text, /bsc: View contract/);
  assert.match(text, /added up across every chain/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes("https://bsc.example/address/2"));
  assert.ok(!links.some((h) => h && h.includes("a.example")));
});

test("a listed-supply result reads plainly, with short figures and named sources", async () => {
  const listedClaim = {
    ...claim, project_name: "COTI", metric_label: "Maximum supply as listed", metric_unit: "COTI",
    claim_bound: "at_most", claimed_value: 4910000000, measured_value: 5923982751.55, deviation_pct: 20.65,
    claim_quote: "Two public market-data listings show a maximum supply of 4,910,000,000 COTI.",
    source_url: "https://www.listing-one.example/en/coins/coti",
    evidence_links: ["https://www.listing-one.example/en/coins/coti", "https://listing-two.example/coin/coti/", "https://chain.example/address/x"],
  };
  responses = { "/api/claims/demo-alpha": [200, listedClaim] };
  window.location.hash = "#/claim/demo-alpha";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /Listed maximum supply: at most 4,910,000,000 COTI \(4\.91B\)/);
  assert.match(text, /5,923,982,751\.55 COTI \(5\.92B\), 20\.6% above the listed maximum supply of 4,910,000,000 COTI \(4\.91B\)/);
  assert.match(text, /Listed figure on listing-one\.example/);
  assert.match(text, /Listed figure on listing-two\.example/);
  assert.match(text, /Contract on chain\.example/);
  assert.doesNotMatch(text, /market-data listings|On-chain record|news report|where the claim was made/i);
  assert.doesNotMatch(text, /\b(fake|lie|lied|fraud|scam)\b/i);
});

function watchItem(i, extra = {}) {
  return {
    symbol: `W${i}`, name: `Watch ${String(i).padStart(3, "0")}`, chain: "ethereum",
    token_address: "0x" + "2".repeat(40), can_mint: i % 2 === 0, can_pause: false, can_block: i % 3 === 0,
    upgradeable: false, controller: i % 2 === 0 ? "wallet" : "none", controller_address: "",
    top10_pct: null, link: "https://scan.example/token/x", checked_on: "2026-12-29", ...extra,
  };
}

test("token watch: plain labels, filter, contract link, no unsafe links", async () => {
  const items = Array.from({ length: 30 }, (_, i) => watchItem(i));
  items.push(watchItem(99, { name: "Sol Coin", chain: "solana", can_mint: true, can_block: true,
    token_address: "So1anaMint1111111111111111111111111111111111", top10_pct: 41.25, link: "javascript:alert(1)", controller: "wallet" }));
  responses = { "/api/watch": [200, { total: items.length, items }] };
  window.location.hash = "#/watch";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /Token watch/);
  assert.match(text, /Can create new tokens/);
  assert.match(text, /One wallet \(a single key\)/);
  assert.match(text, /What the labels mean/);
  assert.match(text, /not whether it will be used/);
  assert.doesNotMatch(text, /No powers found|not shown/);
  assert.match(text, /Showing 1 to 20 of 31 tokens/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes("https://scan.example/token/x"));
  assert.ok(!links.some((h) => h && h.startsWith("javascript:")));
  assert.match(text, /View contract on scan\.example/);

  const select = appRoot.findAll((n) => n.tagName === "select")[0];
  select.value = "can_mint";
  select.listeners.change();
  assert.match(appRoot.textContent, /of 16 tokens/);
  select.value = "none";
  select.listeners.change();
  assert.match(appRoot.textContent, /No admin controls found/);

  const search = appRoot.findAll((n) => n.tagName === "input")[0];
  select.value = "all";
  select.listeners.change();
  search.value = "sol coin";
  search.listeners.input();
  const solText = appRoot.textContent;
  assert.match(solText, /Can create new tokens/);
  assert.match(solText, /Can freeze holders' tokens/);
  assert.match(solText, /An account, which can be one wallet or a multisig vault/);
  assert.doesNotMatch(solText, /View contract on $|View contract on Checked/);
  assert.match(solText, /Top 10 accounts hold41\.3%/);
});

test("token watch: empty", async () => {
  responses = { "/api/watch": [200, { total: 0, items: [] }] };
  window.location.hash = "#/watch";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /hasn't finished yet/);
});


const ADDR = "0x" + "3".repeat(40);
const MARKET = { rank: 40, price: 0.9, market_cap: 2.8e9, fdv: 9e9, circulating: 3.1e9, total: 1e10, max: 1e10, change_24h: -2.5 };

test("home page: run summary, results and plain fact lists", async () => {
  responses = {
    "/api/claims": [200, { items: [claim], total: 1 }],
    "/api/summary": [200, { day: "2026-12-29", counts: { supply_compared: 334, supply_matched: 163, contracts_read: 97, can_mint: 32, stories_read: 80 } }],
    "/api/supply": [200, { items: [supplyItem(1, { token_address: ADDR, name: "Ondo", symbol: "ONDO", market: MARKET })] }],
    "/api/watch": [200, { items: [
      watchItem(1, { token_address: ADDR, name: "Ondo", symbol: "ONDO", can_mint: true, controller: "wallet",
        controller_address: "0x" + "9".repeat(40), upgradeable: true, market: MARKET }),
    ] }],
  };
  window.location.hash = "#/";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /334supply figures compared/);
  assert.match(text, /32can create new tokens/);
  assert.match(text, /Most supply still to come/);
  assert.match(text, /69% of the maximum supply is not circulating yet \(6\.9B of 10B\)\. Fully diluted value is 3\.2x the market cap\./);
  assert.match(text, /Can create new tokens, controlled by one wallet/);
  assert.match(text, /Controller 0x9999…9999/);
  assert.match(text, /Upgradeable contracts/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes(`#/token/ethereum/${ADDR}`));
  assert.doesNotMatch(text, /\u2014/);
});

test("home page still works when the extra data fails", async () => {
  responses = { "/api/claims": [200, { items: [], total: 0 }], "/api/summary": [500, {}] };
  window.location.hash = "#/";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /No gaps published yet/);
  assert.doesNotMatch(appRoot.textContent, /Most supply still to come/);
});

test("token profile joins supply, controls, market and claims", async () => {
  responses = {
    "/api/supply": [200, { items: [supplyItem(2, { token_address: ADDR, chain: "ethereum", name: "Ondo", symbol: "ONDO", market: MARKET })] }],
    "/api/watch": [200, { items: [watchItem(2, { token_address: ADDR, name: "Ondo", symbol: "ONDO", can_mint: true,
      controller: "contract", controller_address: "0x" + "8".repeat(40), market: MARKET })] }],
    "/api/claims": [200, { items: [{ ...claim, chain: "ethereum", token_address: ADDR.toUpperCase().replace("0X", "0x") }], total: 1 }],
  };
  window.location.hash = `#/token/ethereum/${ADDR}`;
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /Ondo ONDO/);
  assert.match(text, /Rank #40/);
  assert.match(text, /\$2\.8Bmarket cap/);
  assert.match(text, /-2\.5%change in 24 hours/);
  assert.match(text, /31\.0% of the maximum supply is circulating\. The other 6\.9B ONDO can still reach the market\./);
  assert.match(text, /Can create new tokens: The contract has a function/);
  assert.match(text, /Another contract, often a multisig/);
  assert.match(text, /Checked claims/);
  assert.equal(appRoot.findAll((n) => n.className === "card").length, 1);
  assert.match(text, /View contract on scan\.example/);
  assert.equal(appRoot.findAll((n) => n.className === "bar-fill")[0].attrs.style, "width: 31.0%");
});

test("token profile for an unknown token", async () => {
  responses = { "/api/supply": [200, { items: [] }], "/api/watch": [200, { items: [] }], "/api/claims": [200, { items: [] }] };
  window.location.hash = `#/token/ethereum/${"0x" + "4".repeat(40)}`;
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Page not found/);
});

test("cards link to the token profile", async () => {
  responses = { "/api/watch": [200, { items: [watchItem(5, { token_address: ADDR, market: MARKET })] }] };
  window.location.hash = "#/watch";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Rank #40, market cap \$2\.8B, 31% of maximum supply circulating/);
  assert.ok(appRoot.findAll((n) => n.tagName === "a").some((a) => a.attrs.href === `#/token/ethereum/${ADDR}`));
});

test("issuer-backed tokens read as plain facts and stay off the home lists", async () => {
  const XAUT = "0x68749665ff8d2d112fa859aa293f07a622782f38";
  const xaut = watchItem(7, { name: "Tether Gold", symbol: "XAUT", token_address: XAUT, can_mint: true, upgradeable: true,
    controller: "wallet", controller_address: "0x" + "c".repeat(40), market: { ...MARKET, rank: 27 } });
  responses = {
    "/api/claims": [200, { items: [], total: 0 }],
    "/api/summary": [200, { day: "2026-12-30", counts: {} }],
    "/api/supply": [200, { items: [] }],
    "/api/watch": [200, { items: [xaut] }],
  };
  window.location.hash = "#/";
  await listeners.hashchange();
  await settle();
  assert.doesNotMatch(appRoot.textContent, /Tether Gold/);

  window.location.hash = "#/watch";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Issuer-backed/);
  assert.match(appRoot.textContent, /Issued by Tether and backed by physical gold\./);

  responses["/api/claims"] = [200, { items: [] }];
  window.location.hash = `#/token/ethereum/${XAUT}`;
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /These controls are how tokens like this are normally run\./);
  assert.doesNotMatch(appRoot.textContent, /can still reach the market/);
  assert.match(appRoot.textContent, /Report an error about this token/);
});
