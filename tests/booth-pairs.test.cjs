"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { audit } = require("../tools/booth_pairs.cjs");
const [head, good, one, both, two, cancel, three] = require("node:fs")
  .readFileSync(require.resolve("../examples/booth/cart.csv"), "utf8")
  .trim()
  .split("\n");
test("changed split with unchanged total, and hidden discount", () => {
  const source = [head, good, one, both, two, cancel, three].join("\r\n");
  assert.deepEqual(audit("\uFEFF" + source + "\r\n"), [
    {
      mode: "single",
      groups: 3,
      matched: 1,
      missing: 0,
      wrong: 1,
      split: 1,
      first: 4,
    },
  ]);
});
test("same SKU in a different region or revision does not form a control", () => {
  for (const sample of [one.replace("A.63122", "A.04524"), two, three]) {
    assert.equal(audit([head, good, sample].join("\n"))[0].missing, 2);
  }
});
test("each compared route needs all SKU pairs; order is irrelevant", () => {
  const rows = audit(
    [head, one, good, one.replace("single", "read"), both, two].join("\n"),
  );
  assert.deepEqual(
    rows.map((r) => [r.mode, r.matched, r.missing, r.wrong]),
    [
      ["read", 1, 1, 0],
      ["single", 1, 0, 1],
    ],
  );
});
test("reject duplicate controls, missing columns or invalid totals without echoing input", () => {
  for (const sample of [
    head + ",private",
    one.replace("X03", "=NO_ECHO"),
    one + ",NO_ECHO",
    one.replace("9944", "9943"),
    one.replace("241", "2.41"),
    one.replace("241", "-1"),
    one.replace(",1,", ",00,"),
    good,
    one,
  ]) {
    assert.throws(
      () => audit([head, good, one, sample].join("\n")),
      (e) => !e.message.includes("NO_ECHO"),
    );
  }
});
