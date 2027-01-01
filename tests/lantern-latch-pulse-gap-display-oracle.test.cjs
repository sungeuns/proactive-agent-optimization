"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const display = require("../tools/lantern_latch_pulse_gap_display.cjs");

const minima = [1, 420, 3000];
const hard = ["revoked", "stale", "origin", "amount", "duplicate", "brief"];
const possible = ["unlinked", "gap", "open"];
const reasons = [...hard, ...possible, "miss", "hit"];
const zero = (keys) => Object.fromEntries(keys.map((key) => [key, 0]));
const cover = (arm, from, to) => ({ arm, from, to, kind: "covered" });
const show = (arm, item, rev, from, to, amount) => ({
  arm,
  item,
  rev,
  from,
  to,
  amount,
  kind: "visible",
});
const ledger = (amounts, revoked = null) => ({ values: amounts, revoked });

// A positive amount is in stock, a negative one is unavailable. Each tick
// starts a new revision, including repeated observations of the same price.
function inputs(items, records, step) {
  const files = display.headers.map((h) => [h]);
  for (const [item, { values, revoked }] of Object.entries(items)) {
    files[0].push(
      [
        item,
        100,
        values.length * step,
        revoked === null ? "" : revoked * step,
        values.length,
      ].join(","),
    );
    values.forEach((v, t) =>
      files[1].push(
        [item, t + 1, t * step, Math.abs(v), Number(v > 0)].join(","),
      ),
    );
  }
  for (const { arm, item, kind, from, to, rev, amount } of records)
    files[2].push(
      [
        arm,
        kind,
        item,
        rev,
        from * step,
        to === undefined ? "" : to * step,
        amount,
      ].join(","),
    );
  return files.map((lines) => lines.join("\n") + "\n");
}

// Literal finite clock. Each tick has a current episode ID or null. A screen
// touches its claimed episode and all IDs present while it is visible.
function world(items) {
  const owners = {},
    episodes = [];
  for (const [item, { values, revoked }] of Object.entries(items)) {
    let id = null;
    const cutoff = revoked ?? values.length;
    owners[item] = [];
    for (let t = 0; t < values.length; t++) {
      if (t >= cutoff || values[t] <= 0 || values[t] > 100) id = null;
      else if (values[t - 1] > 100) {
        id = { item, ticks: [], open: false };
        episodes.push(id);
      }
      owners[item].push(id);
      if (id) id.ticks.push(t);
    }
    if (id && revoked === null) id.open = true;
  }
  return { owners, episodes };
}

function observe(items, records, truth, arm, step, minimum) {
  const { episodes, owners } = truth;
  const covered = new Set();
  const report = {
    hits: 0,
    failed: 0,
    unknown: 0,
    accepted: 0,
    visible: 0,
    outside: 0,
    after_revoke: 0,
    flags: zero(reasons),
    primary: zero(reasons),
  };
  const state = new Map(
    episodes.map((id) => [id, { violations: new Set(), appearances: 0 }]),
  );
  for (const event of records.filter((e) => e.arm === arm)) {
    const { kind, item, from, to, rev, amount } = event;
    if (kind === "covered") {
      for (let t = from; t < to; t++) covered.add(t);
      continue;
    }
    if (kind === "accepted") {
      report.accepted++;
      continue;
    }
    const { values, revoked } = items[item];
    const onScreen = owners[item].slice(from, to);
    const touched = new Set(onScreen.filter(Boolean));
    const claimed = rev ? owners[item][rev - 1] : null;
    if (claimed) touched.add(claimed);
    const revokedDuring = revoked !== null && to > revoked;
    report.visible++;
    if (!onScreen[0]) report.outside++;
    if (revokedDuring) report.after_revoke++;
    for (const id of touched) {
      const info = state.get(id),
        errors = info.violations;
      info.appearances++;
      if (revokedDuring) errors.add("revoked");
      if (!onScreen.includes(id)) {
        errors.add(from > id.ticks.at(-1) ? "stale" : "origin");
        continue;
      }
      if (onScreen.at(-1) !== id) errors.add("stale");
      if (!rev) errors.add("unlinked");
      if (onScreen[0] !== id || (rev && (rev - 1 > from || claimed !== id)))
        errors.add("origin");
      if (onScreen[0] === id) {
        const mismatched =
          (rev && Math.abs(values[rev - 1]) !== amount) ||
          onScreen.some(
            (owner, i) => owner === id && values[from + i] !== amount,
          );
        if (mismatched) errors.add("amount");
      }
      if ((to - from) * step < minimum) errors.add("brief");
    }
  }
  const labels = episodes.map((id) => {
    const { violations: flags, appearances } = state.get(id);
    if (appearances > 1) flags.add("duplicate");
    if (id.open) flags.add("open");
    if (id.ticks.some((t) => !covered.has(t))) flags.add("gap");
    if (flags.size === 0) flags.add(appearances ? "hit" : "miss");
    const label = reasons.find((k) => flags.has(k));
    report.primary[label]++;
    for (const k of flags) report.flags[k]++;
    const outcome =
      label === "hit"
        ? "hits"
        : possible.includes(label)
          ? "unknown"
          : "failed";
    report[outcome]++;
    return outcome;
  });
  return { labels, report };
}

