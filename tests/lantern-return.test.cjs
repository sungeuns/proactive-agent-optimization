"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { replay } = require("../docs/lantern-return.js");
for (const day of [1, 2, 3, 7]) {
  test(
    "return day " +
      day +
      " compares the previous day and original enrollment independently",
    () => {
      const { daily, baseline, samples } = replay(day, "first", "ok");
      assert.deepEqual(samples, [false, ...Array(day).fill(true)]);
      assert.equal(daily.show, day === 1);
      assert.equal(baseline.show, true);
      assert.equal(baseline.total, 94200);
      const last = replay(day, "last", "ok");
      assert.deepEqual(last.samples, [...Array(day).fill(false), true]);
      assert.ok(last.daily.show && last.baseline.show);
      const withdrawn = replay(day, "removed", "ok");
      assert.deepEqual(withdrawn.samples, [
        false,
        ...Array(day - 1).fill(true),
        false,
      ]);
    },
  );
  test(
    "return day " +
      day +
      " only quotes newly eligible, permitted, unexpired offers",
    () => {
      for (const edit of ["first", "last", "removed", "existing", "absent"]) {
        for (const condition of [
          "ok",
          "shipping",
          "expired",
          "revoked",
          "unreadable",
        ]) {
          const state = replay(day, edit, condition);
          for (const mode of ["daily", "baseline"]) {
            const candidate =
              edit === "last" ||
              (edit === "first" && (day === 1 || mode === "baseline"));
            const quote = candidate && ["ok", "shipping"].includes(condition);
            assert.equal(state[mode].show, candidate && condition === "ok");
            assert.equal(
              state[mode].total,
              quote ? (condition === "shipping" ? 109200 : 94200) : null,
            );
            assert.ok(state[mode].title && state[mode].reason);
          }
        }
      }
      assert.match(replay(day, "first", "shipping").cart, /109,200원/);
      assert.match(replay(day, "first", "expired").terms, /복귀 당일/);
    },
  );
}
test("unknown input cannot produce a candidate", () => {
  for (const args of [
    [4, "first", "ok"],
    ["1", "first", "ok"],
    [1, "toString", "ok"],
    [2, "first", true],
  ])
    assert.throws(() => replay(...args), RangeError);
});
test("offline page offers only supported combinations with one initial choice", () => {
  const load = (ext) =>
    fs.readFileSync(
      path.join(__dirname, "../docs/lantern-return." + ext),
      "utf8",
    );
  const html = load("ko.html"),
    js = load("js");
  assert.match(html, /connect-src 'none'/);
  assert.doesNotMatch(
    js,
    /\b(fetch|XMLHttpRequest|localStorage|sessionStorage|sendBeacon|WebSocket|innerHTML|Notification)\b/,
  );
  const inputs = [...html.matchAll(/<input\s+([^>]+)>/g)];
  assert.equal(inputs.filter((m) => m[1].includes("checked")).length, 1);
  const values = (id) =>
    Array.from(
      html
        .split('<select id="' + id + '">')[1]
        .split("</select>")[0]
        .matchAll(/<option value="([^"]+)"/g),
      (m) => m[1],
    );
  const edits = values("edit"),
    conditions = values("condition");
  assert.deepEqual([inputs.length, edits.length, conditions.length], [4, 5, 5]);
  for (const [, attrs] of inputs)
    for (const edit of edits)
      for (const condition of conditions)
        replay(Number(attrs.match(/value="(\d+)"/)[1]), edit, condition);
});
