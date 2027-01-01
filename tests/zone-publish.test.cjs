"use strict";
// Local command boundary. No WordPress installation or credentials are used.
// The child process at the end runs only this Node entrypoint with a stubbed WP invocation.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const entry = require.resolve("../tools/zone_publish.cjs");
const { run } = require(entry);

const defaults = [
  "initial.json",
  "test shop",
  "shop",
  "winter",
  "17",
  "5500",
  "--both",
  "--approve",
];
const product = (id, sku, n) => ({
  id,
  sku,
  type: "simple",
  has_options: false,
  is_on_backorder: false,
  is_in_stock: true,
  is_purchasable: true,
  on_sale: n < 110000,
  prices: { price: String(n), price_range: null, currency_code: "KRW", currency_minor_unit: 0 },
});
function snapshot(live = false) {
  return {
    products: [
      product(12, "QUIET", 110000),
      product(11, "LAMP", live ? 97000 : 110000),
      product(10, "DESK", live ? 95000 : 110000),
    ],
    zones: {
      "04524": { fee: live ? 6000 : 4000, threshold: 97000 },
      default: { fee: live ? 3000 : 2000, threshold: 100000 },
    },
  };
}
const encoded = (x) => Buffer.from(JSON.stringify(x) + "\n");
const before = encoded(snapshot());
const current = encoded(snapshot(true));
const body =
  '["zone-1",["shop","KR","KRW","winter"],17,2000,5500,[["DESK","95000"],["LAMP","97000"]],[["04524",6000,97000],["default",3000,100000]]]';
const html =
  "<pre>zone-1 shop KR KRW winter step 17 at 2000 before 5500<br>SKU Unit<br>DESK 95000<br>LAMP 97000<br>Postcode Fee FreeFrom<br>04524 6000 97000<br>default 3000 100000</pre>";
const expected = { "--both": JSON.stringify({ html, json: body }), "--html": html, "--json": body };

function trial({
  args = defaults,
  initial = before,
  live = current,
  start = 2000,
  finish = 2200,
} = {}) {
  const log = [];
  function execute() {
    let calls = 0;
    return run(args, {
      read(file) {
        log.push(["read", file]);
        return initial;
      },
      collect(site, ids) {
        log.push(["collect", site, [...ids]]);
        return live;
      },
      now() {
        const value = calls++ ? finish : start;
        log.push(["time", value]);
        return value;
      },
    });
  }
  return { execute, log };
}

test("Both forms share exactly one store read and the original timestamp, sorted by approved IDs", () => {
  for (const flag of Object.keys(expected)) {
    const c = trial({ args: defaults.with(6, flag) });
    const result = c.execute();
    assert.equal(result, expected[flag]);
    assert.doesNotMatch(result, /QUIET|110000|is_purchasable|initial\.json|test shop|on_sale/);
    assert.deepEqual(c.log, [
      ["read", "initial.json"],
      ["time", 2000],
      ["collect", "test shop", [10, 11, 12]],
      ["time", 2200],
    ]);
  }
});

test("Consent, exact flag count, scope identifiers and canonical integer arguments precede all file and store reads", () => {
  const cases = [
    [],
    defaults.slice(0, -1),
    [...defaults, "--approve"],
    defaults.with(7, "yes"),
    defaults.with(0, ""),
    defaults.with(1, ""),
    defaults.with(2, "/shop"),
    defaults.with(3, "winter spring"),
    defaults.with(6, "--flat"),
    defaults.with(6, "--price"),
    defaults.with(6, "json"),
    defaults.with(6, "--both\n"),
  ];
  for (const i of [4, 5])
    for (const number of [
      "",
      "0",
      "-1",
      "01",
      "1.0",
      "1e3",
      "+1",
      " 1",
      "10\n",
      "9007199254740992",
      1,
    ])
      cases.push(defaults.with(i, number));
  for (const args of cases) {
    const c = trial({ args });
    assert.throws(c.execute);
    assert.deepEqual(c.log, []);
  }
});

