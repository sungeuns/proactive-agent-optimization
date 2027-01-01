"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const file = path.join(
  root,
  "tools/lantern_latch_pulse_gap_window_overlap_run.js",
);
const { parse, evaluate } = require(file);
const header = "hour,sku,total\n";
const sample = "0,A,90\n1,A,100\n2,A,101\n3,A,99";
const cap = 100;

test("standalone script and Node export work without browser APIs", () => {
  const space = {};
  vm.runInNewContext(fs.readFileSync(file, "utf8"), space);
  const api = space.OfferWatchRun;
  assert.ok(Object.isFrozen(api));
  const row = api.parse(header + sample).prices.get("A");
  assert.deepEqual(Array.from(row), [90, 100, 101, 99]);
  assert.deepEqual(
    JSON.parse(JSON.stringify(api.evaluate(row, cap, 2))),
    evaluate([90, 100, 101, 99], cap, 2),
  );
});

test("hour and SKU order, blanks, BOM, CRLF, maximum amount and safe map keys", () => {
  const input =
    header +
    "1,constructor,\n3,BOOK,999999999999\n0,BOOK,1\n2,3.b_C-d,102\n1,BOOK,\n3,constructor,50";
  for (const csv of [
    input,
    input + "\n",
    "\uFEFF" + input.replaceAll("\n", "\r\n") + "\r\n",
  ]) {
    const data = parse(csv);
    assert.equal(data.hours, 4);
    assert.deepEqual(data.skus, ["3.b_C-d", "BOOK", "constructor"]);
    assert.deepEqual(data.prices.get("BOOK"), [1, null, null, 999999999999]);
    assert.deepEqual(data.prices.get("constructor"), [null, null, null, 50]);
    assert.deepEqual(data.prices.get("3.b_C-d"), [null, null, 102, null]);
  }
});

test("incomplete or shifted clocks, duplicate pairs and ambiguous case fail closed", () => {
  for (const extra of [
    "",
    "0,A,1\n1,A,2\n2,A,3",
    "1,A,1\n2,A,2\n3,A,3\n4,A,4",
    "0,A,1\n2,A,1\n3,A,1\n4,A,1",
    "0,B,\n0,B,\n" + sample,
    "2,A,101\n" + sample,
    "0,B,\n0,B,2\n" + sample,
    "0,b,2\n2,B,4\n" + sample,
    "168,A,3\n" + sample,
  ])
    assert.throws(() => parse(header + extra), /hold/);
  const all = Array.from({ length: 168 }, (_, i) => i + ",A,").join("\n");
  assert.equal(parse(header + all).hours, 168);
  assert.throws(() => parse(header + all + "\n168,A,1"), /hold/);
});

test("no spreadsheets, coercion, bare CR, whitespace, control characters or formulas", () => {
  for (const csv of [
    null,
    3,
    {},
    "Hour,sku,total\n" + sample,
    header + header + sample,
    "\uFEFF\uFEFF" + header + sample,
    header + sample + "\n\n",
    header + sample + "\r",
    header + sample.replaceAll("\n", "\r"),
    header + sample + "\u2028",
    ...[
      " 1",
      "01",
      "1 ",
      "+1",
      "-1",
      "0",
      "1.0",
      "1e2",
      "'99",
      "=2+2",
      "1000000000000",
      "1,000",
      "즉시",
      "﹣1",
      "\t2",
      "2\0",
    ].map((v) => header + sample + "\n1,B," + v),
    ...[
      "",
      "-X",
      "+X",
      "@NOW",
      "=2",
      "'A",
      "공백",
      "<b>",
      "A/2",
      "A ",
      '"A"',
      "A".repeat(51),
    ].map((v) => header + sample + "\n1," + v + ",1"),
    ...["", "-0", "00", "1.0", " 2", "1e0", "=2"].map(
      (v) => header + sample + "\n" + v + ",B,1",
    ),
  ])
    assert.throws(() => parse(csv), /hold/);
  const rows = Array.from(
    { length: 2000 },
    (_, i) => (i % 4) + ",S" + i + ",1",
  ).join("\n");
  assert.equal(parse(header + rows).skus.length, 2000);
  assert.throws(() => parse(header + rows + "\n3,S2000,1"), /hold/);
});

