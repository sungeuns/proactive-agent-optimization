"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const { gzipSync } = require("node:zlib");
const PoolPlan = require("../tools/lantern_latch_pulse_pool.js");

const root = path.resolve(__dirname, "..");
const head = "id,price,observed_at,shipping,availability,brand";
const iso = (i) => new Date(Date.UTC(2020, 0, 1, 0, 0, i)).toISOString();
const line = (i, key, price, fee = 0) =>
  [
    key,
    price + " KRW",
    iso(i),
    "KR:::" + fee + " KRW",
    "in_stock",
    "Brand",
  ].join(",");
const file = (i, prices) => {
  const rows = prices.map((total, j) =>
    line(i, "SKU" + j, total - (i % 2), i % 2),
  );
  return [head, ...(i % 2 ? rows.reverse() : rows)].join("\r\n") + "\r\n";
};
function reference(cases) {
  const program = [
    "import base64,gzip,json,sys",
    "from tools.lantern_latch_pulse_history import plan",
    "from tools.lantern_latch_pulse_csv import read",
    "def count(texts):",
    "    try:",
    "        return plan(sorted([s.encode() for s in texts], key=lambda raw:read(raw)['at']))",
    "    except ValueError:",
    "        return None",
    "cases=json.loads(gzip.decompress(base64.b64decode(sys.argv[1])))",
    "print(json.dumps([count(group) for group in cases]))",
  ].join("\n");
  const payload = gzipSync(JSON.stringify(cases)).toString("base64");
  return JSON.parse(
    execFileSync("python3", ["-B", "-c", program, payload], {
      cwd: root,
      stdio: ["ignore", "pipe", "pipe"],
      timeout: 20000,
      encoding: "utf8",
    }),
  );
}

test("shuffled input order, row order, mixed CSV and TSV agree with Python", () => {
  const cases = [];
  let state = 155963;
  function random(n) {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state % n;
  }
  for (let k = 0; k < 36; k++) {
    const count = 2 + random(32),
      width = 1 + random(9);
    const texts = Array.from({ length: count }, (_, i) => {
      const csv = file(
        i,
        Array.from({ length: width }, () => 100 + random(19)),
      );
      return i % 3 === 0 ? "\uFEFF" + csv.replaceAll(",", "\t") : csv;
    });
    for (let i = texts.length - 1; i > 0; i--) {
      const j = random(i + 1);
      [texts[i], texts[j]] = [texts[j], texts[i]];
    }
    cases.push(Object.freeze(texts));
  }
  assert.deepEqual(cases.map(PoolPlan.analyze), reference(cases));
});

test("charge peak simultaneous occupancy, not final or per-item sum", () => {
  const points = [
    [11, 20],
    [10, 20],
    [9, 20],
    [15, 19],
    [15, 18],
    [15, 17],
    [20, 20],
  ];
  const texts = points.map((row, i) => file(i, row)).reverse();
  assert.deepEqual(PoolPlan.analyze(texts), {
    items: 2,
    observations: 7,
    fixed_required: 8,
    shared_required: 5,
    fixed_slots: 4,
    shared_slots: 4,
    sent: false,
    may_display: false,
  });
  const narrow = points.slice(0, 3).map((row, i) => file(i, row));
  assert.equal(PoolPlan.analyze(narrow).shared_slots, 2);
  assert.equal(PoolPlan.analyze(narrow).fixed_slots, 4);
});

test("date offsets, sale windows, quoted multiline fields and delivered totals", () => {
  const header = head + ",sale_price,sale_price_effective_date,description";
  const texts = [0, 1, 2].map((i) =>
    [
      header,
      line(i, "X", 120, 10) +
        ',90 KRW,2020-01-01T00:00:01Z/2020-01-01T00:01:00Z,"two,\r\n\r\nlines"',
      line(i, "Y", 120, 20 - i).replace(
        iso(i),
        "2020-01-01T09:00:0" + i + "+09:00",
      ) + ',,,"상품"',
    ].join("\n"),
  );
  const [expected] = reference([texts]);
  assert.equal(expected.shared_required, 5);
  assert.deepEqual(PoolPlan.analyze(texts.reverse()), expected);
});

