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
  formatChange,
  formatUsd,
  mergeTokens,
  supplyPicture,
  tokenHref,
  tokenKey,
  worthALook,
  classifyToken,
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

async function getJsonOrNull(path) {
  try {
    return await getJson(path);
  } catch {
    return null;
  }
}

function stat(value, label, hint) {
  return el("div", { class: "stat", title: hint ?? "" },
    el("strong", {}, typeof value === "number" ? formatNumber(value) : String(value ?? "")),
    el("span", { class: "muted small" }, label));
}

function tokenLine(t, detail) {
  const rank = typeof t.market?.rank === "number" ? `#${t.market.rank} ` : "";
  return el("li", {},
    el("a", { href: tokenHref(t.chain, t.token_address) }, el("strong", {}, t.name), ` ${t.symbol}`),
    el("span", { class: "muted small" }, ` ${rank}${t.chain}`),
    el("div", { class: "small" }, detail));
}

function shortAddress(a) {
  if (typeof a !== "string" || !a) return "not shown";
  return a.length > 14 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a;
}

function remainingText(p) {
  return `${p.remainingPct.toFixed(0)}% of the ${p.against} supply is not circulating yet ` +
    `(${formatCompact(p.remaining)} of ${formatCompact(p.cap)})` +
    (p.fdvRatio && p.fdvRatio >= 1.05 ? `. Fully diluted value is ${p.fdvRatio.toFixed(1)}x the market cap.` : ".");
}

