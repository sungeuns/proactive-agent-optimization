"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { spawnSync } = require("node:child_process");
const vm = require("node:vm");

const root = join(__dirname, "..");
const source = readFileSync(join(root, "tools", "catch-store.js"), "utf8");
const engine = Object.create(null);
vm.runInNewContext(source, engine);
const embedded = Object.create(null);
const html = readFileSync(join(root, "docs", "catch-store.ko.html"), "utf8");
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], embedded);
function score(...args) {
  const result = structuredClone(engine.storeScore(...args));
  assert.deepEqual(structuredClone(embedded.storeScore(...args)), result);
  return result;
}

const sample = `hour,sku,total
0,,
1,COFFEE,13000
1,CUP,11000
1,TEA,12000
2,CUP,9500
2,TEA,12000
2,COFFEE,9000
3,COFFEE,9500
3,CUP,11000
3,TEA,9900
4,COFFEE,9500
4,CUP,11000
4,TEA,9900`;

test("two missed slots distinguish a recovery, an expired price and a later entry", () => {
  const outage = Object.freeze([3, 2]);
  const result = score(sample, 10000, outage);
  assert.deepEqual(result.summary, {
    hours: 5,
    products: 3,
    eligible: 3,
    reachable: 2,
    missed_ticks: [2, 3],
    sent: false,
    instant: { packets: 2, bytes: 134, rows: 3, valid: 0 },
    bundle: { packets: 2, bytes: 163, rows: 4, valid: 0 },
    repeat: { packets: 3, bytes: 223, rows: 5, valid: 1 },
    twice: { packets: 3, bytes: 257, rows: 6, valid: 2 },
  });
  assert.deepEqual(result.details, [
    {
      sku: "COFFEE",
      entry: 2,
      total: 9000,
      checkedTotal: 9500,
      first: 4,
      end: 5,
      reason: "end",
      instant: null,
      bundle: null,
      repeat: null,
      twice: 4,
    },
    {
      sku: "CUP",
      entry: 2,
      total: 9500,
      checkedTotal: null,
      first: null,
      end: 3,
      reason: "above",
      instant: null,
      bundle: null,
      repeat: null,
      twice: null,
    },
    {
      sku: "TEA",
      entry: 3,
      total: 9900,
      checkedTotal: 9900,
      first: 4,
      end: 5,
      reason: "end",
      instant: null,
      bundle: null,
      repeat: 4,
      twice: 4,
    },
  ]);
  // A drop even above the cap on a different product can carry the tea.
  const cheaperCup = sample.replace("4,CUP,11000", "4,CUP,10800");
  assert.equal(score(cheaperCup, 10000, outage).details[2].bundle, 4);
});

test("a missed price ends an episode, and an online slot may arrive too late", () => {
  const csv = `hour,sku,total
0,A,200
1,A,101
2,A,100
3,,
4,A,90
5,A,110
6,A,100
7,A,99
8,A,98
9,A,95
10,A,101
11,A,99`;
  const result = score(csv, 100, [2, 6, 7, 8, 11]);
  assert.equal(result.summary.reachable, 1);
  assert.deepEqual(
    result.details.map((d) => [d.entry, d.first, d.end, d.reason, d.twice]),
    [
      [2, null, 3, "gap", null],
      [6, 9, 10, "above", null],
      [11, null, 12, "end", null],
    ],
  );
  assert.deepEqual(
    score(csv, 100, []).details.map((d) => d.instant),
    [2, 6, 11],
  );
});

test("the browser agrees with the Python fit publisher and recipient on mixed ledgers", () => {
  const cases = [
    [sample, 10000, [2, 3]],
    [sample, 1, []],
    [sample, 999999999999, [4, 2]],
  ];
  let seed = 212;
  const pick = (n) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return Math.floor((seed / 2 ** 32) * n);
  };
  const codes = [
    "z-1",
    "0_1",
    "BOOK.2",
    "constructor",
    "toString",
    "Q".repeat(50),
  ];
  const prices = [0, 0, 1, 8, 9, 10, 11, 12, 999999999999];
  for (let i = 0; i < 80; i++) {
    const hours = i === 0 ? 168 : 4 + pick(18);
    const rows = [],
      offline = [];
    for (let t = hours - 1; t >= 0; t--) {
      if (t >= 2 && pick(2)) offline.push(t);
      const before = rows.length;
      if (pick(7) || t === 0) {
        for (const sku of codes) {
          const total = prices[pick(prices.length)];
          if (total) rows.push([t, sku, total].join(","));
        }
      }
      if (before === rows.length) rows.push(t + ",,");
    }
    const eol = ["\n", "\r", "\r\n"][i % 3];
    const prefix = i % 2 ? "\uFEFF" : "";
    cases.push([
      prefix + ["hour,sku,total", ...rows].join(eol) + eol,
      8 + pick(4),
      offline,
    ]);
  }
  // Run the real Python fit loop in one process. It decodes and grades
  // published packets, independently of the browser's episode calculation.
  const python = `
import json, sys
from tools.offerwatch_catch_fit import evaluate, ledger
from tools.offerwatch_catch_local import offer
for csv, cap, off in json.loads(sys.stdin.buffer.readline()):
    seen = {}
    raw = csv.encode("utf-8")
    summary = evaluate(raw, cap, off, offer, seen)
    boards, _ = ledger(raw)
    details = []
    for (sku, entry), data in sorted(seen.items(), key=lambda item: item[0][::-1]):
        end = next((t for t in range(entry + 1, len(boards))
                    if not 0 < boards[t].get(sku, 0) <= cap), len(boards))
        reason = "end" if end == len(boards) else "above" if sku in boards[end] else "gap"
        info = {key: data.get(key) for key in ("total", "first", "instant", "bundle", "repeat", "twice")}
        checked=boards[data["twice"]][sku] if "twice" in data else None
        assert data.get("checkedTotal")==checked
        details.append(dict(info, sku=sku, entry=entry, end=end, reason=reason,checkedTotal=checked))
    print(json.dumps(dict(summary=summary, details=details)))
`;
  const result = spawnSync("python3", ["-B", "-c", python], {
    cwd: root,
    encoding: "utf8",
    input: JSON.stringify(cases) + "\n",
    timeout: 15000,
    maxBuffer: 4 * 1024 * 1024,
  });
  assert.equal(result.status, 0, result.stderr);
  const answers = result.stdout
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  assert.equal(answers.length, cases.length);
  for (const [i, args] of cases.entries())
    assert.deepEqual(score(...args), answers[i], "ledger " + i);
});