test("8 MiB limit counts UTF-8 bytes including an optional leading BOM", () => {
  const names = Array.from(
    { length: 1997 },
    (_, n) => "S" + String(n).padStart(49, "0"),
  );
  const limit = 8 * 1024 * 1024;
  const lines = ["\uFEFF" + header];
  let count = Buffer.byteLength(lines[0]);
  for (let hour = 0; count < limit; hour++) {
    for (const sku of names) {
      const line = hour + "," + sku + ",999999999999\n";
      if (count + line.length + 64 > limit) {
        // Reserve three more SKUs to fill the final 64–130 bytes.
        const third = Math.floor((limit - count) / 3);
        lines.push("0," + "X".repeat(third - 5) + ",1\n");
        lines.push("0," + "Y".repeat(third - 5) + ",1\n");
        lines.push("0," + "Z".repeat(limit - count - third * 2 - 4) + ",1");
        count = limit;
        break;
      }
      lines.push(line);
      count += line.length;
    }
  }
  const csv = lines.join("");
  assert.equal(Buffer.byteLength(csv), limit);
  assert.ok(parse(csv).hours >= 4);
  assert.throws(() => parse(csv + "\n"), /hold/);
});

test("invalid timelines, budgets and delays never coerce to numbers", () => {
  const good = [100, 110, 90, 100];
  for (const bad of [0, NaN, -1, -0, 1.1, 1e12, true, "100", undefined]) {
    assert.throws(() => evaluate(good, bad, 1), /hold/);
    assert.throws(() => evaluate([...good, bad], 100, 1), /hold/);
  }
  for (const delay of [0, 4, "2", true, null, 1.5])
    assert.throws(() => evaluate(good, 100, delay), /hold/);
  for (const input of [null, [], [1, 2, 3], Array(4), Array(169).fill(100)])
    assert.throws(() => evaluate(input, 100, 1), /hold/);
});

test("first appearance, hidden crossing, unobserved gap and trailing drop are distinct", () => {
  const values = Object.freeze([
    110,
    null,
    110,
    100,
    110,
    99,
    110,
    null,
    110,
    99,
    110,
    99,
    110,
  ]);
  const { target, reachable, methods, events } = evaluate(values, cap, 2);
  assert.deepEqual(events, [3, 5, 9, 11]);
  assert.equal(target, 4);
  assert.equal(reachable, 4);
  assert.equal(methods.run_opening.enrolled, false);
  assert.equal(methods.run_waiting.enrolled, true);
  assert.deepEqual(methods.run_waiting.hits, [5, 11]);
  const hidden = evaluate([99, 110, null, 100, 110, 100, 100], cap, 2);
  assert.equal(hidden.methods.html_opening.unproven, 1);
  assert.deepEqual(hidden.methods.html_opening.visits, [3]);
  assert.deepEqual(hidden.methods.run_opening.visits, [5]);
  assert.deepEqual(hidden.methods.run_opening.hits, [5]);
  const late = evaluate([99, 99, 99, 110, 100], cap, 2);
  assert.equal(late.target, 1);
  assert.equal(late.reachable, 0);
});

test("every 7-hour high, low or missing path agrees with Python for all six arms", () => {
  const program = [
    "import itertools,json",
    "from optional.lantern_latch_pulse_gap_window_overlap_run_trial import score",
    "for states in itertools.product('HL-',repeat=7):",
    "    row=''.join(states)",
    "    for delay in (1,2,3):",
    "        events,current,arms=score(row,delay)",
    "        print(json.dumps([row,delay,events,current.bit_count(),arms],separators=(',',':')))",
  ].join("\n");
  const rows = execFileSync("python3", ["-B", "-c", program], {
    cwd: root,
    encoding: "utf8",
    maxBuffer: 4 * 1024 * 1024,
  })
    .trim()
    .split("\n");
  assert.equal(rows.length, 3 ** 7 * 3);
  const indices = (mask) =>
    Array.from({ length: 7 }, (_, i) => i).filter((i) => mask & (1 << i));
  for (const row of rows) {
    const [states, delay, events, reachable, arms] = JSON.parse(row);
    const prices = Array.from(
      states,
      (c) => ({ H: 101, L: 100, "-": null })[c],
    );
    const got = evaluate(prices, cap, delay);
    const methods = {};
    for (const [arm, [enrolled, asked, valid]] of Object.entries(arms)) {
      const visits = indices(asked),
        hits = indices(valid);
      methods[arm] = {
        enrolled,
        reviews: visits.length,
        valid: hits.length,
        unproven: visits.length - hits.length,
        visits,
        hits,
      };
    }
    assert.deepEqual(
      got,
      {
        target: indices(events).length,
        reachable,
        events: indices(events),
        methods,
      },
      row,
    );
  }
});
