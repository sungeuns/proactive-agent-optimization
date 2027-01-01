"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { consider } = require(
  path.join(
    __dirname,
    path.basename(__filename) === "retry.cjs" ? "" : "../tools",
    "offerwatch_renew_twins_retry.js",
  ),
);

const identity = (shop) => ({
  shop,
  sku: "OW-" + shop,
  zone: "04524",
  currency: "KRW",
  quantity: 1,
  guest: true,
});
function example(mode = "any") {
  return {
    mode,
    allowed: true,
    seen: false,
    budget: 2,
    checkMs: 200,
    registered: 1000,
    now: 2100,
    rev: 8,
    open: ["A", "B"].map((shop, i) => ({
      ...identity(shop),
      unit: 100000 + i * 1000,
      shipping: 0,
      feeRev: 1,
    })),
    offers: ["A", "B"].map((shop, i) => ({
      ...identity(shop),
      unit: 95000 + i * 2000,
      feeRev: 2,
      gap: false,
      sameScope: true,
      rev: 8,
      from: 2000,
      until: 5000,
      inStock: true,
    })),
  };
}
// All records are synthetic. The decision never sees the unrequested bill.
function reply(s, i, shipping) {
  const p = s.offers[i];
  return {
    asked: s.now,
    received: s.now + 100,
    allowed: true,
    seen: false,
    bill: {
      ...identity(p.shop),
      unit: p.unit,
      shipping,
      fee: 0,
      total: p.unit + shipping,
      status: 201,
      rev: p.rev,
      feeRev: p.feeRev,
      until: p.until,
      inStock: true,
    },
  };
}
function play(state, fees) {
  const s = { ...state },
    replies = [],
    path = [],
    trace = [];
  for (let n = 0; n <= 2; n++) {
    const r = consider(s, replies);
    trace.push(r);
    if (r.status !== "check") return { r, path, trace };
    const i = "AB".indexOf(r.shop);
    assert(i >= 0 && !path.includes(i));
    path.push(i);
    assert.deepEqual(r, {
      status: "check",
      shop: r.shop,
      ordinal: path.length,
    });
    replies.push(reply(s, i, fees[i]));
    s.now = replies.at(-1).received;
  }
  assert.fail("unexpected third check");
}

function withBands(s, fees, width) {
  const banded = structuredClone(s);
  for (let i = 0; i < 2; i++) {
    banded.offers[i].band = {
      previous: "recorded_fee",
      current: s.open[i].shipping === fees[i] ? "recorded_fee" : "another_rate",
      base: Math.floor(fees[i] / width) * width,
      width,
    };
  }
  return banded;
}
if (process.argv.includes("--demo")) {
  for (const fees of [
    [5000, 2000],
    [4000, 1000],
  ]) {
    for (const mode of ["any", "best"]) {
      console.log(
        JSON.stringify({ mode, fees, trace: play(example(mode), fees).trace }),
      );
    }
  }
  const gap = example("best");
  for (const p of gap.offers) p.gap = true;
  const fees = [5000, 2000];
  console.log(
    JSON.stringify({
      withoutBand: play(gap, fees).trace,
      withBand: play(withBands(gap, fees, 1000), fees).trace,
    }),
  );
  return;
}
let pairs = 0,
  runs = 0,
  rescued = 0,
  dearer = 0;
