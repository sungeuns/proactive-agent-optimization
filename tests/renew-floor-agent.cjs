"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const kit = path.basename(__filename) === "check.cjs";
const api = require(
  kit ? "./offerwatch_renew_floor.js" : "../tools/offerwatch_renew_floor.js",
);
const example = fs.readFileSync(
  path.join(
    __dirname,
    kit ? "shadow.csv" : "../examples/renew-floor/shadow.csv",
  ),
  "utf8",
);
const { header, decision, audit } = api;
const data = {
  cap: 99000,
  item: 95000,
  shipping: 4000,
  scope: "fixed",
  age: 0,
  ttl: 20,
};
const cases = [
  [{}, "check"],
  [{ shipping: null }, "check"],
  [{ cap: 98999 }, "shadowSkip"],
  [{ cap: 98000, scope: "private" }, "check"],
  [{ shipping: 4001, scope: "changed" }, "check"],
  [{ shipping: 4001, age: 20 }, "check"],
  [{ shipping: 4001, scope: "estimate" }, "shadowDelay"],
  [{ cap: 98000, scope: "unknown" }, "check"],
];
for (const [p, key] of cases) assert.equal(decision({ ...data, ...p }), key);
assert.deepEqual(audit("\ufeff" + example.replace(/\n/g, "\r\n")), {
  requests: 2000,
  remain: 20,
  delayed: 0,
  skipped: 1980,
  qualified: 20,
  lost: 0,
  unknown: 0,
  unchecked: 0,
  violations: 0,
  stale: 0,
  ten: true,
  hundred: true,
  status: "observed",
});
for (const s of [
  "",
  example.repeat(2),
  example.replace("1980", "=2"),
  example.replace("1980", "-2"),
  example.replace("1980", "00"),
  example.replace("fixed", "guest"),
  example.replace("1980", "1e6"),
  example.replace("95000", "99001"),
  example.replace("1980", "1000001"),
  "0".repeat(1000001),
])
  assert.throws(() => audit(s));
const shadow = (s) => audit(header + "\n" + s);
const bad = shadow("8,99000,95000,4001,99000,fixed,1,20");
assert.equal(bad.status, "stop");
assert.equal(bad.lost, 8);
assert(!bad.hundred);
assert.equal(shadow("1,98000,95000,4000,?,fixed,1,20").unchecked, 1);
assert.equal(shadow("1,98000,95000,4000,98999,fixed,1,20").status, "stop");
assert.equal(
  shadow("1,98000,95000,4000,99000,fixed,1,20").status,
  "incomplete",
);
assert.equal(shadow("1,98000,95000,4000,99000,estimate,1,20").delayed, 1);
assert.equal(shadow("4,98000,95000,?,99000,fixed,1,20").remain, 4);
let count = 0;
for (const scope of ["fixed", "private", "estimate", "changed", "unknown"])
  for (const shipping of [null, 0, 1, 2, 3])
    for (const cap of [95000, 95001, 95002, 95003])
      for (const age of [0, 1, 2])
        for (const ttl of [0, 1, 2]) {
          const k = decision({ ...data, cap, shipping, scope, age, ttl });
          const defer =
            shipping !== null && shipping > cap - 95000 && ttl > age;
          assert.equal(
            k,
            defer && scope === "fixed"
              ? "shadowSkip"
              : defer && scope === "estimate"
                ? "shadowDelay"
                : "check",
          );
          count++;
        }
for (let i = 0; i < 2000; i++) {
  for (const gap of [0, 1, 2, 3, 4, 100, 500, 950, 951, 1000, 10000]) {
    const tier = gap === 0 ? 0 : Math.min(13, Math.floor(Math.log2(gap)) + 1);
    const r = { ...data, scope: "estimate", shipping: 4000 + gap };
    assert.equal(api.slot(r, i, false), 100 + 28 * tier + (i % 28));
    assert.equal(
      api.slot(r, i, true),
      gap > 950
        ? 492 + Math.floor((391 * i) / 1999)
        : 100 + 28 * tier + (i % 28),
    );
  }
}
assert.equal(api.slot({ ...data, age: 20 }, 1999), 491);
assert.throws(() => api.slot(data, 2000));
const file = process.argv[2];
if (
  file &&
  (process.argv.length !== 3 ||
    !file.endsWith(".csv") ||
    !fs.statSync(file).isFile() ||
    fs.statSync(file).size > 1000000)
)
  throw Error("1MB 이하의 CSV 한 개를 지정하세요.");
console.log(
  count + " local checks passed",
  JSON.stringify(audit(file ? fs.readFileSync(file, "utf8") : example)),
);