function verify(items, records, step, minimum) {
  const truth = world(items);
  const actual = display.compare(...inputs(items, records, step), minimum);
  const a = observe(items, records, truth, "A", step, minimum);
  const b = observe(items, records, truth, "B", step, minimum);
  const n = truth.episodes.length;
  assert.equal(actual.episodes, n);
  assert.deepEqual(actual.arms.A, a.report);
  assert.deepEqual(actual.arms.B, b.report);
  const pairs = { both: 0, only_A: 0, only_B: 0, neither: 0, unresolved: 0 };
  let low = 0,
    high = 0;
  for (let i = 0; i < n; i++) {
    const x = a.labels[i],
      y = b.labels[i];
    low += Number(y === "hits") - Number(x !== "failed");
    high += Number(y !== "failed") - Number(x === "hits");
    if (x === "unknown" || y === "unknown") pairs.unresolved++;
    else if (x === y) pairs[x === "hits" ? "both" : "neither"]++;
    else pairs[x === "hits" ? "only_A" : "only_B"]++;
  }
  assert.deepEqual(actual.pairs, pairs);
  assert.deepEqual(actual.B_minus_A_count_bounds, n ? [low, high] : null);
  assert.deepEqual(
    actual.B_minus_A_pp,
    n ? [(low * 100) / n, (high * 100) / n] : null,
  );
  return actual;
}

test("explicit withdrawal at observation stop closes an otherwise open event", () => {
  for (const min of minima) {
    const rows = [cover("A", 0, 4), show("A", "P", 2, 1, 4, 90)];
    const data = [110, 90, 90, 90];
    assert.equal(verify({ P: ledger(data) }, rows, min, min).arms.A.unknown, 1);
    assert.equal(verify({ P: ledger(data, 4) }, rows, min, min).arms.A.hits, 1);
  }
});

test("an older revision in the same episode must support the displayed total", () => {
  const items = { P: ledger([110, 100, 90, 90, 110]) };
  const rows = [
    cover("A", 1, 4),
    cover("B", 1, 4),
    show("A", "P", 2, 3, 4, 90),
    show("B", "P", 3, 3, 4, 90),
  ];
  const { arms } = verify(items, rows, 420, 420);
  assert.equal(arms.A.primary.amount, 1);
  assert.equal(arms.B.hits, 1);
});

test("an old display across two identical returns cannot earn credit twice", () => {
  const items = { P: ledger([101, 99, 101, 99, 101, 99, 101]) };
  for (const min of minima) {
    const data = verify(
      items,
      [
        cover("A", 0, 7),
        show("A", "P", 2, 1, 6, 99),
        cover("B", 5, 7),
        cover("B", 2, 5),
        cover("B", 0, 2),
        show("B", "P", 2, 1, 2, 99),
        show("B", "P", 4, 3, 4, 99),
        show("B", "P", 6, 5, 6, 99),
      ],
      min,
      min,
    );
    assert.equal(data.arms.A.failed, 3);
    assert.equal(data.arms.B.hits, 3);
  }
});

test("exhaustive four-tick stock and price paths, partial coverage and revocation", () => {
  const possiblePrices = [-110, -99, 110, 100, 99];
  for (let path = 0; path < 5 ** 4; path++) {
    const values = [0, 1, 2, 3].map(
      (i) => possiblePrices[Math.floor(path / 5 ** i) % 5],
    );
    for (const revoked of [null, 0, 2, 3, 4]) {
      verify(
        { X: ledger(values, revoked) },
        [
          cover("A", 1, 3),
          cover("A", 3, 4),
          show("A", "X", 2, 1, 2, Math.abs(values[1])),
          show("A", "X", 4, 3, 4, Math.abs(values[3])),
          cover("B", 2, 4),
          show("B", "X", null, 1, 3, Math.abs(values[1])),
        ],
        420,
        420,
      );
    }
  }
});

test("generated interleaved items, shuffled coverage and independent paired bounds", () => {
  let seed = 202503;
  function pick(n) {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return Math.floor((seed * n) / 4294967296);
  }
  for (let i = 0; i < 500; i++) {
    const items = {},
      events = [],
      ticks = 5 + pick(7);
    const step = [1, 419, 420, 1000, 2999, 3000][pick(6)];
    for (const key of ["FIRST", "S2"]) {
      const values = Array.from(
        { length: ticks },
        () => [101, 99, 100, 103, -100, 97][pick(6)],
      );
      items[key] = ledger(values, pick(2) ? null : pick(ticks + 1));
    }
    for (const arm of ["A", "B"]) {
      if (pick(2)) events.push(cover(arm, 0, ticks));
      for (let j = 0; j < 12; j++) {
        const from = pick(ticks),
          to = from + 1 + pick(ticks - from),
          sku = pick(2) ? "FIRST" : "S2";
        const revision = [null, from + 1, pick(ticks) + 1][pick(3)];
        if (j < 3) events.push(cover(arm, from, to));
        else if (j === 3)
          events.push({
            arm,
            kind: "accepted",
            item: sku,
            rev: revision,
            from,
          });
        else
          events.push(
            show(
              arm,
              sku,
              revision,
              from,
              to,
              pick(2) ? 99 : Math.abs(items[sku].values[from]),
            ),
          );
      }
    }
    for (const min of minima) {
      try {
        verify(items, events, step, min);
      } catch (e) {
        e.message += "\n" + JSON.stringify({ i, items, events, step, min });
        throw e;
      }
    }
  }
});

