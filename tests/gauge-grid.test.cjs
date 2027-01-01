"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { publish, enroll } = require("../tools/gauge_caps.cjs");
const { frames } = require("../examples/gauge/woocommerce.json");

const focus = [9999, 10000, 10001];
const uniform = [
  9943, 9949, 9955, 9962, 9968, 9974, 9981, 9987, 9993, 9999, 10006, 10012, 10018, 10025, 10031,
  10037,
];
const items = Array.from({ length: 48 }, (_, i) => "X" + String(i).padStart(2, "0"));

// Create the entire broadcast before any grant exists. The merchant sees
// only its own API totals and fixed policy, never a receiver's private budget.
function broadcasts(zone, caps) {
  const scope = [zone === 1 ? "A" : "B", "sale", "region"];
  const policy = { scope, caps, approved: true, allowInference: true };
  const scenarios = frames.slice(2, 14);
  if (zone === 3) scenarios.reverse();
  const issues = scenarios.map((frame, i) => {
    const rev = i + 1;
    const at = rev * 100;
    const rows = items.map((item, j) => [item, frame[zone][j][0]]);
    const text = publish(policy, { rev, at, end: at + 100, rows });
    const labels = rows.map(([item, total]) => [item, caps.filter((c) => c < total).length]);
    assert.deepEqual(JSON.parse(text), ["gauge-krw-1", scope, caps, rev, at, at + 100, labels]);
    return { text, head: rev, now: at + 1 };
  });
  return { zone, scope, issues };
}

function replay(caps) {
  assert.equal(frames.length, 14);
  assert.ok(frames.every((frame) => frame.length === 4 && frame.every((z) => z.length === 48)));
  const shops = [broadcasts(1, caps), broadcasts(3, caps)];
  const counts = {
    registered: 0,
    eligible: 0,
    checks: 0,
    first: 0,
    later: 0,
    center: 0,
    centerFirst: 0,
  };
  for (const { zone, scope, issues } of shops) {
    for (const [i, item] of items.entries()) {
      // Reconstruct the cart chronology independently of the broadcasts.
      const totals = Array.from(
        { length: 12 },
        (_, t) => frames[zone === 1 ? t + 2 : 13 - t][zone][i][0],
      );
      for (let budget = 9940; budget <= 10040; budget++) {
        if (frames[0][zone][i][0] <= budget) continue;
        counts.registered++;
        const id = "watch-" + counts.registered;
        const current = {
          scope,
          caps,
          item,
          id,
          budget,
          approved: true,
          from: 1,
          until: 1400,
        };
        const reserve = enroll(current);
        const first = totals.findIndex((total) => total <= budget);
        const expected = totals.findIndex((total) => caps.some((c) => total <= c && c <= budget));
        if (first !== -1) counts.eligible++;
        if (focus.includes(budget)) counts.center++;
        // Keep delivering after the first confirmation to check one-use behavior.
        for (const [t, event] of issues.entries()) {
          const request = { current, ...event };
          const confirm = reserve(request);
          assert.equal(confirm !== null, t === expected);
          if (confirm === null) continue;
          counts.checks++;
          assert.ok(first >= 0 && t >= first);
          assert.equal(reserve(request), null);
          const { head, now } = event;
          // A local replay of the recorded cart, without a new store request.
          const total = totals[t];
          assert.ok(total <= budget);
          const cart = {
            scope,
            item,
            rev: head,
            total,
            available: true,
            checked: now + 1,
          };
          const receipt = { current, head, cart, now: now + 2 };
          assert.equal(confirm(receipt), total);
          assert.equal(confirm(receipt), null);
          if (t === first) {
            counts.first++;
            if (focus.includes(budget)) counts.centerFirst++;
          } else counts.later++;
        }
      }
    }
  }
  return counts;
}

for (const [caps, first, later, centerFirst] of [
  [focus, 1455, 937, 286],
  [uniform, 5112, 342, 278],
]) {
  test(`${caps.length} public caps across 101 private budgets and two store sequences`, () => {
    assert.deepEqual(replay(caps), {
      registered: 8056,
      eligible: 5704,
      checks: first + later,
      first,
      later,
      center: 286,
      centerFirst,
    });
  });
}
