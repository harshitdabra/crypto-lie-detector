import { test } from "node:test";
import assert from "node:assert/strict";
import { boundWord, compareLine, draftNote, groupClaims, looksLikeToken } from "../../public/assets/admin-core.js";

const base = {
  id: 1, project_name: "Example", claim_quote: "Supply is 1,000,000", source_url: "https://x.example/a",
  metric_unit: "EXM", claimed_value: 1000000, measured_value: 1020000, deviation_pct: 2,
  method: "Read total supply.", measured_at: "2026-12-27T05:00:00+00:00", claim_bound: "about",
};

test("groups claims into queues", () => {
  const g = groupClaims([
    { ...base, id: 1 },
    { ...base, id: 2, preapproved: true },
    { ...base, id: 3, approved: true },
    { ...base, id: 4, rejected: true, preapproved: true },
    null,
  ]);
  assert.deepEqual(g.review.map((c) => c.id), [1]);
  assert.deepEqual(g.waiting.map((c) => c.id), [2]);
  assert.deepEqual(g.published.map((c) => c.id), [3]);
  assert.deepEqual(g.rejected.map((c) => c.id), [4]);
  assert.deepEqual(g.hidden, []);
});

test("a hidden claim goes to its own queue, even when published", () => {
  const g = groupClaims([{ ...base, id: 5, approved: true, hidden: true }, { ...base, id: 6, hidden: true, rejected: true }]);
  assert.deepEqual(g.hidden.map((c) => c.id), [5]);
  assert.deepEqual(g.published, []);
  assert.deepEqual(g.rejected.map((c) => c.id), [6]);
  assert.deepEqual(groupClaims("junk").review, []);
});

test("compare line shows bound and gap", () => {
  assert.equal(compareLine({ ...base, claim_bound: "at_least" }), "Claimed at least 1,000,000 EXM, measured 1,020,000 EXM, gap 2.0%");
  assert.equal(boundWord("at_most"), "at most ");
  assert.equal(boundWord("about"), "");
});

test("draft note is neutral and complete", () => {
  const note = draftNote(base, 5);
  assert.match(note, /Hi Example team/);
  assert.match(note, /within 5 working days/);
  assert.match(note, /1,020,000 EXM/);
  assert.match(note, /https:\/\/x\.example\/a/);
  assert.doesNotMatch(note, /\b(fraud|scam|fake|lie|lies|lied|lying)\b/i);
});

test("token shape check", () => {
  assert.equal(looksLikeToken("x".repeat(40)), true);
  assert.equal(looksLikeToken("short"), false);
  assert.equal(looksLikeToken("x".repeat(20) + " " + "y".repeat(20)), false);
  assert.equal(looksLikeToken(undefined), false);
});
