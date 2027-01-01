"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {
  catalog,
  price,
  move,
  toggle,
  simulate,
  exportDemo,
} = require("../docs/lantern-blend.js");
const trial = (overrides = {}) =>
  simulate({
    order: catalog,
    beforeCount: 20,
    afterCount: 20,
    beforeLimit: 2,
    afterLimit: 0,
    budget: 297700,
    event: "first",
    approved: true,
    ...overrides,
  });

test("the last of 380 ordered pairs is the unique affordable choice at 297,700 won", () => {
  assert.equal(price(51), 104200);
  assert.equal(price(70), 106100);
  const r = trial();
  assert.equal(r.first, null);
  assert.deepEqual(r.last, {
    main: 51,
    extra: 52,
    rank: 380,
    priceBefore: 312700,
    discount: 15000,
    total: 297700,
  });
  assert.equal(r.brief.status, "uncertain");
  assert.deepEqual([r.brief.carts, r.brief.http], [0, 3]);
  assert.deepEqual(r.html.shown, r.last);
  assert.deepEqual(r.json, r.html);
  assert.deepEqual(
    [r.pairs, r.skuHttp, r.groupHttp, r.html.http],
    [380, 63, 6, 6],
  );
  assert.equal(trial({ budget: 297699 }).last, null);
  assert.equal(trial({ order: catalog.filter((id) => id !== 52) }).last, null);
  assert.equal(trial({ order: catalog.filter((id) => id !== 51) }).last, null);
});
test("equal total, better combination from rank 380 to 6, never a first qualification", () => {
  const r = trial({ budget: 302700, event: "better" });
  assert.deepEqual(
    [r.first.rank, r.first.total, r.last.rank, r.last.total],
    [380, 302700, 6, 302700],
  );
  assert.deepEqual([r.html.shown.main, r.html.shown.extra], [70, 64]);
  assert.equal(r.brief.status, "uncertain");
  assert.equal(trial({ budget: 302700 }).html.status, "already");
  assert.equal(trial({ event: "better" }).html.status, "baseline");
  assert.equal(
    trial({ event: "better", budget: 310000 }).html.status,
    "unchanged",
  );
});
test("only the actually published target set can count, and an over-budget cart is not retried", () => {
  assert.equal(trial({ afterCount: 1 }).last, null);
  const shown = trial({ beforeCount: 1, afterCount: 2 });
  assert.equal(shown.brief.status, "shown");
  assert.equal(shown.html.shown.rank, 380);
  const over = trial({ beforeCount: 1, afterLimit: 2, budget: 302700 });
  assert.equal(over.brief.status, "over");
  assert.equal(over.brief.checked.rank, 6);
  assert.deepEqual(
    [over.brief.carts, over.brief.http, over.brief.shown],
    [1, 5, null],
  );
  assert.equal(over.html.shown.rank, 380);
  const gain = trial({ event: "better", beforeCount: 2, budget: 310000 });
  assert.equal(gain.brief.shown.rank, 1);
  assert.deepEqual(gain.brief, gain.json);
});
test("priority is assigned to the two-unit product first, even if a less preferred pair is cheaper", () => {
  const order = move(move(catalog, 51, 1), 52, 2);
  assert.deepEqual(order.slice(0, 3), [51, 52, 70]);
  assert.equal(trial({ order }).last.rank, 1);
  const preferred = trial({ order: [70, 51, 52], budget: 302000 }).last;
  assert.deepEqual(
    [preferred.main, preferred.extra, preferred.rank],
    [70, 51, 1],
  );
  const small = toggle([70, 51, 52], 70);
  assert.deepEqual(toggle(small, 70), [51, 52, 70]);
  const r = trial({ order: small });
  assert.deepEqual([r.pairs, r.skuHttp, r.groupHttp], [2, 9, 6]);
  assert.throws(() => toggle(small, 51), RangeError);
  assert.throws(() => move(catalog, 51, 21), RangeError);
  assert.throws(() => toggle(catalog, 71), RangeError);
});
test("revoking the hypothetical grant yields no reads, verification or delivery", () => {
  for (const event of ["first", "better"]) {
    const r = trial({
      event,
      approved: false,
      budget: event === "first" ? 297700 : 302700,
    });
    assert.ok(r.last);
    for (const method of ["html", "json", "brief"])
      assert.deepEqual(r[method], {
        status: "revoked",
        carts: 0,
        http: 0,
        shown: null,
        checked: null,
      });
  }
});
test("rank and qualification agree with an independent pair table under 9,216 changes", () => {
  const orders = [
    catalog,
    [...catalog].reverse(),
    [62, 56, 69, 52, 51, 53],
    [51, 70],
  ];
  let cases = 0;
  for (const order of orders) {
    const pairs = order.flatMap((a) =>
      order.filter((b) => a !== b).map((b) => [a, b]),
    );
    const truth = (n, limit, budget) => {
      const index = pairs.findIndex(
        ([a, b]) =>
          Math.max(a, b) <= 50 + n &&
          312600 + (2 * a + b - 153) * 100 - (limit === 2 ? 10000 : 15000) <=
            budget,
      );
      return index < 0 ? null : index + 1;
    };
    for (const beforeCount of [1, 2, 3, 10, 19, 20])
      for (const afterCount of [1, 2, 3, 10, 19, 20])
        for (const beforeLimit of [0, 2])
          for (const afterLimit of [0, 2])
            for (const budget of [
              297699, 297700, 298000, 301200, 302700, 303200, 308200, 330000,
            ])
              for (const event of ["first", "better"]) {
                const r = trial({
                  order,
                  beforeCount,
                  afterCount,
                  beforeLimit,
                  afterLimit,
                  budget,
                  event,
                });
                const original = truth(beforeCount, beforeLimit, budget),
                  latest = truth(afterCount, afterLimit, budget);
                const expected =
                  event === "first"
                    ? original === null
                    : original !== null && latest < original;
                assert.equal(r.first?.rank ?? null, original);
                assert.equal(r.last?.rank ?? null, latest);
                assert.equal(
                  r.html.shown?.rank ?? null,
                  expected ? latest : null,
                );
                assert.deepEqual(r.json, r.html);
                if (r.brief.shown)
                  assert.deepEqual(r.brief.shown, r.html.shown);
                assert.ok(r.brief.carts <= 1 && r.html.carts <= 1);
                cases++;
              }
  }
  assert.equal(cases, 9216);
});
test("invalid quantity limits, participants, rank lists and budgets are rejected", () => {
  for (const options of [
    { beforeCount: 0 },
    { afterCount: 21 },
    { beforeLimit: 1 },
    { afterLimit: "0" },
    { event: "any" },
    { budget: "100" },
    { budget: 1.5 },
    { budget: 0 },
    { budget: 1e9 },
    { approved: null },
    { order: [51] },
    { order: [70, 70] },
    { order: [51, 72] },
    { order: [51, "52"] },
  ])
    assert.throws(() => trial(options), RangeError);
});
test("the export holds only the six fields needed by the local Python checker", () => {
  const input = {
    order: catalog.slice(),
    beforeCount: 20,
    beforeLimit: 2,
    afterCount: 20,
    afterLimit: 0,
    budget: 297700,
    event: "first",
    approved: true,
    unrelated: "discard",
  };
  const draft = exportDemo(input);
  assert.deepEqual(JSON.parse(JSON.stringify(draft)), {
    type: "offerwatch.blend.demo/1",
    order: Array.from({ length: 20 }, (_, i) => 70 - i),
    budget: 297700,
    event: "first",
    before: { count: 20, limit: 2 },
    after: { count: 20, limit: 0 },
  });
  input.order.reverse();
  assert.deepEqual(draft.order, catalog);
  input.order = move(toggle(input.order, 51), 70, 1);
  const next = exportDemo({
    ...input,
    event: "better",
    budget: 302700,
    beforeCount: 2,
    afterCount: 19,
    beforeLimit: 0,
    afterLimit: 2,
  });
  assert.deepEqual(next, {
    type: draft.type,
    order: [70, ...Array.from({ length: 18 }, (_, i) => 52 + i)],
    budget: 302700,
    event: "better",
    before: { count: 2, limit: 0 },
    after: { count: 19, limit: 2 },
  });
});
test("withdrawal and invalid inputs block export even if a previous grant succeeded", () => {
  const initial = {
    order: catalog,
    beforeCount: 20,
    beforeLimit: 2,
    afterCount: 20,
    afterLimit: 0,
    budget: 297700,
    event: "first",
    approved: true,
  };
  assert.ok(exportDemo(initial));
  for (const invalid of [
    { approved: false },
    { approved: 1 },
    { budget: null },
    { budget: "297700" },
    { budget: 0 },
    { budget: 1e9 },
    { order: [51, 51] },
    { order: [51, 72] },
    { event: "any" },
    { beforeCount: 0 },
    { afterLimit: 3 },
  ]) {
    assert.throws(() => exportDemo({ ...initial, ...invalid }), RangeError);
  }
});
test("the offline calculator only links its predecessors and never requests, transmits or stores personal data", () => {
  const read = (ext) =>
    fs.readFileSync(
      path.join(__dirname, "../docs/lantern-blend." + ext),
      "utf8",
    );
  const page = read("ko.html");
  assert.match(
    page,
    /python3 -I -B tools\/lantern_blend_demo\.py &lt; blend-demo\.json/,
  );
  assert.match(read("js"), /URL\.revokeObjectURL/);
  assert.match(page, /connect-src 'none'/);
  assert.deepEqual(
    [...page.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-blend.js", "lantern-duet.ko.html", "lantern-turn.ko.html"],
  );
  assert.doesNotMatch(
    read("js"),
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|WebSocket|sendBeacon)\b/,
  );
  for (const id of [
    "preset",
    "event",
    "budget",
    "before-count",
    "after-count",
    "before-limit",
    "after-limit",
    "reset",
    "approve",
    "export",
    "export-status",
    "revoke",
    "brief",
    "html",
    "json",
    "pairs",
    "sku-http",
    "group-http",
  ])
    assert.equal(page.split('id="' + id + '"').length, 2);
});