test("every invalid snapshot holds the entire series without exposing raw data", () => {
  const one = file(0, [923819, 78124]),
    two = file(1, [923815, 78126]);
  const broken = [
    "",
    two.replaceAll(iso(1), ""),
    two.replaceAll(iso(1), "2020-01-01T09:00:00+09:00"),
    two.replaceAll(iso(1), "2020-01-01T00:00:00-00:00"),
    two.replaceAll(iso(1), "2020-02-30T10:00:00Z"),
    two.replaceAll(iso(1), "2099-01-01T00:00:00Z"),
    two.replace(iso(1), iso(2)),
    two.replaceAll("observed_at", "foo"),
    two.replace("SKU1", "SKU0"),
    two.replace("SKU1", "sku0"),
    two.replace("SKU0", "sku0"),
    two.replace("SKU1", "NewItem"),
    two.replace("Brand", "Brand2"),
    two.replace("Brand", " Brand"),
    two.replace("Brand", "Brand\u00a0A"),
    two.replace("Brand", "Unseen\u200b"),
    two.replace("Brand", "A\u0000x"),
    two.replace("Brand", "A\ufffdx"),
    two.replace("Brand", "A\ufeffx"),
    two.replace("Brand", '"broken'),
    two.replace("in_stock", "out_of_stock"),
    two.replace("KR:::", "US:::"),
    two.replace("KRW", "USD"),
    two.replace("923814 KRW", "999999999999 KRW"),
    two.replace("923814 KRW", "1.50 KRW"),
    two + "\r\n",
    two.replace("\r\n", "\r\n\n"),
    two.replace("id,price", "id,id"),
    two.split("\r\n").slice(0, 2).join("\r\n"),
    two.replace("brand", "campaign"),
  ];
  const bad = broken.map((text) => [one, text]);
  assert.deepEqual(reference(bad), Array(bad.length).fill(null));
  bad.push(
    [one, two.replace("Brand", "\ud800")],
    [one, two.replace("Brand", "\udc00")],
  );
  for (const sample of bad) {
    assert.throws(
      () => PoolPlan.analyze(sample),
      (e) => {
        assert.doesNotMatch(
          e.message,
          /SKU|NewItem|Brand|7812|92381|2020-01|Unseen/,
        );
        return true;
      },
    );
  }
});

test("file, item, UTF-8 and retention boundaries", () => {
  const texts = Array.from({ length: 33 }, (_, i) => file(i, [100 - i]));
  for (const [size, needed] of [
    [2, 2],
    [3, 4],
    [4, 4],
    [5, 8],
    [8, 8],
    [9, 32],
    [32, 32],
    [33, null],
  ]) {
    const report = PoolPlan.analyze(texts.slice(0, size));
    assert.equal(report.fixed_slots, needed);
    assert.equal(report.shared_slots, needed);
  }
  for (const value of [
    null,
    {},
    [],
    [texts[0]],
    texts.concat(file(34, [3])),
    [texts[0], null],
    Array(2),
  ])
    assert.throws(() => PoolPlan.analyze(value));
  const prices = Array(2000).fill(123);
  const full = [file(1, prices), file(0, prices)];
  assert.equal(PoolPlan.analyze(full).items, 2000);
  assert.throws(() => PoolPlan.analyze([full[0], full[1] + line(0, "A", 151)]));
  const large = (i) => {
    const body = head + ",description\n" + line(i, "A", 10) + ",";
    return body + "x".repeat(4 * 1024 * 1024 - body.length);
  };
  assert.throws(
    () => PoolPlan.analyze([large(1).slice(0, -1) + "원", texts[0]]),
    /MiB/,
  );
  const big = [0, 1, 2, 3].map(large);
  assert.equal(PoolPlan.analyze(big).observations, 4);
  assert.throws(() => PoolPlan.analyze([...big, texts[5]]), /16 MiB/);
});

test("early choice ignores later data and reports first loss even after a reset", () => {
  const files = Array.from({ length: 33 }, (_, i) => file(i, [100 - i]));
  const trial = PoolPlan.trial(files.slice().reverse());
  assert.equal(trial.checks.length, 31);
  assert.deepEqual(trial.summary, PoolPlan.analyze(files));
  assert.deepEqual(trial.checks[0], {
    initial: 2,
    chosen: { slots: 2, first_cut: 3 },
    extra: { slots: 4, first_cut: 5 },
  });
  assert.deepEqual(trial.checks.at(-1), {
    initial: 32,
    chosen: { slots: 32, first_cut: 33 },
    extra: null,
  });
  const reset = PoolPlan.trial([...files.slice(0, 3), file(3, [1000])]);
  assert.deepEqual(reset.checks[0], {
    initial: 2,
    chosen: { slots: 2, first_cut: 3 },
    extra: { slots: 4, first_cut: null },
  });
  assert.equal(reset.checks[1].chosen.slots, 4);
  const stable = PoolPlan.trial([
    ...files.slice(0, 2),
    file(2, [1000]),
    file(3, [1000]),
  ]);
  assert.equal(stable.checks[0].chosen.slots, 2);
  assert.equal(stable.checks[0].chosen.first_cut, null);
  assert.deepEqual(PoolPlan.trial(files.slice(0, 2)).checks, []);
  assert.doesNotMatch(JSON.stringify(trial), /SKU|Brand|KRW|2020/);
});

test("browser globals work offline with only the existing parsers", () => {
  const sandbox = vm.createContext({ TextEncoder });
  const scripts = [
    "twin",
    "launch",
    "lantern_latch_feed",
    "lantern_latch_pulse_pool",
  ];
  for (const name of scripts) {
    const source = fs.readFileSync(
      path.join(root, "tools", name + ".js"),
      "utf8",
    );
    vm.runInContext(source, sandbox);
  }
  sandbox.texts = [file(2, [90, 60]), file(1, [99, 61])];
  const output = vm.runInContext(
    "JSON.stringify(PoolPlan.analyze(texts))",
    sandbox,
  );
  assert.deepEqual(JSON.parse(output), PoolPlan.analyze(sandbox.texts));
  assert.doesNotMatch(output, /SKU|Brand|KRW|2020/);
});
