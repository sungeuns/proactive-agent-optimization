"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { spawnSync } = require("node:child_process");
const { start } = require("../tools/twin_agent.cjs");
const at = 1798329600,
  scope = { store: "temp", currency: "KRW", country: "KR" };
const read = (name) => fs.readFileSync(path.resolve(__dirname, "../examples/twin", name), "utf8");
const baseline = read("before.csv"),
  current = read("after.csv"),
  text = read("postage.tsv");
const prior = text.replaceAll("KR:99500 KRW", "KR:120000 KRW");
const config = {
  ...scope,
  baseline,
  registeredAt: at - 100,
  expiresAt: at + 8000,
  approved: [1, 2, 3],
  budget: { ceiling: "101500" },
  maxAge: 1200,
  priority: "guarded",
  margin: 30,
  nextIn: 900,
};
function snap(delta = 0, changes = {}) {
  const observedAt = at + delta;
  return {
    ...scope,
    current,
    observedAt,
    now: observedAt,
    limit: 1,
    postage: { ...scope, kind: "tsv", confirmed: true, text, observedAt, ...changes },
  };
}
const quote = {
  ...scope,
  quantity: 1,
  before: 1,
  price: "99500",
  extra: "0",
  total: "99500",
  observedAt: at + 3,
  available: true,
};
test("delivery-only change reopens the unchanged price after restart", () => {
  const old = start(config);
  assert.deepEqual(old.plan(snap(0, { text: prior })), []);
  const copy = JSON.stringify(old.checkpoint());
  for (const token of ["99500", "QUILT", "tsv", "KRW", scope.store, "KR:"])
    assert.ok(!copy.includes(token));
  const resumed = start(config, JSON.parse(copy));
  assert.deepEqual(resumed.plan(snap()), []);
  const [task] = resumed.plan(snap(1));
  assert.equal(task.before, 1);
  assert.equal(task.issuedAt, at + 1);
  assert.equal(resumed.observeEnd(task, at + 7200), false);
  for (const country of [null, undefined, "US", "kr"]) {
    assert.equal(resumed.accepts(task, { ...quote, country }, at + 4), false);
  }
  assert.equal(resumed.accepts(task, quote, at + 4), true);
  assert.equal(resumed.accepts(task, { ...quote, total: "102500", extra: "3000" }, at + 4), false);
  assert.equal(resumed.remove(1), true);
  assert.equal(resumed.accepts(task, quote, at + 4), false);
  assert.deepEqual(resumed.plan(snap(5)), []);
});
test("bound country, connection and current observation are required", () => {
  const state = start(config).checkpoint();
  for (const country of ["kr", "KOR", "K1", "", 12, false, {}])
    assert.throws(() => start({ ...config, country }));
  for (const country of ["US", undefined]) assert.throws(() => start({ ...config, country }, state));
  assert.throws(() => start({ ...config, budget: undefined }));
  for (const change of [
    { confirmed: false },
    { observedAt: at - 1 },
    { store: "other" },
    { currency: "EUR" },
    { country: "US" },
    { country: undefined },
    { kind: "json" },
    { text: "x" },
  ]) {
    const s = start(config);
    assert.throws(() => s.plan(snap(0, change)));
    assert.equal(s.checkpoint().last, at - 100);
    assert.equal(s.plan(snap())[0].before, 1);
  }
  for (const key of ["schedule", "fees"]) {
    const x = snap();
    assert.throws(() => start(config).plan({ ...x, [key]: { ...x.postage, rows: [] } }));
  }
  assert.throws(() => start({ ...config, country: undefined }).plan(snap()));
});
test("a missing update returns to price-only and an unsupported rate cannot suppress the row", () => {
  const s = start({ ...config, priority: "unseen" });
  s.plan(snap(0, { text: prior }));
  assert.equal(s.plan({ ...snap(1), postage: undefined })[0].before, 1);
  assert.equal(
    start({ ...config, priority: "rotation" }).plan(
      snap(0, { text: prior.replace("KR:::", "KR:Jeju::") }),
    )[0].before,
    1,
  );
});
test("a wrong end cancels this cart and prevents the same feed from hiding subsequent opportunities", () => {
  const s = start(config);
  const [task] = s.plan(snap());
  assert.equal(s.observeEnd(task, at + 3), true);
  assert.equal(s.accepts(task, quote, at + 4), false);
  const after = start(config, s.checkpoint());
  assert.equal(after.plan(snap(5, { text: prior }))[0].before, 3);
});
test("one option at a time and all user limits still apply", () => {
  const newer = snap(0, { text: text.replaceAll("KR:99500 KRW", "KR:99000 KRW") });
  assert.equal(start(config).plan(newer)[0].before, 3);
  assert.equal(start({ ...config, approved: [3] }).plan(snap()).length, 0);
  const budget = [
    { before: 1, ceiling: "99500", minFee: "1" },
    { before: 2, ceiling: "150000" },
    { before: 3, ceiling: "101999" },
  ];
  assert.deepEqual(start({ ...config, budget }).plan(snap()), []);
  assert.equal(start(config).plan(newer)[0].checkBefore, at + 570);
});
test("local CLI demonstration uses the same released examples", () => {
  const r = spawnSync(process.execPath, [require.resolve("../tools/twin_agent.cjs"), "postage"], {
    cwd: __dirname,
    env: {},
    timeout: 5000,
    encoding: "utf8",
  });
  assert.ifError(r.error);
  assert.equal(r.status, 0);
  assert.deepEqual(JSON.parse(r.stdout), { initial: 0, after: 1, accepted: true, duplicate: false });
});