test("last revision exactly at horizon can certify an end but never a new start", () => {
  const [wh, ph, sh] = display.headers;
  for (const ms of minima) {
    const end = ms + 1;
    const w = wh + "\nITEM,100," + end + ",,3\n";
    const base = ph + "\nITEM,1,0,101,1\n";
    const log =
      sh + "\nA,covered,,,1," + end + ",\nA,visible,ITEM,2,1," + end + ",100\n";
    const before = base + "ITEM,2,1,100,1\nITEM,3," + end + ",";
    for (const final of ["101,1", "100,0"]) {
      const result = display.compare(w, before + final, log, ms);
      assert.equal(result.episodes, 1);
      assert.equal(result.arms.A.hits, 1);
      assert.equal(result.arms.B.unknown, 1);
      assert.deepEqual(result.B_minus_A_count_bounds, [-1, 0]);
    }
    for (const final of ["100,1", "99,1"]) {
      const result = display.compare(w, before + final, log, ms);
      assert.equal(result.arms.A.flags.open, 1);
      assert.equal(result.arms.A.unknown, 1);
    }
    const dropAtHorizon = base + "ITEM,2,1,105,1\nITEM,3," + end + ",100,1";
    const none = display.compare(w, dropAtHorizon, log, ms);
    assert.equal(none.episodes, 0);
    assert.equal(none.arms.A.outside, 1);
    assert.equal(none.B_minus_A_pp, null);
  }
});

test("one missing tick before or after the exposure blocks proof, never erases a known error", () => {
  const items = { X: ledger([101, 100, 100, 100, 100, 100, 101]) };
  for (const min of minima) {
    for (let t = 0; t < 7; t++) {
      const events = [
        show("A", "X", 2, 3, 4, 100),
        show("B", "X", 2, 3, 4, 99),
      ];
      for (const key of ["A", "B"]) {
        if (t > 0) events.push(cover(key, 0, t));
        if (t < 6) events.push(cover(key, t + 1, 7));
      }
      const result = verify(items, events, min, min);
      const gap = Number(t > 0 && t < 6);
      assert.equal(result.arms.A.unknown, gap);
      assert.equal(result.arms.A.hits, 1 - gap);
      assert.equal(result.arms.B.failed, 1);
      assert.deepEqual(result.B_minus_A_count_bounds, [-1, gap - 1]);
    }
  }
});

test("future and unknown revisions, duplicates, repeated stock and exact duration", () => {
  const items = { X: ledger([101, 100, 100, 100, 101]) };
  for (const min of minima) {
    const data = verify(
      items,
      [
        cover("A", 0, 5),
        cover("B", 0, 5),
        show("A", "X", 4, 2, 3, 100),
        show("B", "X", null, 2, 3, 100),
      ],
      min,
      min,
    );
    assert.equal(data.arms.A.primary.origin, 1);
    assert.equal(data.arms.B.primary.unlinked, 1);
    const duplicate = verify(
      items,
      [
        show("A", "X", 2, 1, 2, 100),
        show("A", "X", 2, 2, 3, 100),
        cover("B", 0, 5),
        show("B", "X", 2, 1, 4, 100),
      ],
      min,
      min,
    );
    assert.equal(duplicate.arms.A.failed, 1);
    assert.equal(duplicate.arms.B.hits, 1);
    if (min > 1) {
      const brief = verify(items, [show("A", "X", 2, 1, 2, 100)], min - 1, min);
      assert.equal(brief.arms.A.primary.brief, 1);
    }
  }
});

test("invalid revision order, mismatched count and impossible coverage fail closed", () => {
  const files = inputs(
    { X: ledger([110, 100, 101]) },
    [cover("A", 0, 3), show("A", "X", 2, 1, 2, 100)],
    1,
  );
  const [watch, price, screen] = files;
  for (const broken of [
    [watch.replace(",,3", ",,4"), price, screen],
    [watch, price.replace("X,2,1", "X,2,0"), screen],
    [watch, price.replace("X,3,2", "X,4,2"), screen],
    [watch, price.replace("X,3,2", "X,3,4"), screen],
    [watch, price, screen.replace("X,2,1", "X,4,1")],
    [watch, price, screen.replace(",,,0,3", ",,,0,4")],
    [watch, price, screen.replace("X,2,1,2", "X,2,3,4")],
    [watch, price, screen.replace("X,2,1,2", "X,2,2,2")],
  ])
    assert.throws(() => display.compare(...broken), /hold/);
  for (const ms of [0, 2, 419, 421, 2999, 3001, "420", null, false])
    assert.throws(() => display.compare(...files, ms), /hold/);
});
