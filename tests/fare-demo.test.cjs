"use strict";
// Only local SSE and cart traffic. Check prices and recipients independently
// of transport timing, request size and machine speed.
const test = require("node:test");
const assert = require("node:assert/strict");
const { compare, render } = require("../tools/fare_demo.cjs");
const local = "--allow-local";
const prices = [97000, 96000, 95000, 97000, 98000];
const all = prices.map((_, i) => "A" + i);
const rows = (fee) => prices.map((p, i) => [all[i], String(p), String(p + fee)]);

test("Require explicit local permission and exactly three canonical fees before opening any port", async () => {
  for (const args of [
    [],
    ["--local"],
    ["6000", "3000", "3000"],
    [local, "1"],
    [local, "1", "2"],
    [local, "1", "2", "3", "4"],
    ...["", "00", "0.0", "-1", "3000 ", "+3", "4e3", "1000000000000", null, 3000].map((value) => [
      local,
      "0",
      value,
      "0",
    ]),
  ])
    await assert.rejects(compare(args), /--allow-local/);
  await assert.rejects(compare([local, "0", "0", "999999902000"]), /배송/);
});

test("Default falling fee unlocks four more checks at the seller; device correction alone reaches one", async () => {
  const run = await compare([local]);
  assert.deepEqual(run.fees, [6000, 3000, 3000]);
  assert.deepEqual(run.reference, rows(3000));
  const [base, device, seller, both] = run.results;
  assert.deepEqual(
    run.results.map((r) => r.mode),
    ["base", "device", "seller", "both"],
  );
  for (const r of [base, device]) {
    assert.deepEqual(r.published, rows(6000));
    assert.deepEqual(r.checks, ["A2"]);
  }
  assert.deepEqual(base.shown, []);
  assert.deepEqual(device.shown, [["A2", "101000", "98000"]]);
  for (const r of [seller, both]) {
    assert.deepEqual(r.published, rows(3000));
    assert.deepEqual(r.checks, all);
    assert.deepEqual(
      r.shown,
      rows(3000).map(([item, , total]) => [item, total, total]),
    );
  }
  const text = render(run);
  assert.match(text, /모의 단품 카트.*주문 없음/);
  assert.match(text, /에이전트 보정.*단품 확인 1개.*알림 표시 1개/);
  assert.match(text, /A2 101,000원 → 98,000원/);
  assert.match(text, /판매자 재확인.*일치 5\/5.*단품 확인 5개.*알림 표시 5개/);
});

test("A second fee change can make device correction alone outperform both checks", async () => {
  const run = await compare([local, "3000", "6000", "4000"]);
  assert.deepEqual(run.reference, rows(4000));
  const [base, device, seller, both] = run.results;
  assert.deepEqual(
    run.results.map((r) => r.checks),
    [all, all, ["A2"], ["A2"]],
  );
  assert.deepEqual(base.shown, []);
  assert.deepEqual(seller.shown, []);
  assert.deepEqual(device.shown, [
    ["A0", "100000", "101000"],
    ["A1", "99000", "100000"],
    ["A2", "98000", "99000"],
    ["A3", "100000", "101000"],
  ]);
  assert.deepEqual(both.shown, [["A2", "101000", "99000"]]);
  assert.match(render(run), /두 방법 함께.*단품 확인 1개.*알림 표시 1개/);
});

test("Zero shipping leaves all five totals unchanged on all four paths", async () => {
  const run = await compare([local, "0", "0", "0"]);
  assert.deepEqual(run.reference, rows(0));
  for (const r of run.results) {
    assert.deepEqual(r.checks, all);
    assert.deepEqual(r.shown, rows(0));
  }
});
