"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const { test } = require("node:test");
const vm = require("node:vm");
const { run } = require("../tools/lead_audit.js");

const audit = (raw, budget = "100", last = false) =>
  run(raw, "100", budget, last);
const result = (checks, notices) => ({
  quotes: checks.length,
  hits: notices.length,
  checks,
  notices,
});

test("browser binding, no DOM or storage, independent calls", () => {
  const context = vm.createContext({});
  vm.runInContext(
    fs.readFileSync(require.resolve("../tools/lead_audit.js"), "utf8"),
    context,
  );
  const api = vm.runInContext("OfferAudit", context);
  assert.deepEqual(Object.keys(api), ["run"]);
  const raw = " 101  101\r\n100\t100 \r\n";
  const first = api.run(raw, "100", "2", false);
  first.auto.checks.push(3);
  assert.equal(
    JSON.stringify(api.run(raw, "100", "2", false)),
    JSON.stringify(audit(raw, "2")),
  );
});

test("registration already below is silent, exact cap counts, stop at two", () => {
  const prices = [99, 100, 101, 100, 99, 101, 99, 102, 100];
  const r = audit(prices.map((n) => n + " " + n).join("\n"));
  const expected = result([1, 3, 4, 6, 7], [4, 7]);
  assert.deepEqual(r, {
    n: 9,
    windows: 3,
    mismatch: 0,
    auto: expected,
    reconcile: expected,
    last: expected,
    current: expected,
  });
});

test("same-side change retries a disputed amount, matching quote clears dispute", () => {
  const r = audit("110 111\n110 112\n112 112\n115 100\n116 97");
  assert.equal(r.mismatch, 4);
  assert.equal(r.windows, 1);
  assert.deepEqual(r.auto, result([1], []));
  assert.deepEqual(r.reconcile, result([1, 3], []));
  assert.deepEqual(r.current, result([1, 4], [4]));
  const recovered = audit("110 111\n110 100\n111 100");
  assert.deepEqual(recovered.reconcile, result([1, 3], [3]));
  assert.deepEqual(recovered.current, result([1, 2], [2]));
});

test("unchanged disputed hint still crosses the last confirmed side", () => {
  const r = audit("101 101\n90 105\n90 99\n110 98\n110 101\n100 100");
  assert.deepEqual(r.auto, result([1, 2, 3, 4, 5, 6], [3, 6]));
  assert.deepEqual(r.reconcile, r.auto);
  assert.deepEqual(r.current, result([1, 3, 5, 6], [3, 6]));
});

test("last requires final permission and previous over-cap quote, including registration budget", () => {
  const raw = "110 110\n110 99\n110 98";
  assert.deepEqual(audit(raw).last, result([1], []));
  assert.deepEqual(audit(raw, "2", true).last, result([1, 3], [3]));
  assert.deepEqual(audit(raw, "1", true).last, result([1], []));
  assert.deepEqual(audit("90 90\n90 101", "2", true).last, result([1], []));
});

test("an extra check can spend the budget before the next entry", () => {
  const r = audit("130 131\n131 131\n100 100", "2", true);
  assert.deepEqual(r.auto, result([1, 3], [3]));
  assert.deepEqual(r.reconcile, result([1, 2], []));
  assert.deepEqual(r.last, r.auto);
});

test("maximum length and amounts retain exact integer distinctions", () => {
  const rows = Array.from({ length: 240 }, (_, i) =>
    i % 2 ? "999999999998 999999999998" : "999999999999 999999999999",
  );
  const r = run(rows.join("\n"), "999999999998", "100", false);
  assert.equal(r.n, 240);
  assert.equal(r.windows, 120);
  assert.deepEqual(r.auto, result([1, 2, 3, 4], [2, 4]));
  const mismatches = Array(240).fill("1 101").join("\n");
  assert.equal(audit(mismatches).auto.quotes, 100);
  assert.equal(audit(mismatches).mismatch, 240);
});

test("malformed inputs throw without echoing private data", () => {
  const valid = "1 2\n3 4";
  for (const raw of [
    null,
    1,
    [],
    "",
    "1 2",
    "1 2\n\n3 4",
    "1 2 3\n3 4",
    "1 2\n3",
    "1 2\n-1 1",
    "1 2\n1.0 1",
    "1e2 1\n1 2",
    "1 0\n2 2",
    "01 2\n1 2",
    "1 2\n3 1000000000000",
    "1 2\n3 private",
    Array(241).fill("1 2").join("\n"),
  ]) {
    assert.throws(
      () => audit(raw),
      (e) => !e.message.includes("private"),
    );
  }
  for (const cap of [
    null,
    1,
    NaN,
    "0",
    "-1",
    "1.5",
    "1e3",
    "010",
    "1000000000000",
    "1\n",
  ])
    assert.throws(() => run(valid, cap, "2", true));
  for (const budget of [false, 1, "0", "101", "2.5", "01"])
    assert.throws(() => audit(valid, budget));
  for (const last of ["false", 1, null, undefined])
    assert.throws(() => run(valid, "1", "1", last));
});
