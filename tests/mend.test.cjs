"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const W = require("../tools/when.js"),
  M = require("../tools/mend.js");
const { open } = require("../tools/mend_agent.cjs");
const created = 1800000000,
  at = (i) => created + 60 * i;
const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
const windows = [
  ["A", at(1), at(3)],
  ["B", at(2), at(6)],
  ["C", at(4), at(9)],
  ["D", at(4), at(10)],
  ["E", at(8), at(11)],
];
const revised = [["A", at(3), at(5)], windows[1], ["D", at(5), at(9)], ["E", at(6), at(9)]];
const base = W.publish({ scope, created, windows, approved: true });
const slots = Array.from({ length: 10 }, (_, i) => at(i + 1));
const grant = {
  scope,
  created,
  registeredAt: created - 1,
  until: at(11),
  items: windows.map((r) => r[0]),
  slots,
  budget: 2,
  reserve: 15,
  slack: 2,
  localId: "test",
  strategy: "announced",
  approved: true,
  replacements: 2,
};
const config = {
  base,
  scope,
  created: created + 5,
  windows: revised,
  approved: true,
  confirmWithdrawal: true,
};
const edit = (overrides) => M.publish({ ...config, ...overrides });
test("Full public revision, ongoing offers and affirmative withdrawal", () => {
  assert.deepEqual(M.review(config), { changed: 3, withdrawn: ["C"], series: created });
  assert.deepEqual(M.read(edit({ created: at(2) + 1 }), base, scope).windows, revised);
  assert.deepEqual(M.read(edit({ windows: [] }), base, scope).windows, []);
  for (const overrides of [
    { approved: false },
    { confirmWithdrawal: 0 },
    { windows: [], confirmWithdrawal: false },
    { created },
    { created: at(6) },
    { base: edit() },
    { scope: { ...scope, country: "US", currency: "USD" } },
    { windows: [["F", at(3), at(5)]] },
    { windows: [revised[0], revised[0]] },
    { windows: [["A", created, at(1)]] },
  ])
    assert.throws(() => edit(overrides));
});
test("Revision before registration check or inside first reply retains the read cap", () => {
  const early = open(base, grant);
  assert.deepEqual(early.status().times, [at(2), at(8)]);
  assert.equal(early.replace(edit(), created + 59), "replanned");
  assert.deepEqual(early.status().times, [at(3), at(7)]);
  const s = open(base, grant);
  assert.equal(s.advance(at(2)).state, "read");
  assert.equal(s.replace(edit(), at(2) + 1), "replanned");
  const resumed = open(base, grant, JSON.parse(JSON.stringify(s.checkpoint())));
  assert.deepEqual(resumed.advance(at(2) + 1), { state: "wait", due: at(6) });
  assert.equal(resumed.replace(edit(), at(2) + 2), "duplicate");
  assert.equal(resumed.status().updates, 1);
  assert.equal(resumed.advance(at(6)).state, "read");
  assert.throws(() => resumed.replace(edit({ created: at(3) }), at(6)));
  assert.equal(resumed.advance(at(6)).state, "closed");
  assert.equal(resumed.status().used, 2);
});
test("Atomic refusal of stale, cross-scope, ambiguous, future and over-budget data", () => {
  const s = open(base, grant);
  s.replace(edit({ created: created + 7 }), at(1));
  const saved = s.checkpoint();
  for (const text of [
    edit(),
    edit({ windows: [], created: created + 7 }),
    edit({ created: at(2) }),
    edit() + " ",
    base,
    edit().replace("demo", "new"),
    edit().replace('"series":1800000000', '"series":1800000001'),
    "{",
  ]) {
    assert.throws(() => s.replace(text, at(1)));
    assert.deepEqual(s.checkpoint(), saved);
  }
  assert.throws(() => s.replace(edit({ created: at(1) }), at(1) - 1));
  s.replace(edit({ created: at(1), windows: [] }), at(1));
  assert.throws(() => s.replace(edit({ created: at(1) + 1 }), at(1) + 1));
  for (const opt of [
    { approved: false },
    { replacements: undefined },
    { replacements: 33 },
    { strategy: "spread" },
  ])
    assert.throws(() => open(base, { ...grant, ...opt }));
  assert.throws(() => open(base, { ...grant, replacements: 0 }).replace(edit(), at(1)));
});
test("Unrelated edits do not move reads. Stop and local removal survive restart", () => {
  const s = open(base, { ...grant, items: ["B"] });
  const before = s.status().times;
  assert.equal(s.replace(edit(), at(1)), "unchanged");
  assert.deepEqual(s.status().times, before);
  s.remove(["B"]);
  const r = open(base, { ...grant, items: ["B"] }, s.checkpoint());
  assert.throws(() => r.replace(edit(), at(1)));
  assert.equal(r.advance(at(2)).state, "closed");
  const other = open(base, grant);
  other.stop();
  assert.equal(open(base, grant, other.checkpoint()).advance(at(1)).state, "closed");
});
test("Changed grant, corrupt and aliased checkpoints cannot reset limits", () => {
  const copy = structuredClone(grant);
  const s = open(base, copy);
  copy.items.length = copy.slots.length = 0;
  copy.scope.store = "wrong";
  s.replace(edit(), at(1));
  const before = s.checkpoint();
  const r = open(base, grant, before);
  before.state.times.length = 0;
  assert.throws(() => open(base, grant, before));
  assert.deepEqual(r.status().times, [at(4), at(7)]);
  for (const opt of [
    { budget: 3 },
    { localId: "another" },
    { replacements: 1 },
    { preferStarts: true },
  ])
    assert.throws(() => open(base, { ...grant, ...opt }, s.checkpoint()));
});
test("Every delay, skipped wake, cap and restart respects disjoint charged times", () => {
  for (let budget = 0; budget <= 10; budget++)
    for (let cut = 0; cut <= 10; cut++)
      for (let sleep = 0; sleep <= 10; sleep++) {
        const g = { ...grant, budget };
        let s = open(base, g);
        const charged = new Set();
        for (let i = 0; i <= 10; i++) {
          const state = s.advance(at(i) + (sleep === i ? 5 : 0));
          if (state.state === "read") {
            assert.equal(state.due, at(i));
            assert.ok(i !== sleep && !charged.has(i));
            charged.add(i);
          }
          if (i === cut && charged.size < budget && !s.status().stopped) s.replace(edit(), at(i) + 6);
          if (i === 5 || i === cut) s = open(base, g, s.checkpoint());
          assert.equal(s.status().used, charged.size);
          assert.ok(charged.size + s.status().times.length <= budget);
        }
        assert.equal(s.advance(g.until - g.reserve).state, "closed");
      }
});
test("No partial revision or implicit cancellation is accepted", () => {
  const full = JSON.parse(edit());
  for (const broken of [
    { withdrawn: [] },
    { withdrawn: ["A", "C"] },
    { windows: [] },
    { windows: full.windows.slice(1) },
  ]) {
    const text = JSON.stringify({ ...full, ...broken });
    assert.throws(() => open(base, grant).replace(text, at(1)));
  }
});
test("Dropped revisions can be skipped without replaying withdrawn watches", () => {
  const s = open(base, grant);
  s.remove(["A", "C"]);
  const latest = edit({ created: at(2), windows: [...revised].reverse() });
  assert.equal(s.replace(latest, at(2)), "replanned");
  assert.deepEqual(s.checkpoint().state.items, ["B", "D", "E"]);
  assert.throws(() => s.replace(edit(), at(2) + 1));
  assert.equal(s.status().updates, 1);
});
