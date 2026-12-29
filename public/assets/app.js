// Builds every element from plain text nodes and never parses HTML, so text
// from the database cannot run as code in the page.
import {
  CONFIDENCE_LABELS,
  SUPPLY_SORTS,
  claimText,
  isListedResult,
  siteName,
  withCompact,
  SUPPLY_STATUS,
  filterSupply,
  WATCH_FILTERS,
  WATCH_HELP,
  WATCH_LABELS,
  controllerLabel,
  filterWatch,
  watchFlags,
  formatCompact,
  paginate,
  sortSupply,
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

const DISCLAIMER =
  "This page compares one reported figure with on-chain data read at the time shown. It says nothing about " +
  "anyone's intent or honesty. It is not financial, investment or legal advice. On-chain readings and " +
  "public figures can contain errors, so check the linked records yourself.";

function disclaimer() {
  return el("p", { class: "disclaimer" }, DISCLAIMER);
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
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
      el("p", { class: "quote" }, claimText(claim)),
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
        el("h1", {}, "No results published yet"),
        el("p", {}, "Checks are in progress. Only clear-cut results are published, each with links to the claim and the on-chain record."),
        el("p", {}, el("a", { href: "#/method" }, "See how claims are checked")),
      ),
    );
    return;
  }
  show(
    el("section", {},
      el("h1", {}, "Results"),
      el("p", { class: "muted" }, "Figures reported about crypto projects, compared with on-chain data."),
      el("ul", { class: "cards" }, items.map(claimCard)),
      disclaimer(),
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
  // Results from the daily supply check compare a listed figure, not something a project said.
  const listed = isListedResult(c);
  const summary = listed && typeof c.measured_value === "number"
    ? `On-chain supply read on ${formatDate(c.measured_at)}: ${withCompact(c.measured_value, c.metric_unit)}` +
      (typeof c.deviation_pct === "number" && c.deviation_pct > 0
        ? `, ${c.deviation_pct.toFixed(1)}% ${c.measured_value > c.claimed_value ? "above" : "below"} the listed ${c.metric_label.replace(/ as listed$/, "").toLowerCase()} of ${withCompact(c.claimed_value, c.metric_unit)}.`
        : ", in line with the listed figure.")
    : c.verdict_summary;
  const host = (link) => siteName(link) || "source";
  show(
    el("article", { class: "claim" },
      el("p", {}, el("a", { href: "#/" }, "Back to all results")),
      c.is_demo ? el("p", { class: "notice" }, "DEMO: this project and its numbers are made up to show how the site works.") : null,
      el("div", { class: "card-top" }, badge(c.verdict), el("span", { class: "muted" }, CONFIDENCE_LABELS[c.confidence] ?? "")),
      el("h1", {}, c.project_name),
      el("p", { class: "muted small" }, "The figure being checked, as shown in the linked source:"),
      el("blockquote", {}, claimText(c)),
      el("p", { class: "muted" }, listed ? "Listed on " : "Published on ", formatDate(c.claim_date), " · ",
        externalLink(c.source_url, listed ? host(c.source_url) : "where the claim was made")),
      listed ? null : el("p", { class: "muted small" }, "If the source is a news report, the figure may come from the report rather than from the project itself."),
      el("h2", {}, "What the data shows"),
      el("p", {}, summary),
      el("dl", { class: "facts" },
        row("Metric", c.metric_label),
        row("Chain", c.chain),
        row(listed ? "Listed" : "Claimed", formatClaimed(c.claimed_value, c.claim_bound) + unit +
          (typeof c.claimed_value === "number" ? ` (${formatCompact(c.claimed_value)})` : "")),
        row(listed ? "On-chain" : "Measured", typeof c.measured_value === "number" ? withCompact(c.measured_value, c.metric_unit) : formatNumber(c.measured_value)),
        row("Gap", formatPct(c.deviation_pct)),
        row("Measured on", formatDate(c.measured_at)),
        typeof c.confirm_value === "number" ? row("Second reading", `${withCompact(c.confirm_value, c.metric_unit)} on ${formatDate(c.confirm_at)}`) : null,
        c.token_address ? row("Token contract", el("code", {}, c.token_address)) : null,
        c.holder_address ? row("Wallet checked", el("code", {}, c.holder_address)) : null,
      ),
      el("h2", {}, "Method"),
      el("p", { class: "pre" }, c.method),
      el("h2", {}, "Sources"),
      el("ul", {},
        el("li", {}, externalLink(c.source_url, listed ? `Listed figure on ${host(c.source_url)}` : "Where the claim was made")),
        evidence.filter((link) => link !== c.source_url).map((link, i) => el("li", {},
          externalLink(link, listed ? (i === 0 ? `Listed figure on ${host(link)}` : `Contract on ${host(link)}`) : `On-chain record ${i + 1}`))),
      ),
      el("h2", {}, "Project reply"),
      el("p", { class: "muted" }, REPLY_LABELS[c.reply_status] ?? ""),
      c.project_reply ? el("blockquote", {}, c.project_reply) : null,
      el("p", { class: "muted small" },
        c.auto_published ? "Published automatically on " : "Reviewed and published on ", formatDate(c.approved_at),
        c.auto_published ? " after passing every check listed under How it works." : "."),
      disclaimer(),
      el("p", {}, el("a", { href: `#/correct/${encodeURIComponent(c.slug)}` }, "Report an error, reply, or ask for this page to be taken down")),
    ),
  );
}

async function renderMethod() {
  let limits = { matches: 10, partly_matches: 30 };
  let days = 5;
  let maxGap = 200;
  try {
    const cfg = await getJson("/api/config");
    if (cfg?.verdict_limits_pct) limits = cfg.verdict_limits_pct;
    if (cfg?.reply_window_working_days) days = cfg.reply_window_working_days;
    if (typeof cfg?.auto_max_gap_pct === "number") maxGap = cfg.auto_max_gap_pct;
  } catch {
    // fall back to the defaults above
  }
  show(
    el("section", { class: "method" },
      el("h1", {}, "How it works"),
      el("ol", {},
        el("li", {}, "A figure about a crypto project is taken word for word from a public source, with a link to it."),
        el("li", {}, "Claims come from news stories and from projects' own official pages: their blog and governance forum, but only on the website their market listing gives, and only forum posts by the forum's own staff. Reposts, social posts and aggregators are not used. Every result links to the exact post."),
        el("li", {}, "Claims about fees, revenue or trading volume are only checked when they name a time window, such as \"monthly revenue\" or \"in the past 24 hours\". They are compared with a public DeFi data tracker for the same window and are reviewed by hand before they go public."),
        el("li", {}, "The same number is read on-chain, using the fairest reading of the claim. Words like \"over\" or \"capped at\" are read as a floor or a ceiling."),
        el("li", {}, "Every day, the maximum and total supply that two public market-data listings show for the top coins is also compared with the supply in the token contract. A figure is only used when both listings agree."),
        el("li", {}, "Every day, the contract of each checked token is also read to see what it can do (create new tokens, pause transfers, block wallets, change its code) and who controls it. This is shown on the Token watch page, without any verdict."),
        el("li", {}, "The two numbers are compared and the gap is shown, with the method, the time of the reading, and links to the claim and the on-chain record."),
      ),
      el("h2", {}, "What gets published"),
      el("p", {}, "Results are published automatically only when they are clear-cut. All of these must be true:"),
      el("ul", {},
        el("li", {}, "The number is one direct reading from a token contract or wallet, not an estimate or a total from an outside tracker."),
        el("li", {}, "The project's contract address comes from a public list and is checked on-chain, and the claim names an exact figure."),
        el("li", {}, "There is a link to the claim and a link to the on-chain record, so anyone can check both."),
        el("li", {}, `The gap is under ${maxGap}%. Bigger gaps are more often a reading mistake, so they are held back.`),
        el("li", {}, "A result that says a figure is off is read a second time on a later day, and both readings must agree."),
        el("li", {}, "The wording describes numbers only."),
      ),
      el("p", {}, `Anything that doesn't pass stays private. Where a project has been contacted, it gets ${days} working days to reply before its result can be published.`),
      el("h2", {}, "Verdicts"),
      el("ul", {},
        el("li", {}, badge("matches"), ` the measured number is within ${limits.matches}% of the claim.`),
        el("li", {}, badge("partly_matches"), ` the gap is above ${limits.matches}% and up to ${limits.partly_matches}%.`),
        el("li", {}, badge("does_not_match"), ` the gap is above ${limits.partly_matches}%.`),
        el("li", {}, badge("cannot_verify"), " the claim can't be measured on-chain with enough certainty."),
      ),
      el("p", {}, "Each result also has a confidence level: high, medium or low. Only high confidence results are published automatically."),
      el("h2", {}, "Corrections"),
      el("p", {}, "Anyone can report an error, send a reply, or ask for a page to be taken down. A correction or takedown request removes the page from the site straight away until it has been looked at. Confirmed errors are fixed or the page is removed."),
      disclaimer(),
    ),
  );
}

const SUPPLY_PER_PAGE = 20;

// Short number with the exact figure on hover: "10B" with "10,000,000,000 ONDO" as its title.
function amount(value, unit) {
  if (typeof value !== "number" || !Number.isFinite(value)) return el("span", { class: "muted" }, "None listed");
  return el("span", { title: `${formatNumber(value)}${unit}` }, formatCompact(value));
}

function supplyCard(r) {
  const links = Array.isArray(r.links) ? r.links : [];
  const contractLink = links.length >= 3 ? links[2] : null; // the on-chain record; listing links stay off the page
  const unit = r.symbol ? ` ${r.symbol}` : "";
  const contracts = Array.isArray(r.contracts) ? r.contracts.filter((c) => c && typeof c.chain === "string") : [];
  const multi = r.chain === "multi-chain" && contracts.length > 1;
  const chips = multi ? contracts.map((c) => el("span", { class: "chip" }, c.chain)) : [el("span", { class: "chip" }, r.chain)];
  return el("li", { class: "supply-card" },
    el("details", {},
      el("summary", {},
        el("span", { class: "supply-name" },
          el("strong", {}, r.name),
          el("span", { class: "muted" }, ` ${r.symbol}`),
          chips),
        el("span", { class: "supply-figure" },
          el("span", { class: "muted small" }, "On-chain supply "),
          el("strong", {}, amount(r.contract_supply, unit))),
        el("span", { class: "badge verdict-matches" }, SUPPLY_STATUS[r.status] ?? "Matched")),
      el("dl", { class: "facts supply-facts" },
        row("Max supply", amount(r.listed_max, unit)),
        row("Total supply", amount(r.listed_total, unit)),
        row("On-chain supply", amount(r.contract_supply, unit)),
        row("Status", SUPPLY_STATUS[r.status] ?? "Matched"),
        row("Checked on", formatDate(r.checked_on)),
        multi
          ? row("Contracts", el("ul", { class: "contract-list" }, contracts.map((c) => el("li", {},
              `${c.chain}: `, c.link ? externalLink(c.link, "View contract") : el("code", {}, c.address)))))
          : row("Contract", el("code", {}, r.token_address)),
        !multi && contractLink ? row("Proof", externalLink(contractLink, "View contract")) : null,
        multi ? row("Note", "Supply added up across every chain the token is on.") : null,
      ),
    ),
  );
}

async function renderSupply() {
  const data = await getJson("/api/supply");
  const all = Array.isArray(data?.items) ? data.items : [];
  const state = { q: "", sort: "name", page: 1 };
  const list = el("ul", { class: "supply-list" });
  const pager = el("nav", { class: "pager", "aria-label": "Pages" });
  const count = el("p", { class: "muted small", "aria-live": "polite" });

  const search = el("input", { type: "search", class: "search", placeholder: "Search name, symbol or chain", "aria-label": "Search tokens" });
  const sort = el("select", { "aria-label": "Sort by" },
    Object.entries(SUPPLY_SORTS).map(([key, s]) => el("option", { value: key }, s.label)));

  function update() {
    const shown = sortSupply(filterSupply(all, state.q), state.sort);
    const p = paginate(shown, state.page, SUPPLY_PER_PAGE);
    state.page = p.page;
    list.replaceChildren(...(p.items.length
      ? p.items.map(supplyCard)
      : [el("li", { class: "muted" }, state.q ? "No token matches that search." : "Nothing to show yet.")]));
    const from = p.total ? (p.page - 1) * SUPPLY_PER_PAGE + 1 : 0;
    const to = Math.min(p.page * SUPPLY_PER_PAGE, p.total);
    count.replaceChildren(document.createTextNode(`Showing ${from} to ${to} of ${p.total} tokens`));
    const go = (n) => { state.page = n; update(); };
    const prev = el("button", { type: "button", onclick: () => go(p.page - 1) }, "Previous");
    const next = el("button", { type: "button", onclick: () => go(p.page + 1) }, "Next");
    if (p.page <= 1) prev.setAttribute("disabled", "disabled");
    if (p.page >= p.pages) next.setAttribute("disabled", "disabled");
    pager.replaceChildren(prev, el("span", { class: "muted small" }, `Page ${p.page} of ${p.pages}`), next);
  }
  search.addEventListener("input", () => { state.q = search.value; state.page = 1; update(); });
  sort.addEventListener("change", () => { state.sort = sort.value; state.page = 1; update(); });

  const checked = all.length ? formatDate(all[0].checked_on) : "";
  show(
    el("section", {},
      el("h1", {}, "Supply check"),
      el("p", {}, "Every day, the max and total supply listed for the top 2000 coins is compared with the supply in each token's own contract. The tokens below matched."),
      all.length
        ? el("div", { class: "stats" },
            el("div", { class: "stat" }, el("strong", {}, String(all.length)), el("span", { class: "muted small" }, "tokens matched")),
            el("div", { class: "stat" }, el("strong", {}, checked), el("span", { class: "muted small" }, "last checked")))
        : el("p", { class: "muted" }, "The first daily check hasn't finished yet."),
      all.length ? el("div", { class: "toolbar" }, search, sort) : null,
      all.length ? count : null,
      all.length ? list : null,
      all.length ? pager : null,
      el("p", { class: "muted small" }, "Tap a token for the full figures and a link to its contract. Hover a number to see it in full. Tokens that live on several chains, or whose listed figures don't agree with each other, are left out. Tokens held at the standard burn addresses don't count toward a listed total."),
      disclaimer(),
    ),
  );
  if (all.length) update();
}

function watchBadge(label, kind) {
  return el("span", { class: `badge ${kind}`, title: WATCH_HELP[label] ?? "" }, label);
}

function yesNo(value) {
  return value ? "Yes" : "No";
}

function watchCard(r) {
  const flags = watchFlags(r);
  const solana = r.chain === "solana";
  const top10 = typeof r.top10_pct === "number" ? `${r.top10_pct.toFixed(1)}%` : null;
  return el("li", { class: "supply-card" },
    el("details", {},
      el("summary", {},
        el("span", { class: "supply-name" },
          el("strong", {}, r.name),
          el("span", { class: "muted" }, ` ${r.symbol}`),
          el("span", { class: "chip" }, r.chain)),
        el("span", { class: "flags" },
          flags.length
            ? flags.map((f) => watchBadge(f, "badge-power"))
            : [watchBadge(WATCH_LABELS.clean, "badge-clean")])),
      el("dl", { class: "facts supply-facts" },
        row(WATCH_LABELS.mint, yesNo(r.can_mint)),
        solana ? null : row(WATCH_LABELS.pause, yesNo(r.can_pause)),
        row(solana ? WATCH_LABELS.freeze : WATCH_LABELS.block, yesNo(r.can_block)),
        solana ? null : row(WATCH_LABELS.upgrade, yesNo(r.upgradeable)),
        row(solana ? "Who can create or freeze tokens" : "Who controls the contract", controllerLabel(r.controller, r.chain)),
        r.controller_address ? row("Controller address", el("code", {}, r.controller_address)) : null,
        top10 ? row("Top 10 accounts hold", top10) : null,
        row("Contract", el("code", {}, r.token_address)),
        safeHttpsUrl(r.link) ? row("Proof", externalLink(r.link, `View contract on ${siteName(r.link)}`)) : null,
        row("Checked on", formatDate(r.checked_on)),
      ),
    ),
  );
}

function watchKey() {
  const items = [
    [WATCH_LABELS.mint, "badge-power"], [WATCH_LABELS.pause, "badge-power"], [WATCH_LABELS.block, "badge-power"],
    [WATCH_LABELS.freeze, "badge-power"], [WATCH_LABELS.upgrade, "badge-power"], [WATCH_LABELS.clean, "badge-clean"],
  ];
  return el("details", { class: "watch-key" },
    el("summary", {}, "What the labels mean"),
    el("ul", {}, items.map(([label, kind]) => el("li", {}, watchBadge(label, kind), " ", WATCH_HELP[label]))),
    el("p", { class: "muted small" }, "Who controls the contract: \"one wallet\" means a single key can use these controls. \"Another contract\" is often a multisig, where several people must sign. \"No owner\" means control was given up."),
  );
}

async function renderWatch() {
  const data = await getJson("/api/watch");
  const all = Array.isArray(data?.items) ? data.items : [];
  const state = { q: "", flag: "all", page: 1 };
  const list = el("ul", { class: "supply-list" });
  const pager = el("nav", { class: "pager", "aria-label": "Pages" });
  const count = el("p", { class: "muted small", "aria-live": "polite" });
  const search = el("input", { type: "search", class: "search", placeholder: "Search name, symbol or chain", "aria-label": "Search tokens" });
  const filter = el("select", { "aria-label": "Show" },
    Object.entries(WATCH_FILTERS).map(([key, f]) => el("option", { value: key }, f.label)));

  function update() {
    const shown = filterWatch(all, state.q, state.flag);
    const p = paginate(shown, state.page, SUPPLY_PER_PAGE);
    state.page = p.page;
    list.replaceChildren(...(p.items.length
      ? p.items.map(watchCard)
      : [el("li", { class: "muted" }, "No token matches.")]));
    const from = p.total ? (p.page - 1) * SUPPLY_PER_PAGE + 1 : 0;
    const to = Math.min(p.page * SUPPLY_PER_PAGE, p.total);
    count.replaceChildren(document.createTextNode(`Showing ${from} to ${to} of ${p.total} tokens`));
    const go = (n) => { state.page = n; update(); };
    const prev = el("button", { type: "button", onclick: () => go(p.page - 1) }, "Previous");
    const next = el("button", { type: "button", onclick: () => go(p.page + 1) }, "Next");
    if (p.page <= 1) prev.setAttribute("disabled", "disabled");
    if (p.page >= p.pages) next.setAttribute("disabled", "disabled");
    pager.replaceChildren(prev, el("span", { class: "muted small" }, `Page ${p.page} of ${p.pages}`), next);
  }
  search.addEventListener("input", () => { state.q = search.value; state.page = 1; update(); });
  filter.addEventListener("change", () => { state.flag = filter.value; state.page = 1; update(); });

  const n = (key) => all.filter(WATCH_FILTERS[key].test).length;
  const stat = (value, label) => el("div", { class: "stat" }, el("strong", {}, String(value)), el("span", { class: "muted small" }, label));
  show(
    el("section", {},
      el("h1", {}, "Token watch"),
      el("p", {}, "Every day, each token's contract is read straight from its chain to see which admin controls it has: creating new tokens, pausing transfers, blocking wallets or changing its code, and who holds those controls."),
      watchKey(),
      all.length
        ? el("div", { class: "stats" },
            stat(all.length, "tokens read"),
            stat(n("can_mint"), "can create new tokens"),
            stat(n("wallet"), "controlled by one wallet"),
            stat(formatDate(all[0].checked_on), "last checked"))
        : el("p", { class: "muted" }, "The first daily read hasn't finished yet."),
      all.length ? el("div", { class: "toolbar" }, search, filter) : null,
      all.length ? count : null,
      all.length ? list : null,
      all.length ? pager : null,
      el("p", { class: "muted small" }, "A control in the code shows what the contract can do, not whether it will be used. Many large tokens keep these controls on purpose, for example for stablecoin rules or security, and many are run by a multisig. Tap a token for the details and a link to its contract."),
      disclaimer(),
    ),
  );
  if (all.length) update();
}

function renderCorrections() {
  show(
    el("section", { class: "method" },
      el("h1", {}, "Corrections and replies"),
      el("p", {}, "Every result has a link at the bottom of its page to report an error, send a reply from the project, or ask for the page to be taken down."),
      el("ul", {},
        el("li", {}, "A correction or takedown request takes the page off the site at once, until it has been checked."),
        el("li", {}, "A project's reply is shown next to the result once it has been checked."),
        el("li", {}, "Your name and email are only used to answer your request. They are never published."),
      ),
      disclaimer(),
      el("p", {}, el("a", { href: "#/" }, "Go to all results")),
    ),
  );
}

async function renderCorrect(slug) {
  const c = await getJson(`/api/claims/${encodeURIComponent(slug)}`);
  if (!c) return renderNotFound();
  const kind = el("select", { id: "kind", name: "kind" },
    el("option", { value: "correction" }, "Something on this page is wrong"),
    el("option", { value: "takedown" }, "Please take this page down"),
    el("option", { value: "reply" }, "A reply from the project to show next to the result"),
  );
  const relation = el("select", { id: "relation", name: "relation" },
    el("option", { value: "project" }, "I speak for this project"),
    el("option", { value: "other" }, "I don't speak for this project"),
  );
  const name = el("input", { id: "name", name: "name", type: "text", maxlength: "120", autocomplete: "name" });
  const email = el("input", { id: "email", name: "email", type: "email", maxlength: "254", autocomplete: "email" });
  const message = el("textarea", { id: "message", name: "message", maxlength: "4000" });
  const trap = el("input", { id: "website", name: "website", type: "text", tabindex: "-1", autocomplete: "off" });
  const result = el("div", { "aria-live": "polite" });
  const send = el("button", { type: "button", class: "primary" }, "Send");
  send.addEventListener("click", async () => {
    send.setAttribute("disabled", "disabled");
    try {
      const resp = await fetch("/api/corrections", {
        method: "POST",
        credentials: "omit",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          slug: c.slug, kind: kind.value, relation: relation.value,
          name: name.value, email: email.value, message: message.value, website: trap.value,
        }),
      });
      const data = await resp.json().catch(() => null);
      if (resp.ok) {
        result.replaceChildren(el("p", { class: "notice" }, data?.hidden
          ? "Thanks. The page has been taken off the site while your request is checked."
          : "Thanks. Your message has been received and will be checked."));
      } else {
        const extra = Array.isArray(data?.details) ? ` ${data.details.join("; ")}` : "";
        result.replaceChildren(el("p", { class: "notice" }, `${data?.error ?? "Couldn't send it"}.${extra}`));
        send.removeAttribute("disabled");
      }
    } catch {
      result.replaceChildren(el("p", { class: "notice" }, "Couldn't send it. Please try again in a moment."));
      send.removeAttribute("disabled");
    }
  });
  show(
    el("section", {},
      el("p", {}, el("a", { href: `#/claim/${encodeURIComponent(c.slug)}` }, "Back to the result")),
      el("h1", {}, "Report an error or reply"),
      el("p", {}, `About: ${c.project_name}, ${c.metric_label}.`),
      el("p", { class: "muted" }, "A correction or takedown request takes the page off the site straight away until it has been checked. Your name and email are only used to answer you and are never published."),
      el("form", { class: "correction", novalidate: "novalidate" },
        el("label", { for: "kind" }, "What is this about?"), kind,
        el("label", { for: "relation" }, "Who are you?"), relation,
        el("label", { for: "name" }, "Your name"), name,
        el("label", { for: "email" }, "Your email"), email,
        el("label", { for: "message" }, "Your message (what is wrong, with a link that shows the right figure if you can)"), message,
        el("div", { class: "trap", "aria-hidden": "true" }, el("label", { for: "website" }, "Leave this empty"), trap),
        el("p", {}, send),
      ),
      result,
    ),
  );
}

function renderNotFound() {
  show(el("section", { class: "empty" }, el("h1", {}, "Page not found"), el("p", {}, el("a", { href: "#/" }, "Go to all results"))));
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
    else if (r.name === "corrections") renderCorrections();
    else if (r.name === "supply") await renderSupply();
    else if (r.name === "watch") await renderWatch();
    else if (r.name === "correct") await renderCorrect(r.slug);
    else renderNotFound();
  } catch {
    renderError();
  }
}

window.addEventListener("hashchange", route);
route();
