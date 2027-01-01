"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const kit = path.basename(__filename) === "check.cjs";
const dir = path.resolve(__dirname, kit ? "." : "../tools");
const tool = require(path.join(dir, "offerwatch_renew_evidence.js"));
const bytes = (a) => Buffer.from(JSON.stringify(a));
const run = "TEST0001",
  id = "SAFE0001",
  total = 99217;
const receipt = ["SEND0001", "MESSAGE_DELIVERED"];
function example() {
  const frames = Array.from({ length: 31 }, (_, j) => {
    const t = (j - 5) * 100;
    return [t, t >= 500 && t <= 1500 ? total : 0];
  });
  return [
    [1, run, [[id, "A", 1800, null, total]]],
    [1, run, [[id, [470, total], 0, frames, []]]],
  ];
}
function edit(change) {
  const [a, b] = example();
  change(a[2][0], b[2][0], b[2][0][3], a, b);
  return [a, b];
}
let checks = 0;
function reason(label, change) {
  const [a, b] = edit(change);
  const r = tool.read(bytes(a), bytes(b));
  assert.equal(r.A.reasons[label], 1, label);
  assert.equal(r.A.s + r.A.u + r.A.missLow, 1);
  assert.equal(r.status, "undefined");
  assert.equal(r.hundred, "undefined");
  assert.deepEqual(r, tool.audit(a, b));
  const packed = Buffer.from(tool.compact(bytes(a), bytes(b)));
  assert.deepEqual(tool.read(bytes(a), packed), r);
  assert.deepEqual(Buffer.from(tool.compact(bytes(a), packed)), packed);
  assert(![run, id, String(total)].some((x) => JSON.stringify(r).includes(x)));
  checks++;
}
reason("shown", () => {});
reason("absent", (a, b, f, s, e) => e[2].pop());
reason("gap", (a, b) => (b[3] = []));
reason("blocked", (a, b) => {
  b[3] = [];
  b[1] = false;
});
reason("blocked", (a, b) => {
  b[3] = [];
  b[1][1]++;
});
reason("blocked", (a, b) => {
  b[3] = [];
  b[1][0] = 799;
});
reason("gap", (a, b) => {
  b[3] = [];
  b[1][0] = 798;
});
reason("blocked", (a, b, f, s, e) => {
  a[3] = 0;
  e[2].pop();
});
reason("short", (a, b, f) => {
  a[3] = 1500;
  f[20][1] = 0;
});
reason("gap", (a, b, f) => f.splice(5, 1));
reason("gap", (a, b, f) => (f[2][1] = null));
reason("gap", (a, b, f) => f.splice(25));
reason("gap", (a, b, f) => f[2][0]++);
reason("cart", (a, b) => (b[1] = null));
reason("shown", (a, b) => {
  b[2] = 30;
});
reason("clock", (a, b) => (b[2] = 31));
reason("shown", (a, b) => {
  b[1].push("DEVICE");
  b[2] = 199;
});
reason("clock", (a, b) => {
  b[1].push("DEVICE");
  b[2] = 200;
});
reason("clock", (a, b) => {
  b[1] = [10, total, "DEVICE"];
  b[2] = 11;
});
reason("early", (a, b) => {
  b[1] = [501, total, "DEVICE"];
  b[2] = 100;
});
reason("early", (a, b) => (b[1][0] = 501));
reason("shown", (a, b) => (b[1][0] = 500));
reason("late", (a) => (a[2] = 1500));
reason("late", (a) => (a[3] = 1500));
reason("clock", (a) => (a[3] = 1599));
reason("clock", (a) => (a[3] = 1600));
reason("shown", (a) => (a[3] = 1601));
reason("wrong", (a, b, f) => {
  f[10][1]++;
  a[3] = 0;
  b[1] = false;
  f[11][1] = null;
});
reason("wrong", (a, b, f) => (f[12][1] = -1));
reason("unsafe", (a, b) => b[1][1]++);
reason("unsafe", (a, b) => (b[1] = false));
reason("duplicate", (a, b, f) => (f[12][1] = 0));
reason("short", (a, b, f) => (f[20][1] = 0));
function blank(frames) {
  frames.forEach((r) => (r[1] = 0));
}
reason("rejected", (a, b, f) => {
  blank(f);
  b[1][1]++;
});
reason("blank", (a, b, f) => {
  blank(f);
  b[1] = null;
});
reason("stopped", (a, b, f) => {
  blank(f);
  a[3] = 0;
});
for (const change of [
  (a, b, f, s) => (s[0] = 2),
  (a, b, f, s) => (s[2] = []),
  (a, b, f, s, e) => (e[1] = "WRONG000"),
  (a, b, f, s) => s[2].push(a),
  (a, b, f, s, e) => {
    s[2].push(["NEXT0001", ...a.slice(1)]);
    e[2].push(b);
  },
  (a) => (a[1] = "C"),
  (a) => (a[1] = ["B"]),
  (a) => (a[2] = 0),
  (a) => (a[3] = 1801),
  (a) => (a[4] = 0),
  (a) => (a[0] = "secret"),
  (a) => a.push(1),
  (a, b) => (b[0] = "NEXT0001"),
  (a, b) => b.push(0),
  (a, b) => (b[1] = true),
  (a, b) => b[1].push("HOST"),
  (a, b) => (b[1][0] = -1),
  (a, b) => (b[1][1] = 1e9 + 1),
  (a, b) => (b[2] = 501),
  (a, b) => (b[2] = "1"),
  (a, b, f) => (f[30][0] = 0),
  (a, b, f) => (f[0][1] = false),
  (a, b, f) => (f[1][1] = -2),
  (a, b, f) => (f[1][1] = 1.5),
  (a, b) => b[4].push([id, "notification_open"]),
  (a, b) => b[4].push([null, receipt[1]]),
]) {
  assert.throws(() => tool.audit(...edit(change)));
  checks++;
}
const [s, e] = example(),
  obs = e[2][0];
