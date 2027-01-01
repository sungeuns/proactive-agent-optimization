"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const file = resolve(__dirname, "../examples/renew-shelf-cards/compare.cjs");
const { load, replay, main, cli } = require(file);
function run(...args) {
  return cli(args);
}
const sizes = { plain: 660, linked: 2716, past: 889, both: 3886 };
let checked = 0;
for (const width of [380, 560]) {
  const d = load(width),
    saved = JSON.parse(
      readFileSync(
        resolve(
          __dirname,
          "../results/measured/catch-renew-card-" + width + ".json",
        ),
        "utf8",
      ),
    );
  assert.deepEqual(d, saved);
  for (const round of [1, 2]) {
    const args = [String(width), String(round)];
    const summary = run(...args);
    assert.equal(summary.status, 0, summary.stderr);
    assert.equal(summary.stderr, "");
    assert.equal(summary.stdout.match(/재할인 대상/g).length, 4);
    for (const [mode, bytes] of Object.entries(sizes)) {
      const index = (round - 1) * 6;
      const html = saved.reads[mode][index][3],
        r = replay(d, round, mode),
        output = run(...args, mode, "--html");
      assert.equal(output.status, 0, output.stderr);
      assert.equal(output.stderr, "");
      assert.equal(output.stdout, html);
      assert.equal(r.bytes, bytes);
      assert.equal(Buffer.byteLength(output.stdout), bytes);
      const history = ["past", "both"].includes(mode);
      assert.equal((html.match(/<p>Regular /g) || []).length, history ? 8 : 0);
      assert.equal(
        (html.match(/application\/ld\+json/g) || []).length,
        ["both", "linked"].includes(mode) ? 8 : 0,
      );
      const hits = history ? 5 : round === 1 ? 2 : 4;
      assert.equal(r.hits, hits);
      const one = main([...args, mode]);
      assert.ok(summary.stdout.includes(one.slice(one.indexOf("\n\n"))));
      assert.ok(
        one.includes(
          bytes +
            " B · 재할인 대상 " +
            hits +
            "/5 · 조건 밖 " +
            (5 - hits) +
            "개",
        ),
      );
      const first = history ? (round === 1 ? 105 : 107) : 108;
      for (let j = 0; j < 5; j++) {
        const sku = first - j,
          unit = 95000 - (sku - 101) * 100,
          total = unit + 4000,
          name = "WX-" + sku;
        const eligible = round === 1 ? sku <= 105 : sku >= 103 && sku <= 107;
        assert.deepEqual(r.items[j], {
          name,
          unit,
          fee: 4000,
          total,
          eligible,
        });
        assert.deepEqual(saved.reads[mode][index + j + 1].slice(3), [
          name,
          200,
          [unit, 4000, total, true],
        ]);
        assert.ok(
          one.includes(
            name +
              "  " +
              unit.toLocaleString("ko-KR") +
              "원 + 배송 4,000원 = " +
              total.toLocaleString("ko-KR") +
              "원  " +
              (eligible ? "재할인" : "할인 계속"),
          ),
        );
      }
      checked++;
    }
  }
}
const source = load(380);
const invalid = [
  (d) => {
    d.reads.both[0][3] = d.reads.both[0][3].replace(
      '"price":95000',
      '"price":95001',
    );
  },
  (d) => {
    d.reads.both[0][3] = d.reads.both[0][3].replace("95000 KRW", "95001 KRW");
  },
  (d) => {
    d.reads.both[0][3] = d.reads.both[0][3].replaceAll("120000", "125000");
  },
  (d) => {
    d.reads.both[0][3] = d.reads.past[0][3];
  },
  (d) => {
    d.reads.both[0][3] = d.reads.linked[0][3];
  },
  (d) => {
    d.reads.both[0][3] += "<script>alert(1)</script>";
  },
  (d) => {
    d.reads.both[1][5][2] += 1;
  },
  (d) => {
    d.reads.both[1][5][3] = false;
  },
  (d) => {
    d.reads.both[1][2] = d.cases[0].current[0][4];
  },
  (d) => {
    d.reads.both[1][3] = "WX-108";
  },
  (d) => {
    d.records.both[1][2].event.items[0][1] = 0;
  },
  (d) => {
    d.records.both[0][2].since = d.cases[0].stamp;
  },
  (d) => {
    d.reads.both[0][1] = d.cases[0].current[0][4];
  },
];
for (const mutate of invalid) {
  const d = structuredClone(source);
  mutate(d);
  assert.throws(() => replay(d, 1, "both"), undefined, String(mutate));
}
for (const args of [
  [],
  ["320", "1"],
  ["380", "0"],
  ["380", "01"],
  ["380", "1", "constructor"],
  ["380", "1", "--html"],
  ["380", "1", "past", "--url"],
  ["380", "1", "plain", "--html", "extra"],
])
  assert.throws(() => main(args));
const fail = run("380", "1", "--html");
assert.equal(fail.status, 1);
assert.equal(fail.stdout, "");
assert.match(fail.stderr, /compare\.cjs/);
console.log(
  "PASS",
  checked,
  "archived card pages, quote totals and CLI output,",
  invalid.length,
  "mutations rejected",
);
