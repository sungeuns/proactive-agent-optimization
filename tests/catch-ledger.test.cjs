"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { spawnSync } = require("node:child_process"),
  fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const e = require("../tools/catch-ledger.js"),
  cli = require("../tools/offerwatch_catch_ledger.cjs");
const { cells } = require("../results/measured/catch-ledger-words.json");
const measured = require("../results/measured/catch-ledger.json").results;
const text = cli.sample();
const close = (a, b) =>
  assert.ok(Number.isFinite(a) && Math.abs(a - b) < 1e-6, a + " != " + b);
test("two independent implementations, 150 paired rankings including sharp bounds", () => {
  for (const [group, rows] of Object.entries(measured)) {
    const buckets = e.groups(
      Object.entries(cells)
        .filter(([k]) => group === "all" || k.split("_").includes(group))
        .flatMap(([, v]) => v),
    );
    for (const [b, expected] of Object.entries(rows)) {
      const budget = Number(b);
      for (const label of ["unknown", "id", "drop", "joint", "disputed"]) {
        const ref = expected[label];
        for (const [base, test] of [
          ["terms", "blend"],
          ["words", "full"],
        ]) {
          const { out: v } = e.audit(buckets, { base, test, budget, label });
          assert.equal(v.items, expected.items);
          assert.equal(v.checks, expected.checks);
          assert.equal(v.unknown, ref.unknown);
          assert.equal(v.yes, ref.yes);
          for (const name of e.signals)
            close(v.arms[name].min, ref.scores[name]);
          close(v.min, ref[base].range[0]);
          close(v.max, ref[base].range[1]);
          close(v.uncertain, v.max - v.min);
          assert.deepEqual(
            [v.half, v.ninety, v.needed],
            ref[base].review,
            [group, b, label, base].join(" "),
          );
        }
      }
      for (const target of [10, 100]) {
        const { out: v } = e.audit(buckets, {
          base: "words",
          test: "full",
          budget,
          label: "unknown",
          target,
        });
        const expectedBounds = expected.ceilings[target];
        close(v.baseLimit, expectedBounds.baseLimit);
        if (expectedBounds.maxRatio === null) assert.equal(v.maxRatio, null);
        else close(v.maxRatio, expectedBounds.maxRatio);
      }
    }
  }
});
test("enumerating every missing label yields the predicted interval", () => {
  const data = e.parse(text);
  for (const target of [1, 10, 100])
    for (const base of e.signals)
      for (const test of e.signals) {
        const opts = { target, base, test };
        const bounds = e.audit(data, opts);
        const values = [];
        for (const one of [0, 1])
          for (const two of [0, 1]) {
            const filled = structuredClone(data);
            filled[0].rows[0].run = one;
            filled[0].rows[1].run = two;
            const out = e.audit(filled, opts).out;
            const control = out.arms[base].min,
              extra = out.arms[test].min;
            values.push(extra - target * control);
            if (extra >= target * control)
              assert.ok(control <= bounds.out.baseLimit + 1e-9);
          }
        close(bounds.out.min, Math.min(...values));
        close(bounds.out.max, Math.max(...values));
        const { review, out } = bounds;
        assert.equal(review.length, out.needed);
        assert.equal(review.length + out.shared, 2);
        if (review.length) {
          const filled = structuredClone(data);
          filled[0].rows[review[0].line - 2].run = 0;
          const changed = e.audit(filled, opts).out;
          close(changed.uncertain, out.uncertain - Math.abs(review[0].delta));
        }
      }
});
test("unknown savings do not leak into the ranking or interval when a tie cancels", () => {
  const params = { label: "total", base: "words", test: "full" };
  const { out, review } = e.audit(e.parse(text), params);
  assert.equal(out.min, -1);
  assert.equal(out.max, -1);
  assert.equal(out.unknown, 1);
  assert.deepEqual(review, []);
  assert.equal(e.shortlist(text, "words", 1)[0].check[0], "second");
  assert.equal(e.shortlist(text, "full", 1)[0].check[0], "first");
  const stripped = text
    .trim()
    .split("\n")
    .map((row, i) =>
      i ? row.split(",").slice(0, 11).concat(["?", "?", "?"]).join(",") : row,
    )
    .join("\n");
  for (const rule of e.signals)
    assert.deepEqual(
      e.shortlist(stripped, rule, 5),
      e.shortlist(text, rule, 5),
    );
});
test("the proposed code signal can lose even when it changes", () => {
  const d = e.parse(text);
  d[0].rows[0].run = 0;
  d[0].rows[1].run = 1;
  assert.ok(e.audit(d, { base: "words", test: "full" }).out.max < 0);
  assert.equal(e.audit(d, { budget: 25 }).out.min, 0);
});
test("unavailable baseline after selection and exact ratio boundaries", () => {
  const d = e.groups([
    [
      1,
      [
        [0, 9],
        [16, 1],
      ],
    ],
  ]);
  const { out: v } = e.audit(d, { label: "id", target: 10 });
  assert.equal(v.min, 0);
  assert.equal(v.maxRatio, 10);
  close(v.baseLimit, 0.1);
  assert.equal(e.audit(d, { label: "id", target: 100 }).out.baseLimit, 0);
  assert.equal(
    e.audit(
      e.groups([
        [
          1,
          [
            [16, 1],
            [8, 1],
          ],
        ],
      ]),
      { label: "id" },
    ).out.maxRatio,
    null,
  );
});
test("reject partial files, duplicates, invalid comparisons and unsafe cell values", () => {
  const lines = text.split("\n");
  for (const data of [
    lines[0],
    text + "\n",
    text + lines[1],
    text.replace("first", "=SUM"),
    text.replace("first", "+value"),
    text.replace("first", "hello,world"),
    text.replace("98000", "-2"),
    text.replace("98000", "9e3"),
    text.replace("98000", "9000000000000000"),
    text.replace("2026-12-01", "2026-02-30"),
    text.replace("2026-12-31", "2026-12-01"),
    text.replace("0,?,", "0,yes,"),
    text.replace("2026-12-01,2026-12-01", "2026-12-30,2026-12-01"),
    text.replace("second", "foo\rbar"),
  ])
    assert.throws(() => e.parse(data));
  assert.deepEqual(
    e.parse("\ufeff" + text.replaceAll("\n", "\r\n")),
    e.parse(text),
  );
  for (const opts of [
    { test: "__proto__" },
    { budget: 0 },
    { target: 0 },
    { label: "foo" },
  ])
    assert.throws(() => e.audit(e.parse(text), opts));
});
test("offline command line emits only requested output and fails without echoing private data", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ow-local-"));
  try {
    const file = path.join(dir, "example.csv"),
      run = (...args) =>
        spawnSync(
          process.execPath,
          [require.resolve("../tools/offerwatch_catch_ledger.cjs"), ...args],
          { encoding: "utf8", cwd: dir },
        );
    fs.writeFileSync(file, run("sample").stdout);
    assert.equal(JSON.parse(run("audit", file).stdout).needed, 2);
    assert.equal(run("review", file).stdout.trim().split("\n").length, 3);
    assert.equal(
      JSON.parse(run("queue", file, "full", "1").stdout)[0].check[0],
      "first",
    );
    fs.writeFileSync(file, text.replace("first", "=PRIVATE"));
    const failed = run("audit", file);
    assert.equal(failed.status, 2);
    assert.equal(failed.stdout, "");
    assert.ok(!failed.stderr.includes("PRIVATE"));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
