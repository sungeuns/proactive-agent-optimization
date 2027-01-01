"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const kit = path.basename(__filename) === "check.cjs",
  folder = kit ? __dirname : path.join(__dirname, "../tools");
const load = (k) =>
  require(path.join(folder, "offerwatch_renew_phase" + k + ".js"));
const m = load("_estimate"),
  policy = load("_overlap");
const csv = fs.readFileSync(
  path.join(
    __dirname,
    kit ? "timing.csv" : "../examples/renew-phase/timing.csv",
  ),
  "utf8",
);
const data = m.parse(csv);
assert.equal(data.length, 6);
assert.equal(m.compare(csv, 100).early.possible, 18);
const row = [2840, 4840, 6840, 950, 950, 950];
const ok = (r, wait, split, known = true) =>
  m.project(r, wait, split, known).filter((e) => e.status === "candidate")
    .length;
assert.equal(ok(row, 100, true), 3);
assert.equal(ok(row, 100, false), 2);
assert.equal(ok(row, 840, true), 0);
assert.equal(ok(row, 490, true), 0);
assert.equal(ok(row, 489, true), 3);
const mixed = [2840, 4840, 6840, 950, 349, 350];
assert.equal(m.project(mixed, 100, true)[1].status, "occupied");
mixed[4]++;
assert.equal(m.project(mixed, 100, true)[1].status, "candidate");
assert.equal(ok([6840, 4840, 2840, 950, 950, 950], 100, true, false), 2);
const head = m.header + "\n",
  line = row.join(",");
for (const text of [
  "",
  head,
  head + line + ",",
  head + line + "\n\n",
  head + line.replace("950", "0950"),
  head + line.replace("950", "9.5e2"),
  head + line.replace("950", "0"),
  head + "-1," + line,
  head + line.replace("950", " 123"),
  head + line.replace("950", "3600001"),
  head + (line + "\n").repeat(2001),
  head + "a".repeat(131072),
  head + "<img src=x>",
  head + line + "\x00",
])
  assert.throws(() => m.parse(text));
assert.deepEqual(m.parse("\uFEFF" + m.header + "\r\n" + line + "\r\n"), [row]);
for (const wait of [false, null, "1", 1.5, NaN, -1, 2000])
  assert.throws(() => m.compare(csv, wait));
const board = {
  rev: 4,
  series: "campaign",
  items: ["A", "B", "C"].map((sku, i) => ({
    sku,
    unit: 500,
    shipping: 10,
    due: 5000 + i * 2000,
  })),
};
const local = { allowed: true, cap: 510, skus: ["A", "B", "C"] };
const state = policy.begin("campaign", 4, 1000, 100);
assert.equal(policy.claim(state, board, 1099, local).status, "wait");
assert.equal(
  policy.claim(state, board, 1100, { ...local, allowed: false }).status,
  "off",
);
assert.throws(() => policy.claim(state, { ...board, rev: 5 }, 1100, local));
assert.equal(
  policy.claim(state, board, 1100, { ...local, cap: 509 }).status,
  "empty",
);
const c = policy.claim(state, board, 1100, local);
assert.equal(c.ticket.rev, 10);
assert.equal(c.ticket.sku, "A");
assert.equal(policy.claim(c.round, board, 4000, local).status, "busy");
const bill = {
  series: "campaign",
  sku: "A",
  rev: 10,
  zone: "63122",
  currency: "KRW",
  quantity: 1,
  started: 1105,
  finished: 1950,
  status: 201,
  total: 510,
  fee: 0,
  unit: 500,
  shipping: 10,
  until: 5000,
};
const decide = (edits = {}, at = 2000, allowed = true) =>
  policy.complete(c.round, { ...bill, ...edits }, 2000, allowed, at);
for (const edits of [
  { rev: 11 },
  { series: "other" },
  { sku: "B" },
  { shipping: 11 },
  { total: 511 },
  { quantity: 2 },
  { fee: 1 },
  { status: 400 },
  { until: 5001 },
  { finished: 2001 },
])
  assert.equal(decide(edits, 2200).status, "reject");
assert.equal(decide({}, 3600).status, "late");
assert.equal(decide({}, 3599).status, "candidate");
assert.equal(decide({}, 2000, false).status, "off");
assert.equal(decide({}, 2000, false).round.closed, true);
const done = decide();
assert.equal(policy.claim(done.round, board, 3200, local).status, "busy");
assert.throws(() => policy.submitted(done.round, 1999));
const committed = policy.submitted(done.round, 2000);
assert.throws(() => policy.submitted(committed, 2000));
assert.equal(committed.next, 3100);
assert.equal(committed.free, 3400);
assert.equal(policy.claim(committed, board, 3100, local).ticket.sku, "B");
// Independent integer reference, including cases with fewer than three checks.
function reference(row, wait, split, known) {
  let time = wait,
    free = 0;
  const due = row.slice(0, 3);
  if (known) due.sort((a, b) => a - b);
  const result = [];
  let i = 0;
  for (const deadline of due) {
    if (known && time + 1400 >= deadline) continue;
    const end = time + row[3 + i++];
    const status =
      end + 1400 >= deadline ? "late" : end < free ? "occupied" : "candidate";
    if (status === "candidate") free = end + 1400;
    result.push([time, end, deadline, status]);
    time = Math.max(time + 2000, end, split ? 0 : free);
  }
  return result;
}
let n = 0,
  seed = 288;
function rnd(k) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return seed % k;
}
for (let j = 0; j < 5000; j++) {
  const r = Array.from({ length: 6 }, (_, i) => 1 + rnd(i < 3 ? 10000 : 3100));
  const delay = rnd(2000);
  for (const split of [true, false])
    for (const known of [true, false]) {
      const events = m.project(r, delay, split, known);
      assert.deepEqual(
        events.map((e) => [e.ask, e.reply, e.due, e.status]),
        reference(r, delay, split, known),
      );
      assert.equal(new Set(events.map((x) => x.sku)).size, events.length);
      n++;
    }
}
console.log(
  n,
  "timing cases, amount, consent, slot, input and budget checks passed",
);
