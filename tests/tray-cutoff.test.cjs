"use strict";
const assert = require("node:assert/strict"),
  test = require("node:test");
const { runs } = require("../results/measured/tray-cutoff.json");
const { grade, validate } = require("../optional/tray_cutoff.cjs");
const prices = [97000, 96000, 95000, 97000, 98000];
const size = (x) => Buffer.byteLength(JSON.stringify(x));
test("Enforced 1-second deadlines account for aborted HTTP requests independently of paid replies", () => {
  const token = "x".repeat(22);
  for (const r of runs.flat()) {
    let count = 0,
      finished = 0,
      bytes = 1460;
    for (const [i, w] of r.wires.entries()) {
      const skus = Array.from(
        { length: w.count },
        (_, j) => "S" + String(count + j).padStart(3, "0"),
      );
      const items = skus.map((k, j) => {
        const p = prices[(count + j) % 5];
        return [k, String(p), String(p + 3000)];
      });
      const request = size(["cart-1", token, skus]);
      const response = size(["cart-1", token, 1800000000000, items]);
      assert.equal(w.request, 122 + String(request).length + request);
      assert.equal(w.reuse, i > 0);
      if (w.cancelled) {
        assert.equal(i, r.wires.length - 1);
        assert.equal(w.response, 0);
        assert.equal(w.received, undefined);
      } else {
        assert.equal(w.sent, request);
        assert.equal(w.received, response);
        assert.equal(w.response, 187 + String(response).length + response);
        finished += w.count;
      }
      count += w.count;
      bytes += w.request + w.response;
    }
    assert.equal(r.bytes, bytes);
    assert.deepEqual(grade(r), {
      confirmed: finished,
      cancelled: count - finished,
      unsent: 25 - count,
      bytes,
    });
    assert(finished >= r.at.length);
    assert(r.at.every((t) => t < 1000));
  }
});
test("Two trial orders expose a late report even when all ten prices in a reply were received", () => {
  const outcomes = new Map();
  for (const r of runs.flat()) {
    const k = r.cost + "-" + r.cap;
    if (!outcomes.has(k)) outcomes.set(k, []);
    outcomes.get(k).push(r.reports.length);
  }
  assert.equal(outcomes.size, 18);
  assert.deepEqual(outcomes.get("10-25"), [25, 25]);
  assert.deepEqual(outcomes.get("40-15"), [15, 15]);
  assert.deepEqual(outcomes.get("80-10"), [10, 4]);
  assert.deepEqual(outcomes.get("80-25"), [0, 0]);
  for (const r of runs.flat().filter((x) => x.cost === 80 && x.cap === 10))
    assert.equal(grade(r).confirmed, 10);
});
test("Out-of-window reports, forged orders and missing requests fail closed", () => {
  for (const fn of [
    (x) => (x.at[0] = 1000),
    (x) => (x.reports[0][2] = "1"),
    (x) => x.started.pop(),
    (x) => x.bytes++,
    (x) => x.wires[0].count++,
  ]) {
    const d = structuredClone(require("../results/measured/tray-cutoff.json"));
    fn(d.runs[0][0]);
    assert.throws(() => validate(d));
  }
});
