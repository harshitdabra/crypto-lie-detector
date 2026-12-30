// Review page. The admin token stays in this browser tab only (sessionStorage)
// and is sent as a Bearer header. Every element is built from text nodes.
import { CONFIDENCE_LABELS, formatDate, mergeTokens, needsReview, safeHttpsUrl, tokenHref, verdictClass, verdictLabel, watchFlags } from "./format.js";
import { TOKEN_KEY, compareLine, draftNote, groupClaims, looksLikeToken } from "./admin-core.js";

const root = document.getElementById("admin");
let replyDays = 5;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function link(href, text) {
  const safe = safeHttpsUrl(href);
  return safe ? el("a", { href: safe, target: "_blank", rel: "noopener noreferrer nofollow" }, text) : el("span", {}, text);
}

function token() {
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

async function api(method, path, body) {
  const headers = { Authorization: `Bearer ${token()}`, Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const resp = await fetch(path, {
    method, headers, credentials: "omit", cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await resp.json().catch(() => null);
  if (resp.status === 401) {
    sessionStorage.removeItem(TOKEN_KEY);
    throw new Error("That token didn't work.");
  }
  if (!resp.ok) {
    const extra = Array.isArray(data?.details) ? `: ${data.details.join("; ")}` : "";
    throw new Error(`${data?.error ?? `Request failed (${resp.status})`}${extra}`);
  }
  return data;
}

function status(text, kind = "notice") {
  const box = document.getElementById("status");
  if (box) box.replaceChildren(el("p", { class: kind }, text));
}

async function act(fn, done) {
  try {
    await fn();
    status(done);
    await render();
  } catch (err) {
    status(err.message, "notice");
  }
}

function claimCard(c, queue) {
  const evidence = Array.isArray(c.evidence_links) ? c.evidence_links : [];
  const actions = [];
  if (queue === "review") {
    const note = draftNote(c, replyDays);
    actions.push(
      el("details", {}, el("summary", {}, "Note to send the project"), el("p", { class: "pre" }, note),
        el("button", { type: "button", onclick: () => navigator.clipboard.writeText(note).then(() => status("Note copied.")) }, "Copy note")),
      el("button", {
        type: "button", class: "primary",
        onclick: () => {
          const msg = c.reply_status === "not_contacted"
            ? `Approve this verdict? The ${replyDays} working day reply window starts today, so send the note first. It goes public when the window ends, unless you mark a reply.`
            : "Approve this verdict? It goes public once the reply window has ended.";
          if (window.confirm(msg)) act(() => api("POST", `/api/admin/claims/${c.id}/preapprove`, {}), "Approved.");
        },
      }, "Approve"),
      el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${c.id}/reject`, {}), "Rejected.") }, "Reject"),
    );
  } else if (queue === "waiting") {
    actions.push(
      el("p", { class: "muted" }, `Goes public after ${formatDate(c.reply_deadline)} unless you mark a reply.`),
      el("button", {
        type: "button",
        onclick: () => {
          const text = window.prompt("Paste the project's reply (it is shown next to the verdict):", "");
          if (text) act(() => api("PATCH", `/api/admin/claims/${c.id}`, { reply_status: "replied", project_reply: text.slice(0, 4000) }), "Reply saved. Review it again when ready.");
        },
      }, "Project replied"),
      el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${c.id}/unapprove`, {}), "Approval cancelled.") }, "Cancel approval"),
    );
  } else if (queue === "published") {
    actions.push(el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${c.id}/unapprove`, {}), "Unpublished.") }, "Unpublish"));
  } else if (queue === "hidden") {
    actions.push(
      el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${c.id}/unhide`, {}), "Shown again.") }, "Checked, show it again"),
      c.approved ? el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${c.id}/unapprove`, {}), "Unpublished.") }, "Unpublish") : null,
    );
  } else {
    actions.push(el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${c.id}/restore`, {}), "Restored.") }, "Restore"));
  }
  return el("li", { class: "card" },
    el("div", { class: "card-top" },
      el("span", { class: `badge ${verdictClass(c.verdict)}` }, verdictLabel(c.verdict)),
      el("span", { class: "muted" }, CONFIDENCE_LABELS[c.confidence] ?? "No confidence set"),
      c.origin === "auto" ? el("span", { class: "demo" }, c.auto_published ? "PUBLISHED AUTOMATICALLY" : "FOUND AUTOMATICALLY") : null),
    el("h2", {}, c.project_name),
    el("p", { class: "quote" }, `"${c.claim_quote}"`),
    el("p", {}, compareLine(c)),
    el("p", {}, c.verdict_summary),
    c.hold_reason && !c.approved ? el("p", { class: "muted small" }, `Kept private: ${c.hold_reason}`) : null,
    el("details", {}, el("summary", {}, "Method and evidence"), el("p", { class: "pre" }, c.method),
      el("ul", {}, el("li", {}, link(c.source_url, "Source")), evidence.map((e, i) => el("li", {}, link(e, `Evidence ${i + 1}`))))),
    el("p", { class: "muted small" }, `${c.metric_label} · ${c.chain} · said ${formatDate(c.claim_date)}`),
    el("div", { class: "actions" }, actions),
  );
}