test("Baseline decoding rejects ambiguous numbers, escaped duplicate fields and malformed or unbounded data before WP", () => {
  const raw = before.toString();
  for (const invalid of [
    raw,
    Buffer.alloc(0),
    Buffer.alloc(4194305, 32),
    Buffer.from([0xc0, 0x80]),
    Buffer.from("{}"),
    Buffer.from(raw + raw),
    Buffer.from("[" + raw + "]"),
    ...[
      raw.replace('"fee":4000', '"fee":8000,"fee":4000'),
      raw.replace('"fee":4000', '"\\u0066ee":4000,"fee":4000'),
      raw.replace('"id":12', '"id":12.00000000000000001'),
      raw.replace('"id":12', '"id":1.2e1'),
      raw.replace('"fee":4000', '"fee":-0'),
      raw.replace('"threshold":97000', '"threshold":9.7e4'),
      raw.replace('"id":12', '"id":9007199254740993'),
      raw.replace('"products":', '"__proto__":{},"products":'),
      raw.replace('"04524"', '"4524"'),
    ].map((s) => Buffer.from(s)),
  ]) {
    const c = trial({ initial: invalid });
    assert.throws(c.execute);
    assert.deepEqual(c.log, [["read", "initial.json"]]);
  }
  const valid = trial({ initial: Buffer.from("\ufeff" + raw + "\r\n") });
  assert.equal(valid.execute(), expected["--both"]);
});

test("Invalid baseline inventory and rules never reach the site, even with a valid set of numeric IDs", () => {
  for (const change of [
    (x) => (x.products[1].is_in_stock = false),
    (x) => (x.products[1].has_options = true),
    (x) => (x.products[1].sku = "desk"),
    (x) => (x.products[1].id = 12),
    (x) => (x.products[1].prices.currency_code = "USD"),
    (x) => (x.products = []),
    (x) => (x.zones["04524"].fee = -1),
    (x) => (x.zones.default.threshold = "100000"),
    (x) => (x.zones["63122"] = { fee: 3000, threshold: 100000 }),
    (x) => delete x.zones.default,
    (x) => (x.postcode = "63122"),
  ]) {
    const x = snapshot();
    change(x);
    const c = trial({ initial: encoded(x) });
    assert.throws(c.execute);
    assert.deepEqual(c.log, [["read", "initial.json"]]);
  }
});

test("An expired or overlong window never starts a store read, and release is exclusive at deadline", () => {
  for (const start of [-1, 1.1, NaN, Infinity, 5500, 5501]) {
    const c = trial({ start });
    assert.throws(c.execute);
    assert.equal(
      c.log.some(([op]) => op === "collect"),
      false,
    );
  }
  const far = trial({ args: defaults.with(5, String(2000 + 86400001)) });
  assert.throws(far.execute);
  assert.equal(
    far.log.some(([op]) => op === "collect"),
    false,
  );
  assert.equal(
    JSON.parse(
      trial({ args: defaults.with(5, String(2000 + 86400000)).with(6, "--json") }).execute(),
    )[4],
    2000 + 86400000,
  );
  assert.equal(trial({ finish: 5499 }).execute(), expected["--both"]);
  for (const finish of [1999, 2200.5, 5500, 5501, Infinity, NaN]) {
    for (const live of [before, current]) {
      const c = trial({ finish, live });
      assert.throws(c.execute);
      assert.equal(c.log.filter(([op]) => op === "collect").length, 1);
    }
  }
});

test("No stock, no price cut or a shipping-only change produces no output in every format", () => {
  const empty = snapshot(true);
  for (const p of empty.products) p.is_in_stock = false;
  const dearer = snapshot();
  dearer.products[0].prices.price = "115000";
  const changed = snapshot();
  changed.zones.default.fee = 0;
  for (const live of [before, encoded(empty), encoded(dearer), encoded(changed)])
    for (const flag of Object.keys(expected))
      assert.equal(trial({ live, args: defaults.with(6, flag) }).execute(), null);
});

