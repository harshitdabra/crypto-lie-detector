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
  assert.match(appRoot.textContent, /No results published yet/);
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
  responses = { "/api/config": [200, { auto_max_gap_pct: 150, reply_window_working_days: 5 }] };
  window.location.hash = "#/method";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /published automatically only when they are clear-cut/);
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

test("supply board lists matched tokens with their sources", async () => {
  responses = {
    "/api/supply": [200, { total: 1, items: [{
      symbol: "ONDO", name: "Ondo", chain: "ethereum", token_address: "0x" + "1".repeat(40),
      listed_max: 10000000000, listed_total: 10000000000, contract_supply: 10000000000, status: "within_max",
      links: ["https://a.example/coins/ondo", "https://b.example/ondo", "javascript:alert(1)"], checked_on: "2026-12-28",
    }] }],
  };
  window.location.hash = "#/supply";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /Ondo \(ONDO\)/);
  assert.match(text, /10,000,000,000/);
  assert.match(text, /1 tokens matched/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes("https://a.example/coins/ondo"));
  assert.ok(!links.some((h) => h && h.startsWith("javascript:")));
});

test("empty supply board", async () => {
  responses = { "/api/supply": [200, { total: 0, items: [] }] };
  window.location.hash = "#/supply";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /hasn't finished yet/);
});