function requestCard(r) {
  return el("li", { class: "card" },
    el("div", { class: "card-top" }, el("span", { class: "demo" }, r.kind.toUpperCase()),
      el("span", { class: "muted" }, r.relation === "project" ? "Says they speak for the project" : "Not from the project")),
    el("h2", {}, r.claim_id == null ? `About the page ${r.page || "#/"}` : (r.project_name ?? "Deleted claim")),
    r.claim_id == null && /^#\/[A-Za-z0-9/_.-]{0,180}$/.test(r.page || "") ? el("p", {}, el("a", { href: `/${r.page}`, target: "_blank", rel: "noopener" }, "Open that page")) : null,
    el("p", { class: "pre" }, r.message),
    el("p", { class: "muted small" }, `${r.name} · ${r.email} · ${formatDate(r.created_at)}${r.hidden ? " · page hidden" : ""}`),
    el("div", { class: "actions" },
      r.hidden ? el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/claims/${r.claim_id}/unhide`, {}), "Shown again.") }, "Checked, show the page again") : null,
      el("button", { type: "button", onclick: () => act(() => api("POST", `/api/admin/corrections/${r.id}/close`, {}), "Request closed.") }, "Close request")),
  );
}

function section(title, items, queue, empty) {
  return el("section", {},
    el("h2", {}, `${title} (${items.length})`),
    items.length ? el("ul", { class: "cards" }, items.map((c) => claimCard(c, queue))) : el("p", { class: "muted" }, empty));
}

function renderLogin(message) {
  const input = el("input", { type: "password", autocomplete: "off", "aria-label": "Admin token", placeholder: "Admin token" });
  const go = () => {
    const value = input.value.trim();
    if (!looksLikeToken(value)) return status("That doesn't look like the admin token.");
    sessionStorage.setItem(TOKEN_KEY, value);
    render();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  root.replaceChildren(
    el("h1", {}, "Review queue"),
    el("div", { id: "status" }, message ? el("p", { class: "notice" }, message) : null),
    el("p", {}, input, " ", el("button", { type: "button", class: "primary", onclick: go }, "Open")),
    el("p", { class: "muted small" }, "The token is kept in this tab only and is forgotten when you close it."),
  );
}

async function render() {
  if (!looksLikeToken(token())) return renderLogin();
  let data;
  let requests = [];
  let toLook = [];
  try {
    if (!sessionStorage.getItem("cld_schema_ok")) {
      await api("POST", "/api/admin/schema", {}); // brings the database up to date; safe to repeat
      sessionStorage.setItem("cld_schema_ok", "1");
    }
    data = await api("GET", "/api/admin/claims");
    requests = (await api("GET", "/api/admin/corrections"))?.items ?? [];
    const cfg = await fetch("/api/config", { credentials: "omit" }).then((r) => r.json()).catch(() => null);
    const watch = await fetch("/api/watch", { credentials: "omit" }).then((r) => r.json()).catch(() => null);
    toLook = needsReview(mergeTokens([], watch?.items));
    if (cfg?.reply_window_working_days) replyDays = cfg.reply_window_working_days;
  } catch (err) {
    return renderLogin(err.message);
  }
  const g = groupClaims(data?.items);
  root.replaceChildren(
    el("h1", {}, "Review queue"),
    el("div", { id: "status" }),
    el("p", {},
      el("button", { type: "button", onclick: () => act(() => api("POST", "/api/admin/publish-due", {}), "Checked for claims ready to publish.") }, "Publish what's due now"),
      " ",
      el("button", { type: "button", onclick: () => { sessionStorage.removeItem(TOKEN_KEY); renderLogin(); } }, "Lock")),
    el("section", {},
      el("h2", {}, `Correction requests (${requests.length})`),
      requests.length ? el("ul", { class: "cards" }, requests.map(requestCard)) : el("p", { class: "muted" }, "No open requests.")),
    el("section", {},
      el("h2", {}, `Tokens to look at (${toLook.length})`),
      el("p", { class: "muted small" }, "These have controls, but the contract doesn't show who holds them, so they stay off the highlighted lists on the home page. Nothing to do unless one looks wrong."),
      toLook.length
        ? el("ul", {}, toLook.map((t) => el("li", {},
            el("a", { href: `/${tokenHref(t.chain, t.token_address)}`, target: "_blank", rel: "noopener" }, `${t.name} ${t.symbol}`),
            ` (${t.chain}): ${watchFlags(t.watch).join(", ")}`)))
        : el("p", { class: "muted" }, "None today.")),
    section("Hidden after a correction request", g.hidden, "hidden", "Nothing hidden."),
    section("Kept private (optional review)", g.review, "review", "Nothing kept private."),
    section("Approved, waiting for the reply window", g.waiting, "waiting", "None waiting."),
    section("Published", g.published, "published", "Nothing published yet."),
    section("Rejected", g.rejected, "rejected", "None rejected."),
  );
}

render();
