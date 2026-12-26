// Builds every element from plain text nodes and never parses HTML, so text
// from the database cannot run as code in the page.
import {
  CONFIDENCE_LABELS,
  REPLY_LABELS,
  formatClaimed,
  formatDate,
  formatNumber,
  formatPct,
  parseRoute,
  safeHttpsUrl,
  verdictClass,
  verdictLabel,
} from "./format.js";

const app = document.getElementById("app");

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function externalLink(href, text) {
  const safe = safeHttpsUrl(href);
  if (!safe) return el("span", {}, text);
  return el("a", { href: safe, target: "_blank", rel: "noopener noreferrer nofollow" }, text);
}

function badge(verdict) {
  return el("span", { class: `badge ${verdictClass(verdict)}` }, verdictLabel(verdict));
}

async function getJson(path) {
  const resp = await fetch(path, { headers: { Accept: "application/json" }, credentials: "omit" });
  if (resp.status === 404) return null;
  if (!resp.ok) throw new Error(`Request failed (${resp.status})`);
  return resp.json();
}

function show(...nodes) {
  app.replaceChildren(...nodes);
  window.scrollTo(0, 0);
}

function claimCard(claim) {
  return el(
    "li",
    { class: "card" },
    el(
      "a",
      { class: "card-link", href: `#/claim/${encodeURIComponent(claim.slug)}` },
      el("div", { class: "card-top" }, badge(claim.verdict), claim.is_demo ? el("span", { class: "demo" }, "DEMO") : null),
      el("h2", {}, claim.project_name),
      el("p", { class: "quote" }, `"${claim.claim_quote}"`),
      el("p", { class: "muted" }, `${claim.metric_label} · ${claim.chain} · ${formatDate(claim.claim_date)}`),
    ),
  );
}

async function renderList() {
  const data = await getJson("/api/claims?limit=50");
  const items = data?.items ?? [];
  if (items.length === 0) {
    show(
      el("section", { class: "empty" },
        el("h1", {}, "No verdicts published yet"),
        el("p", {}, "Checks are in progress. Each verdict appears here once it has been reviewed and the project has had time to reply."),
        el("p", {}, el("a", { href: "#/method" }, "See how claims are checked")),
      ),
    );
    return;
  }
  show(
    el("section", {},
      el("h1", {}, "Verdicts"),
      el("p", { class: "muted" }, "Public claims by crypto projects, tested against on-chain data."),
      el("ul", { class: "cards" }, items.map(claimCard)),
    ),
  );
}

function row(label, value) {
  return el("div", { class: "row" }, el("dt", {}, label), el("dd", {}, value));
}

async function renderClaim(slug) {
  const c = await getJson(`/api/claims/${encodeURIComponent(slug)}`);
  if (!c) return renderNotFound();
  const unit = c.metric_unit ? ` ${c.metric_unit}` : "";
  const evidence = Array.isArray(c.evidence_links) ? c.evidence_links : [];
  show(
    el("article", { class: "claim" },
      el("p", {}, el("a", { href: "#/" }, "Back to all verdicts")),
      c.is_demo ? el("p", { class: "notice" }, "DEMO: this project and its numbers are made up to show how the site works.") : null,
      el("div", { class: "card-top" }, badge(c.verdict), el("span", { class: "muted" }, CONFIDENCE_LABELS[c.confidence] ?? "")),
      el("h1", {}, c.project_name),
      el("blockquote", {}, `"${c.claim_quote}"`),
      el("p", { class: "muted" }, "Said on ", formatDate(c.claim_date), " · ", externalLink(c.source_url, "source")),
      el("h2", {}, "What we found"),
      el("p", {}, c.verdict_summary),
      el("dl", { class: "facts" },
        row("Metric", c.metric_label),
        row("Chain", c.chain),
        row("Claimed", formatClaimed(c.claimed_value, c.claim_bound) + unit),
        row("Measured", formatNumber(c.measured_value) + unit),
        row("Gap", formatPct(c.deviation_pct)),
        row("Measured on", formatDate(c.measured_at)),
        c.token_address ? row("Token contract", el("code", {}, c.token_address)) : null,
        c.holder_address ? row("Wallet checked", el("code", {}, c.holder_address)) : null,
      ),
      el("h2", {}, "Method"),
      el("p", { class: "pre" }, c.method),
      el("h2", {}, "Evidence"),
      evidence.length
        ? el("ul", {}, evidence.map((link, i) => el("li", {}, externalLink(link, `Evidence ${i + 1}`))))
        : el("p", { class: "muted" }, "No links listed."),
      el("h2", {}, "Project reply"),
      el("p", { class: "muted" }, REPLY_LABELS[c.reply_status] ?? ""),
      c.project_reply ? el("blockquote", {}, c.project_reply) : null,
      el("p", { class: "muted small" }, "Approved on ", formatDate(c.approved_at)),
    ),
  );
}

async function renderMethod() {
  let limits = { matches: 10, partly_matches: 30 };
  let days = 5;
  try {
    const cfg = await getJson("/api/config");
    if (cfg?.verdict_limits_pct) limits = cfg.verdict_limits_pct;
    if (cfg?.reply_window_working_days) days = cfg.reply_window_working_days;
  } catch {
    // fall back to the defaults above
  }
  show(
    el("section", { class: "method" },
      el("h1", {}, "How it works"),
      el("ol", {},
        el("li", {}, "We take a public claim made by a crypto project, word for word, with a link to where it was said."),
        el("li", {}, "We measure the same number on-chain, using the fairest reading of the claim. Words like \"over\" or \"capped at\" are read as a floor or a ceiling."),
        el("li", {}, `We contact the project and give it ${days} working days to reply.`),
        el("li", {}, "A person reviews and approves every result. Nothing goes public without that approval, and never before the reply window ends."),
      ),
      el("h2", {}, "Verdicts"),
      el("ul", {},
        el("li", {}, badge("matches"), ` the measured number is within ${limits.matches}% of the claim.`),
        el("li", {}, badge("partly_matches"), ` the gap is above ${limits.matches}% and up to ${limits.partly_matches}%.`),
        el("li", {}, badge("does_not_match"), ` the gap is above ${limits.partly_matches}%.`),
        el("li", {}, badge("cannot_verify"), " the claim can't be measured on-chain with enough certainty."),
      ),
      el("p", {}, "Each verdict also has a confidence level: high, medium or low."),
      el("p", { class: "muted" }, "A verdict is about a number, not about the people behind a project."),
    ),
  );
}

function renderNotFound() {
  show(el("section", { class: "empty" }, el("h1", {}, "Page not found"), el("p", {}, el("a", { href: "#/" }, "Go to all verdicts"))));
}

function renderError() {
  show(el("section", { class: "empty" }, el("h1", {}, "Couldn't load this page"), el("p", {}, "Please try again in a moment.")));
}

async function route() {
  const r = parseRoute(window.location.hash);
  try {
    if (r.name === "list") await renderList();
    else if (r.name === "claim") await renderClaim(r.slug);
    else if (r.name === "method") await renderMethod();
    else renderNotFound();
  } catch {
    renderError();
  }
}

window.addEventListener("hashchange", route);
route();