for (const old of [
  [8, 9],
  [9, 8],
  [8, 8],
]) {
  for (let a = 7; a <= 11; a++)
    for (let b = 7; b <= 11; b++)
      for (let f = 0; f <= 4; f++)
        for (let g = 0; g <= 4; g++)
          for (let mask = 0; mask < 4; mask++) {
            const unit = [a, b],
              fees = [f, g],
              totals = [a + f, b + g],
              best = Math.min(...totals);
            const first = old[0] <= old[1] ? 0 : 1;
            const s = example();
            const uncertain = [];
            for (let i = 0; i < 2; i++) {
              s.open[i].unit = old[i];
              s.open[i].shipping = 2;
              const gap = Boolean(mask & (1 << i));
              s.offers[i].unit = unit[i];
              s.offers[i].gap = gap;
              s.offers[i].feeRev = fees[i] === 2 ? 1 : 2;
              uncertain.push(gap || fees[i] !== 2);
            }
            pairs++;
            // Model each possible fee separately. A stable fee is known, an
            // uncertain one could be zero. Ties retain the first valid quote.
            const floor = unit.map((v, i) => (uncertain[i] ? v : v + 2));
            for (const mode of ["any", "best"]) {
              const { r, path } = play({ ...s, mode }, fees);
              const expected = [first, 1 - first].filter((i) => floor[i] < 10);
              if (expected.length === 2) {
                const [i, j] = expected;
                let reverse;
                if (uncertain[i] === uncertain[j])
                  reverse = floor[j] < floor[i];
                else if (mode === "any" || floor[i] === floor[j])
                  reverse = uncertain[i];
                else reverse = floor[j] < floor[i];
                if (reverse) expected.reverse();
                const [u, v] = expected;
                if (mode === "any" ? totals[u] < 10 : totals[u] <= floor[v])
                  expected.pop();
              }
              assert.deepEqual(path, expected);
              assert.equal(r.status, best < 10 ? "candidate" : "quiet");
              if (best < 10) {
                const pick =
                  path.length === 2 && totals[path[1]] < totals[path[0]]
                    ? path[1]
                    : path[0];
                assert.deepEqual(r, {
                  status: "candidate",
                  shop: "AB"[pick],
                  total: totals[pick],
                  until: 5000,
                });
                assert(r.total < 10);
                if (mode === "best") assert.equal(r.total, best);
                else {
                  rescued += Number(path.length === 2);
                  dearer += Number(r.total > best);
                }
              }
              runs++;
            }
          }
}
assert(rescued > 0 && dearer > 0);
const s = example(),
  a = reply(s, 0, 5000);
s.now = a.received;
const b = reply(s, 1, 2000);
s.now = b.received;
const valid = [a, b];
function check(status, state, replies = []) {
  const result = consider(state, replies);
  assert.equal(result.status, status);
  if (!["candidate", "check"].includes(status))
    assert.deepEqual(result, { status });
}
check("candidate", s, valid);
check("check", s, [a]);
check("reject", s, [b]);
check("reject", s, [a, a]);
check("reject", s, [a, b, a]);
check("reject", s, [a, {}]);
check("reject", s, [a, { ...b, asked: a.received - 1 }]);
check("reject", s, [{ ...a, asked: 1999 }]);
check("reject", s, [a, { ...b, received: s.now + 1 }]);
check("reject", s, [{ ...a, received: a.asked - 1 }]);
check("withdrawn", { ...s, seen: true }, [a]);
check("withdrawn", { ...s, allowed: false }, valid);
check("withdrawn", s, [{ ...a, allowed: false }]);
check("withdrawn", s, [a, { ...b, seen: true }]);
check("budget", { ...s, budget: 1 }, [a]);
check("budget", { ...s, budget: 0 });
check("reject", { ...s, budget: 1 }, valid);
check("check", { ...s, now: 3399 }, [a]);
check("late", { ...s, now: 3400 }, [a]);
check("candidate", { ...s, now: 3599 }, valid);
check("late", { ...s, now: 3600 }, valid);
check("late", { ...s, now: 5000 }, [a]);
check("late", { ...s, now: 3500 }, [a, { ...b, asked: 3400, received: 3500 }]);
for (const change of [
  { mode: "cheapest" },
  { budget: 3 },
  { budget: 1.5 },
  { budget: "2" },
  { checkMs: 0 },
  { checkMs: NaN },
  { now: 1999 },
  { registered: 2000 },
  { rev: 9 },
  { open: [s.open[0]] },
  { offers: [null, null] },
]) {
  check("reject", { ...s, ...change });
}
for (const key of ["budget", "checkMs"]) {
  const state = { ...s };
  delete state[key];
  check("reject", state);
}
for (const i of [0, 1]) {
  for (const patch of [
    { zone: "63122" },
    { quantity: 2 },
    { sku: "OW-X" },
    { shop: "X" },
    { currency: "USD" },
    { guest: false },
    { unit: "95000" },
    { unit: 0 },
    { feeRev: -1 },
  ]) {
    for (const key of ["open", "offers"]) {
      check("reject", {
        ...s,
        [key]: s[key].map((p, j) => (i === j ? { ...p, ...patch } : p)),
      });
    }
  }
  for (const patch of [
    { inStock: false },
    { sameScope: false },
    { from: 99999 },
    { until: 5001 },
    { rev: 9 },
    { feeRev: 0 },
    { gap: 1 },
    { gap: null },
    { coupon: 500 },
    { feeRev: Infinity },
  ]) {
    check("reject", {
      ...s,
      offers: s.offers.map((p, j) => (j === i ? { ...p, ...patch } : p)),
    });
  }
  for (const patch of [
    { shop: "X" },
    { sku: "OW-X" },
    { zone: "63122" },
    { currency: "USD" },
    { guest: false },
    { quantity: 2 },
    { inStock: false },
    { status: 200 },
    { unit: 1234 },
    { shipping: -1 },
    { total: 0 },
    { tax: 100 },
    { fee: 1 },
    { until: 4999 },
    { rev: 7 },
    { feeRev: 3 },
  ]) {
    const records = valid.slice(0, i + 1);
    records[i] = { ...records[i], bill: { ...records[i].bill, ...patch } };
    check("reject", s, records);
  }
}
const known = example();
known.offers[0].feeRev = 1;
const conflict = reply(known, 0, 5000);
check("reject", { ...known, now: 2200 }, [conflict]);
// A gap alone invalidates the old fee. A reverted fee still has a newer revision.
known.offers[0].gap = true;
check("check", { ...known, now: 2200 }, [conflict]);
const reverted = example();
reverted.open[0].shipping = 5000;
reverted.open[0].unit = 95000;
assert.deepEqual(play(reverted, [5000, 2000]).path, [0, 1]);
const early = reply(example(), 0, 4000);
check("candidate", s, [early]);
check("reject", s, [early, b]);
check("check", { ...s, mode: "best" }, [early]);
check("budget", { ...s, mode: "best", budget: 1 }, [early]);
check("late", { ...s, mode: "best", now: 3400 }, [early]);
assert.equal(play(example("best"), [4000, 2000]).r.shop, "A");
assert.equal(play(example("best"), [4000, 1000]).r.shop, "B");
assert.equal(play(example("any"), [4000, 1000]).r.shop, "A");
console.log("Twins retry", { pairs, runs, rescued, dearer });