obs[4] = [
  receipt,
  ["SEND0002", "MESSAGE_ACCEPTED"],
  receipt,
  [receipt[0], "MESSAGE_ACCEPTED"],
];
const first = tool.audit(s, e).A;
assert.deepEqual(first.stages, { none: 0, accepted: 0, delivered: 1 });
assert.deepEqual(first.delivered, { s: 1, miss: 0, u: 0 });
assert.equal(first.attempts, 2);
obs[4].reverse();
assert.deepEqual(first, tool.audit(s, e).A);
s[2].push(["NEXT0001", "B", 1800, null, total]);
e[2].push(["NEXT0001", ...obs.slice(1)]);
assert.throws(() => tool.audit(s, e));
e[2][1][4] = [];
for (const bad of [
  Buffer.alloc(tool.limit + 1),
  Buffer.from([0xff]),
  Buffer.from(bytes(s).toString().replace("1800", "1800.000000000000001")),
  Buffer.from(bytes(s).toString().replace("1800", "18e2")),
])
  assert.throws(() => tool.read(bad, bytes(e)));
function cohort(n, miss, u) {
  const [a, b] = example(),
    units = [],
    events = [];
  for (const name of ["A", "B"]) {
    for (let j = 0; j < n; j++) {
      const unit = name + String(j).padStart(7, "0");
      units.push([unit, name, ...a[2][0].slice(2)]);
      if (name === "B" && j >= n - u) continue;
      const lane = structuredClone(b[2][0]);
      lane[0] = unit;
      if (name === "A" || j < miss) blank(lane[3]);
      events.push(lane);
    }
  }
  return tool.audit([1, run, units], [1, run, events]);
}
for (const factor of [10, 100]) {
  const k = factor === 10 ? "status" : "hundred";
  assert.equal(cohort(factor, 1, 0)[k], "guaranteed");
  assert.equal(cohort(factor - 1, 1, 0)[k], "excluded");
  assert.equal(cohort(factor, 1, 1)[k], "possible");
}
if (kit) {
  const files = ["store", "evidence"].map((x) =>
    path.join(__dirname, x + ".json"),
  );
  const result = tool.read(...files.map((f) => fs.readFileSync(f)));
  assert.equal(result.status, "possible");
  assert.deepEqual([result.A.n, result.B.n, result.B.u], [20, 20, 2]);
  assert.throws(() =>
    tool.read(...files.reverse().map((f) => fs.readFileSync(f))),
  );
}
console.log(
  "Receipt audit passed",
  checks,
  "classification and rejection cases plus receipt, privacy and 10x/100x checks.",
);