test("invalid rows give a Korean line number without echoing private values", () => {
  for (const row of [
    "02,PRIVATE,3",
    "168,PRIVATE,3",
    '2,"PRIVATE",3',
    "2,PRIVATÉ,3",
    "2,PRIVATE,9,500",
    "2,PRIVATE,0",
    "2,PRIVATE,01",
    "2,PRIVATE,1e4",
    "2,PRIVATE,1000000000000",
    "2,PRIVATE,",
    "2,,",
    "2,COFFEE,1",
    "2,coffee,1",
    "2," + "A".repeat(51) + ",8",
    "2," + "A".repeat(140000) + ",8",
    "2,PRIVATE,\x00",
    "2,PRIVATE,1\u2028",
    "0,PRIVATE,3",
    "0,,",
    "",
  ]) {
    assert.throws(
      () => score(sample + "\n" + row + "\n", 10000, []),
      (error) => {
        assert.match(error.message, /CSV 15행.*[가-힣]/);
        assert.doesNotMatch(error.message, /PRIVAT|COFFEE|coffee|AAAA/);
        return true;
      },
    );
  }
});

test("enforce CSV, time, SKU, cap and outage boundaries", () => {
  const all = [
    "hour,sku,total",
    "0,,",
    "1,,",
    "2,,",
    ...Array.from({ length: 2000 }, (_, i) => "3,S" + i + ",1"),
  ].join("\n");
  assert.equal(score(all, 1, []).summary.products, 2000);
  for (const csv of [
    null,
    "",
    sample.slice(1),
    sample.replace("0,,\n", ""),
    "hour,sku,total\n0,,\n1,,\n2,A,3",
    "hour,sku,total\n0,,\n1,,\n2,,\n3,,",
    "x".repeat(8 * 1024 * 1024 + 1),
    all + "\n3,Extra,1",
  ])
    assert.throws(() => score(csv, 1, []), /[가-힣]/);
  for (const cap of [null, 0, -1, true, 1.1, Infinity, NaN, 1e12, "100"])
    assert.throws(() => score(sample, cap, []), /한도/);
  for (const offline of [null, 2, {}, [2, 2], [1], [5], [2.5], ["2"], [NaN]])
    assert.throws(() => score(sample, 1, offline), /연결/);
});

if (process.env.CATCH_STORE_SCALE === "1") {
  test(
    "336,000 prices at both duration extremes with the same 42 hours offline",
    { timeout: 120000 },
    () => {
      const offline = Array.from({ length: 168 }, (_, t) => t).filter((t) =>
        [2, 3].includes(t % 8),
      );
      assert.equal(offline.length, 42);
      for (const short of [true, false]) {
        let csv = "hour,sku,total\n";
        for (let t = 0; t < 168; t++) {
          const low = short ? t % 2 === 0 : [2, 3, 4].includes(t % 8);
          const lines = [];
          for (let i = 0; i < 2000; i++) {
            lines.push(
              t +
                ",SKU" +
                String(i).padStart(4, "0") +
                "," +
                (low ? 90000 : 100000),
            );
          }
          csv += lines.join("\n") + "\n";
        }
        const command = [
          "-B",
          "-c",
          `from tools.offerwatch_catch_fit import evaluate
from tools.offerwatch_catch_local import offer
import json,sys
short=sys.argv[1]=="short"
def price(t):
    cheap=(t%2==0) if short else t%8 in (2,3,4)
    return 90000 if cheap else 100000
text="hour,sku,total\\n"+"".join(f"{t},SKU{i:04d},{price(t)}\\n" for t in range(168) for i in range(2000))
off=[i for i in range(168) if i%8 in (2,3)]
print(json.dumps(evaluate(text.encode(),95000,off,offer)))`,
          short ? "short" : "long",
        ];
        const reply = spawnSync("python3", command, {
          cwd: root,
          encoding: "utf8",
          timeout: 55000,
        });
        assert.equal(reply.status, 0, reply.error?.message || reply.stderr);
        const expected = JSON.parse(reply.stdout);
        assert.equal(expected.eligible, short ? 166000 : 42000);
        assert.equal(expected.reachable, short ? 124000 : 42000);
        for (const mode of ["instant", "bundle", "repeat", "twice"]) {
          assert.equal(
            expected[mode].packets,
            short ? 83 : mode === "twice" ? 63 : mode === "repeat" ? 42 : 21,
          );
          assert.equal(
            expected[mode].valid,
            short ? 124000 : mode === "twice" ? 42000 : 0,
          );
        }
        for (const program of [engine, embedded]) {
          const { summary, details } = program.storeScore(csv, 95000, offline);
          assert.equal(details.length, expected.eligible);
          assert.deepEqual(structuredClone(summary), expected);
        }
      }
    },
  );
}