let bandPairs = 0;
for (const mask of [0, 1, 2, 3])
  for (const width of [1, 2, 3, 5])
    for (let m = 6; m < 11; m++)
      for (let n = 6; n < 11; n++)
        for (let x = 0; x < 6; x++)
          for (let y = 0; y < 6; y++) {
            const state = example("best"),
              fees = [x, y],
              units = [m, n];
            const oldFees = [3, 2];
            for (const i of [0, 1]) {
              state.open[i].unit = 10 - oldFees[i] + i;
              state.open[i].shipping = oldFees[i];
              state.offers[i].unit = units[i];
              state.offers[i].gap = Boolean(mask & (1 << i));
            }
            const { r, path } = play(withBands(state, fees, width), fees);
            const truth = [m + x, n + y],
              best = Math.min(...truth);
            assert.equal(r.status, best < 10 ? "candidate" : "quiet");
            if (best < 10) assert.equal(r.total, best);
            const lower = fees.map(
              (v, j) => units[j] + (v === oldFees[j] ? v : v - (v % width)),
            );
            const picks = [0, 1]
              .filter((j) => lower[j] < 10)
              .sort(
                (i, j) =>
                  lower[i] - lower[j] ||
                  Number(fees[j] === oldFees[j]) -
                    Number(fees[i] === oldFees[i]) ||
                  oldFees[i] - oldFees[j],
              );
            if (picks.length === 2 && lower[picks[1]] >= truth[picks[0]])
              picks.pop();
            assert.deepEqual(path, picks);
            bandPairs++;
          }
const fresh = withBands(example("best"), [5000, 2000], 1000);
const firstQuote = reply(fresh, 1, 2000);
fresh.now = firstQuote.received;
check("candidate", fresh, [firstQuote]);
for (const amount of [0, 1999, 3000]) {
  const wrong = structuredClone(firstQuote);
  wrong.bill.shipping = amount;
  wrong.bill.total = wrong.bill.unit + amount;
  check("reject", fresh, [wrong]);
}
for (const patch of [
  { base: 1999 },
  { base: -1 },
  { current: "recorded_fee" },
  { current: null },
  { previous: "bad" },
  { width: 0 },
  { width: 1.5 },
  { unscoped: true },
]) {
  const test = structuredClone(fresh);
  Object.assign(test.offers[1].band, patch);
  check("reject", test);
}
console.log("Endpoint and fee band pairs", bandPairs);
