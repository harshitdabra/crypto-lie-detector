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
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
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
globalThis.fetch = async (path) => {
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
  assert.match(appRoot.textContent, /No verdicts published yet/);
});

test("list and claim pages render, text stays text, unsafe links are dropped", async () => {
  responses = {
    "/api/claims/demo-alpha": [200, claim],
    "/api/claims": [200, { items: [claim], total: 1 }],
  };
  window.location.hash = "#/";
  await listeners.hashchange();
  await settle();
  assert.match(appRoot.textContent, /Matches/);
  assert.match(appRoot.textContent, /DEMO/);

  window.location.hash = "#/claim/demo-alpha";
  await listeners.hashchange();
  await settle();
  const text = appRoot.textContent;
  assert.match(text, /<img src=x onerror=alert\(1\)>/); // shown as plain text
  assert.match(text, /1,040,000 tokens/);
  const links = appRoot.findAll((n) => n.tagName === "a").map((a) => a.attrs.href);
  assert.ok(links.includes("https://example.com/e"));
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