async function renderList() {
  const [claimsData, summary, supplyData, watchData] = await Promise.all([
    getJson("/api/claims?limit=50"), getJsonOrNull("/api/summary"), getJsonOrNull("/api/supply"), getJsonOrNull("/api/watch"),
  ]);
  const items = claimsData?.items ?? [];
  const counts = summary?.counts ?? {};
  const tokens = mergeTokens(supplyData?.items, watchData?.items);
  const look = worthALook(tokens);
  const has = (k) => typeof counts[k] === "number";
  const section = (title, intro, rows) => rows.length
    ? el("section", { class: "panel" }, el("h2", {}, title), el("p", { class: "muted small" }, intro), el("ul", { class: "token-lines" }, rows))
    : null;

  show(
    el("section", {},
      el("h1", {}, "Today's check"),
      el("p", {}, "Every morning the top coins are read straight from their contracts and compared with their listings. Figures from news and project posts are checked against on-chain data too. Here's what the latest run found."),
      summary?.day
        ? el("div", { class: "stats" },
            has("supply_compared") ? stat(counts.supply_compared, "supply figures compared", "Listed maximum or total supply compared with the token's own contract") : null,
            has("supply_matched") ? stat(counts.supply_matched, "tokens matched their listing", "Contract supply within the listed figures") : null,
            has("contracts_read") ? stat(counts.contracts_read, "contracts read for admin controls") : null,
            has("can_mint") ? stat(counts.can_mint, "can create new tokens") : null,
            has("stories_read") ? stat(counts.stories_read, "news stories and official posts read") : null,
            stat(formatDate(summary.day), "date of the run"))
        : null,
      el("h2", {}, "Published results"),
      items.length
        ? el("ul", { class: "cards" }, items.map(claimCard))
        : el("p", { class: "muted" }, "No gaps published yet. A result goes public only when it is clear-cut and a second reading on a later day agrees."),
      section("Most supply still to come",
        "Large tokens with the biggest share of supply not circulating yet. That supply can reach the market later through unlocks or new emissions.",
        look.notCirculating.map(({ t, p }) => tokenLine(t, remainingText(p)))),
      section("Can create new tokens, controlled by one wallet",
        "The contract has a function that adds new tokens, and a single key controls it. This shows what the code allows, not that it will be used.",
        look.mintByOneWallet.map((t) => tokenLine(t, `Market cap ${formatUsd(t.market?.market_cap)}. Controller ${shortAddress(t.watch.controller_address)}.`))),
      section("Upgradeable contracts",
        "Whoever controls these contracts can replace the code behind the token. Issuer-backed tokens such as tokenized gold and stablecoins are left out here, since they are normally run this way.",
        look.changeable.map((t) => tokenLine(t, `Market cap ${formatUsd(t.market?.market_cap)}.`))),
      el("p", {}, el("a", { href: "#/supply" }, "See every token in the supply check"), " · ", el("a", { href: "#/watch" }, "See every contract in the token watch")),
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
        row(listed ? "On-chain" : c.metric === "listed_circulating" ? "Listed figure" : "Measured", typeof c.measured_value === "number" ? withCompact(c.measured_value, c.metric_unit) : formatNumber(c.measured_value)),
        row("Gap", formatPct(c.deviation_pct)),
        row("Measured on", formatDate(c.measured_at)),
        typeof c.confirm_value === "number" ? row("Second reading", `${withCompact(c.confirm_value, c.metric_unit)} on ${formatDate(c.confirm_at)}`) : null,
        c.token_address ? row("Token contract", el("code", {}, c.token_address)) : null,
        c.token_address && c.chain !== "multi-chain" ? row("More", el("a", { href: tokenHref(c.chain, c.token_address) }, "Full token profile")) : null,
        c.holder_address ? row("Wallet checked", el("code", {}, c.holder_address)) : null,
      ),
      el("h2", {}, "Method"),
      el("p", { class: "pre" }, c.method),
      el("h2", {}, "Sources"),
      el("ul", {},
        el("li", {}, externalLink(c.source_url, listed ? `Listed figure on ${host(c.source_url)}` : "Where the claim was made")),
        evidence.filter((link) => link !== c.source_url).map((link, i) => el("li", {},
          externalLink(link, c.metric === "listed_circulating" ? `Listed figure on ${host(link)}`
            : listed ? (i === 0 ? `Listed figure on ${host(link)}` : `Contract on ${host(link)}`) : `On-chain record ${i + 1}`))),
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
  let autoOn = true;
  try {
    const cfg = await getJson("/api/config");
    if (cfg?.verdict_limits_pct) limits = cfg.verdict_limits_pct;
    if (cfg?.reply_window_working_days) days = cfg.reply_window_working_days;
    if (typeof cfg?.auto_max_gap_pct === "number") maxGap = cfg.auto_max_gap_pct;
    autoOn = cfg?.auto_publish !== false;
  } catch {
    autoOn = true;
  }
  show(
    el("section", { class: "method" },
      el("h1", {}, "How it works"),
      el("ol", {},
        el("li", {}, "A figure about a crypto project is taken word for word from a public source, with a link to it."),
        el("li", {}, "Claims come from news stories and from projects' own official pages: their blog and governance forum, but only on the website their market listing gives, and only forum posts by the forum's own staff. Reposts, social posts and aggregators are not used. Every result links to the exact post."),
        el("li", {}, "Claims about fees, revenue or trading volume are only checked when they name a time window, such as \"monthly revenue\" or \"in the past 24 hours\". They are compared with a public DeFi data tracker for the same window and are reviewed by hand before they go public."),
        el("li", {}, "The same number is read on-chain, using the fairest reading of the claim. Words like \"over\" or \"capped at\" are read as a floor or a ceiling."),
        el("li", {}, "Each on-chain figure is read from two separate public nodes. If they give different numbers the claim is dropped, and if only one answers the result waits for a person."),
        el("li", {}, "Claims about circulating supply are compared with the figure two public market-data listings show, and only when the two listings agree within 1%."),
        el("li", {}, "Every day, the maximum and total supply that two public market-data listings show for the top coins is also compared with the supply in the token contract. A figure is only used when both listings agree."),
        el("li", {}, "Every day, the contract of each checked token is also read to see what it can do (create new tokens, pause transfers, block wallets, change its code) and who controls it. This is shown on the Token watch page, without any verdict."),
        el("li", {}, "Before any control is highlighted, each token is sorted by type: stablecoin, issuer-backed or tokenized asset, wrapped or staked token, exchange token, or a contract run by a multisig or governance. For these, controls like minting or upgrades are how the token normally works, so they are described as such and never put in a highlighted list. Tokens whose controls can't be read clearly are looked at by hand first."),
        el("li", {}, "The two numbers are compared and the gap is shown, with the method, the time of the reading, and links to the claim and the on-chain record."),
      ),
      el("h2", {}, "What gets published"),
      el("p", {}, autoOn
        ? "Results are published automatically only when they are clear-cut. All of these must be true:"
        : "Every new result is looked at by hand before it goes public, and only clear-cut ones are published. All of these must be true:"),
      el("ul", {},
        el("li", {}, "The number is one direct reading from a token contract or wallet, confirmed by a second public node. The one exception is a circulating supply claim that matches what two listings agree on; a gap against listings is never published automatically."),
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

function marketRow(market) {
  if (!market || typeof market.market_cap !== "number") return null;
  const p = supplyPicture(market);
  const parts = [
    typeof market.rank === "number" ? `Rank #${market.rank}` : null,
    `market cap ${formatUsd(market.market_cap)}`,
    p ? `${p.circulatingPct.toFixed(0)}% of ${p.against} supply circulating` : null,
  ].filter(Boolean);
  return row("Market", parts.join(", "));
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
        marketRow(r.market),
        row("Checked on", formatDate(r.checked_on)),
        row("More", el("a", { href: tokenHref(r.chain, r.token_address) }, "Full token profile")),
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

// Exchanges, bridges and staking contracts are single accounts that hold tokens for many people.
function topHolders(pct, asOf) {
  if (typeof pct !== "number") return null;
  return `${pct.toFixed(1)}%${asOf ? ` as of ${asOfText(asOf)}` : ""} (exchanges, bridges and staking contracts count as accounts)`;
}

function asOfText(asOf) {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(asOf || "") ? `${asOf.slice(0, 10)} ${asOf.slice(11, 16)} UTC` : "";
}

function holderSection(w) {
  const list = Array.isArray(w?.top_holders) ? w.top_holders : [];
  if (!list.length) return w?.holders_note ? el("p", { class: "muted" }, w.holders_note) : null;
  return el("div", {},
    el("p", {}, `As of ${asOfText(w.holders_as_of)}${typeof w.holders_block === "number" ? `, block ${w.holders_block}` : ""}. ` +
      "Added up from every transfer since the token was created, and each balance was confirmed on two public nodes. " +
      "Burn addresses are left out. Exchange wallets aren't named, so one address can hold tokens for many people."),
    el("ol", { class: "plain" }, list.map((h) => el("li", {},
      el("code", {}, h.address), ` ${Number(h.pct).toFixed(2)}%`,
      h.kind === "contract" ? el("span", { class: "chip" }, "contract") : null))));
}

function watchCard(r) {
  const flags = watchFlags(r);
  const ctx = classifyToken(r, r);
  const solana = r.chain === "solana";
  const top10 = topHolders(r.top10_pct, r.holders_as_of);
  return el("li", { class: "supply-card" },
    el("details", {},
      el("summary", {},
        el("span", { class: "supply-name" },
          el("strong", {}, r.name),
          el("span", { class: "muted" }, ` ${r.symbol}`),
          el("span", { class: "chip" }, r.chain),
          ctx.label ? el("span", { class: "chip" }, ctx.label) : null),
        el("span", { class: "flags" },
          flags.length
            ? flags.map((f) => watchBadge(f, "badge-power"))
            : [watchBadge(WATCH_LABELS.clean, "badge-clean")])),
      ctx.note && flags.length ? el("p", { class: "supply-facts" }, ctx.note) : null,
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
        marketRow(r.market),
        row("Checked on", formatDate(r.checked_on)),
        row("More", el("a", { href: tokenHref(r.chain, r.token_address) }, "Full token profile")),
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

function supplyBar(p) {
  const pct = Math.max(0, Math.min(100, p.circulatingPct));
  return el("div", { class: "bar", title: `${pct.toFixed(1)}% circulating`, role: "img",
    "aria-label": `${pct.toFixed(0)}% of the ${p.against} supply is circulating` },
    el("span", { class: "bar-fill", style: `width: ${pct.toFixed(1)}%` }));
}

async function renderToken(chain, address) {
  const [supplyData, watchData, claimsData] = await Promise.all([
    getJsonOrNull("/api/supply"), getJsonOrNull("/api/watch"), getJsonOrNull("/api/claims?limit=50"),
  ]);
  const key = tokenKey(chain, address);
  const t = mergeTokens(supplyData?.items, watchData?.items).find((x) => tokenKey(x.chain, x.token_address) === key);
  if (!t) return renderNotFound();
  const m = t.market ?? {};
  const unit = t.symbol ? ` ${t.symbol}` : "";
  const p = supplyPicture(m);
  const s = t.supply;
  const w = t.watch;
  const flags = w ? watchFlags(w) : [];
  const claims = (claimsData?.items ?? []).filter((c) => c.token_address && tokenKey(c.chain, c.token_address) === key);
  const proof = w?.link || (Array.isArray(s?.links) && s.links.length >= 3 ? s.links[2] : null);
  const checked = s?.checked_on || w?.checked_on;
  const solana = t.chain === "solana";
  const ctx = classifyToken(t, w);

  show(
    el("article", { class: "claim" },
      el("p", {}, el("a", { href: "#/" }, "Back to today's check")),
      el("h1", {}, t.name, el("span", { class: "muted" }, ` ${t.symbol}`)),
      el("p", {}, el("span", { class: "chip" }, t.chain), typeof m.rank === "number" ? el("span", { class: "chip" }, `Rank #${m.rank}`) : null,
        ctx.label ? el("span", { class: "chip" }, ctx.label) : null),
      el("div", { class: "stats" },
        stat(formatUsd(m.price), "price"),
        stat(formatChange(m.change_24h), "change in 24 hours"),
        stat(formatUsd(m.market_cap), "market cap", "Price times the supply in circulation"),
        stat(formatUsd(m.fdv), "fully diluted value", "Price times the maximum (or total) supply")),

      el("h2", {}, "Supply"),
      p
        ? el("div", {},
            supplyBar(p),
            el("p", {}, `${p.circulatingPct.toFixed(1)}% of the ${p.against} supply is circulating. ` +
              (ctx.issuerLike ? "" : p.remaining > 0 ? `The other ${formatCompact(p.remaining)}${unit} can still reach the market.` : "All of it is already in circulation.") +
              (p.fdvRatio && p.fdvRatio >= 1.05 ? ` Fully diluted value is ${p.fdvRatio.toFixed(1)}x the market cap.` : "")))
        : el("p", { class: "muted" }, "Circulating supply isn't available for this token."),
      el("dl", { class: "facts" },
        row("Circulating", typeof m.circulating === "number" ? withCompact(m.circulating, t.symbol) : "Not available"),
        row("Total supply", typeof m.total === "number" ? withCompact(m.total, t.symbol) : "Not available"),
        row("Max supply", typeof m.max === "number" ? withCompact(m.max, t.symbol) : "No maximum listed"),
        s ? row("Supply in the contract", withCompact(s.contract_supply, t.symbol)) : null,
        s ? row("Supply check", SUPPLY_STATUS[s.status] ?? "Matched") : row("Supply check", "Not on the matched list today"),
      ),

      el("h2", {}, "Contract controls"),
      w
        ? el("div", {},
            ctx.note && flags.length ? el("p", {}, ctx.note) : null,
            el("p", { class: "flags" }, flags.length
              ? flags.map((f) => el("span", { class: "badge badge-power", title: WATCH_HELP[f] ?? "" }, f))
              : [el("span", { class: "badge badge-clean", title: WATCH_HELP[WATCH_LABELS.clean] }, WATCH_LABELS.clean)]),
            el("ul", { class: "plain" }, flags.map((f) => el("li", {}, el("strong", {}, `${f}: `), WATCH_HELP[f] ?? ""))),
            el("dl", { class: "facts" },
              row(solana ? "Who can create or freeze tokens" : "Who controls the contract", controllerLabel(w.controller, w.chain)),
              w.controller_address ? row("Controller address", el("code", {}, w.controller_address)) : null,
              topHolders(w.top10_pct, w.holders_as_of) ? row("Top 10 accounts hold", topHolders(w.top10_pct, w.holders_as_of)) : null),
            el("p", { class: "muted small" }, "A control in the code shows what the contract can do, not whether it will be used."))
        : el("p", { class: "muted" }, "This contract wasn't read for admin controls today."),

      w && !solana && (w.top_holders?.length || w.holders_note) ? el("h2", {}, "Largest holders") : null,
      w && !solana ? holderSection(w) : null,

      el("h2", {}, "Checked claims"),
      claims.length
        ? el("ul", { class: "cards" }, claims.map(claimCard))
        : el("p", { class: "muted" }, "No published result for this token. Its figures matched, or no claim about it has been checked yet."),

      el("h2", {}, "Check it yourself"),
      el("dl", { class: "facts" },
        row("Contract", el("code", {}, t.token_address)),
        safeHttpsUrl(proof) ? row("Proof", externalLink(proof, `View contract on ${siteName(proof)}`)) : null,
        checked ? row("Read on", formatDate(checked)) : null),
      el("p", { class: "muted small" }, "Market figures are from the day of the check and change all the time."),
      el("p", {}, el("a", { href: "#/corrections" }, "Report an error about this token")),
      disclaimer(),
    ),
  );
}

let lastPage = "#/";

function correctionForm({ slug, page }) {
  const kind = el("select", { id: "kind", name: "kind" },
    el("option", { value: "correction" }, "Something on this page is wrong"),
    el("option", { value: "reply" }, slug ? "A reply from the project to show next to the result" : "A reply or a question"),
    el("option", { value: "takedown" }, "Please take this page down"),
  );
  const relation = el("select", { id: "relation", name: "relation" },
    el("option", { value: "project" }, "I speak for the project"),
    el("option", { value: "other" }, "I don't speak for the project"),
  );
  const where = slug ? null : el("input", { id: "page", name: "page", type: "text", maxlength: "180", value: page || "#/" });
  const name = el("input", { id: "name", name: "name", type: "text", maxlength: "120", autocomplete: "name" });
  const email = el("input", { id: "email", name: "email", type: "email", maxlength: "254", autocomplete: "email" });
  const message = el("textarea", { id: "message", name: "message", maxlength: "4000" });
  const trap = el("input", { id: "website", name: "website", type: "text", tabindex: "-1", autocomplete: "off" });
  const result = el("div", { "aria-live": "polite" });
  const send = el("button", { type: "button", class: "primary" }, "Send");
  send.addEventListener("click", async () => {
    send.setAttribute("disabled", "disabled");
    const body = { kind: kind.value, relation: relation.value, name: name.value, email: email.value,
      message: message.value, website: trap.value };
    if (slug) body.slug = slug;
    else body.page = /^#\/[A-Za-z0-9/_.-]{0,180}$/.test(where.value.trim()) ? where.value.trim() : "#/";
    try {
      const resp = await fetch("/api/corrections", {
        method: "POST",
        credentials: "omit",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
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
  return [
    el("form", { class: "correction", novalidate: "novalidate" },
      el("label", { for: "kind" }, "What is this about?"), kind,
      where ? el("label", { for: "page" }, "Which page? (filled in with the page you came from)") : null, where,
      el("label", { for: "relation" }, "Who are you?"), relation,
      el("label", { for: "name" }, "Your name"), name,
      el("label", { for: "email" }, "Your email"), email,
      el("label", { for: "message" }, "Your message (what is wrong, with a link that shows the right figure if you can)"), message,
      el("div", { class: "trap", "aria-hidden": "true" }, el("label", { for: "website" }, "Leave this empty"), trap),
      el("p", {}, send),
    ),
    result,
  ];
}

function renderCorrections() {
  const claim = lastPage.match(/^#\/claim\/([a-z0-9-]{3,80})$/);
  show(
    el("section", { class: "method" },
      el("h1", {}, "Report an error, reply, or ask for a page to be taken down"),
      el("p", {}, "Use this form for anything on the site: a result, a token profile, the supply check or the token watch. If you came here from a page, it's filled in below."),
      el("ul", {},
        el("li", {}, "A correction or takedown request about a result takes that result off the site at once, until it has been checked."),
        el("li", {}, "A project's reply is shown next to the result once it has been checked."),
        el("li", {}, "Your name and email are only used to answer you. They are never published."),
      ),
      correctionForm(claim ? { slug: claim[1] } : { page: lastPage }),
      disclaimer(),
    ),
  );
}

async function renderCorrect(slug) {
  const c = await getJson(`/api/claims/${encodeURIComponent(slug)}`);
  if (!c) return renderNotFound();
  show(
    el("section", {},
      el("p", {}, el("a", { href: `#/claim/${encodeURIComponent(c.slug)}` }, "Back to the result")),
      el("h1", {}, "Report an error or reply"),
      el("p", {}, `About: ${c.project_name}, ${c.metric_label}.`),
      el("p", { class: "muted" }, "A correction or takedown request takes the page off the site straight away until it has been checked. Your name and email are only used to answer you and are never published."),
      correctionForm({ slug: c.slug }),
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
  if (r.name !== "corrections" && r.name !== "correct" && r.name !== "not_found") lastPage = window.location.hash || "#/";
  try {
    if (r.name === "list") await renderList();
    else if (r.name === "claim") await renderClaim(r.slug);
    else if (r.name === "method") await renderMethod();
    else if (r.name === "corrections") renderCorrections();
    else if (r.name === "supply") await renderSupply();
    else if (r.name === "watch") await renderWatch();
    else if (r.name === "token") await renderToken(r.chain, r.address);
    else if (r.name === "correct") await renderCorrect(r.slug);
    else renderNotFound();
  } catch {
    renderError();
  }
}

window.addEventListener("hashchange", route);
route();