test("Unexpected products, remapped SKUs, changed region and invalid WP output cannot be published", () => {
  const unsafe = [
    Buffer.from("warning\n" + current),
    Buffer.alloc(0),
    Buffer.from(current.toString().replace('"fee":6000', '"fee":1000,"fee":6000')),
    Buffer.from(current.toString().replace('"price":"95000"', '"price":"95000","price":"95000"')),
  ];
  for (const edit of [
    (x) => x.products.pop(),
    (x) => x.products.push(product(13, "UNLISTED", 95000)),
    (x) => (x.products[2].id = 22),
    (x) => (x.products[1].sku = "OTHER"),
    (x) => ([x.products[1].sku, x.products[2].sku] = ["DESK", "LAMP"]),
    (x) => (x.zones = { "04525": x.zones["04524"], default: x.zones.default }),
    (x) => (x.zones.default.extra = 25),
    (x) => (x.products[1].prices.price = "00001"),
    (x) => (x.products[1].type = "variable"),
    (x) => (x.products[1].has_options = true),
  ]) {
    const x = snapshot(true);
    edit(x);
    unsafe.push(encoded(x));
  }
  for (const live of unsafe) {
    const c = trial({ live });
    assert.throws(c.execute);
    assert.equal(c.log.filter(([op]) => op === "collect").length, 1);
  }
});

test("The real baseline reader refuses directories and symlinks without invoking WP", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "zone-source-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, "snapshot.json"),
    link = path.join(dir, "link");
  fs.writeFileSync(file, before, { mode: 0o600 });
  fs.symlinkSync(file, link);
  let count = 0;
  const opts = {
    collect() {
      count++;
      return current;
    },
    now: () => 2000,
  };
  for (const name of [dir, link, path.join(dir, "absent")])
    assert.throws(() => run(defaults.with(0, name), opts));
  assert.equal(count, 0);
  assert.equal(run(defaults.with(0, file), opts), expected["--both"]);
  assert.equal(count, 1);
  assert.deepEqual(fs.readFileSync(file), before);
});

test("The CLI separates forms, sends only approved IDs to local WP and never echoes its private diagnostics", (t) => {
  const dir = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "zone-publisher-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const baseline = path.join(dir, "initial.json"),
    site = path.join(dir, "test shop"),
    shim = path.join(dir, "local.cjs");
  fs.mkdirSync(site);
  fs.writeFileSync(baseline, before, { mode: 0o600 });
  fs.writeFileSync(
    shim,
    `
    const assert=require("node:assert/strict");
    Date.now=()=>2000;
    require("node:child_process").spawnSync=(exe,args,opts)=>{
      assert.equal(exe,"wp");
      assert.deepEqual(args,["--skip-packages","eval-file",process.env.TEST_SCRIPT,"10,11,12"]);
      assert.equal(opts.cwd,process.env.TEST_SITE);
      assert.deepEqual(opts.stdio,["ignore","pipe","pipe"]);
      assert.equal(opts.shell,undefined);
      return {status:Number(process.env.TEST_STATUS),stdout:Buffer.from(process.env.TEST_OUTPUT),stderr:Buffer.from("secret local message")};
    };
  `,
    { mode: 0o600 },
  );
  function cli(mode, output = current, status = 0, location = site) {
    const args = defaults.with(0, baseline).with(1, location).with(6, mode);
    const p = spawnSync(process.execPath, ["--require", shim, entry, ...args], {
      env: {
        PATH: dir,
        TEST_SITE: site,
        TEST_STATUS: String(status),
        TEST_OUTPUT: output.toString(),
        TEST_SCRIPT: path.join(path.dirname(entry), "zone.php"),
      },
      cwd: dir,
      timeout: 10000,
      encoding: "utf8",
    });
    assert.ifError(p.error);
    return p;
  }
  for (const flag of Object.keys(expected)) {
    const p = cli(flag);
    assert.equal(p.status, 0, p.stderr);
    assert.equal(p.stderr, "");
    assert.equal(p.stdout, expected[flag]);
  }
  const quiet = cli("--both", before);
  assert.equal(quiet.status, 0);
  assert.equal(quiet.stdout, "");
  const link = path.join(dir, "shortcut");
  fs.symlinkSync(site, link, "dir");
  for (const p of [
    cli("--html", current, 1),
    cli("--both", Buffer.from("secret fault")),
    cli("--json", current, 0, link),
  ]) {
    assert.equal(p.status, 1);
    assert.equal(p.stdout, "");
    assert.match(p.stderr, /공개 중지/);
    assert(!p.stderr.includes(dir));
    assert.doesNotMatch(p.stderr, /secret|DESK|04524|LAMP/);
  }
});
