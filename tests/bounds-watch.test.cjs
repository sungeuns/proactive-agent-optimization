"use strict";
// All calls inject an in-memory transport and a clock. Each test owns its private directory.
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { run, restore } = require("../tools/bounds_watch.cjs");
const B = require("../tools/bounds.js");
const origin = "https://shop.example",
  base = 1800000000000;
const at = (i) => base + 1000 * i;
const clock = (t) => () => t;
function root(t) {
  const parent = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "bounds-watch-"));
  t.after(() => fs.rmSync(parent, { recursive: true, force: true }));
  return path.join(parent, "private");
}
const args = (dir, fee = "6000", list = "21=COAT,11=LAMP") => [
  "start",
  dir,
  origin,
  list,
  "shop",
  "edition",
  fee,
  "1",
  "2",
  "--approve",
];
const product = (id, sku, price, extra = {}) => ({
  id,
  type: "simple",
  sku,
  prices: { price: String(price), currency_code: "KRW", currency_minor_unit: 0, price_range: null },
  on_sale: price < 110000,
  is_in_stock: true,
  is_purchasable: true,
  is_on_backorder: false,
  has_options: false,
  ...extra,
});
const catalog = (price = 110000, extra = {}) => [
  product(21, "COAT", 110000),
  product(11, "LAMP", price, extra),
];
function reply(step, products = catalog(), overrides = {}, attrs = {}) {
  const headers = new Headers({
    date: new Date(at(step)).toUTCString(),
    "content-type": "application/json; charset=UTF-8",
    "x-wp-total": "2",
    "x-wp-totalpages": "1",
    age: "0",
  });
  for (const [k, v] of Object.entries(overrides))
    if (v === null) headers.delete(k);
    else headers.set(k, v);
  const data = Buffer.from(JSON.stringify(products));
  return {
    status: 200,
    redirected: false,
    headers,
    body: [data.subarray(0, 6), data.subarray(6)],
    ...attrs,
  };
}
function offline() {
  let calls = 0;
  return {
    fetch: async () => {
      calls++;
      throw Error("No request expected");
    },
    check() {
      assert.equal(calls, 0);
    },
  };
}
async function start(dir, fee) {
  assert.equal(await run(args(dir, fee), async () => reply(0), clock(base)), null);
}
const poll = (dir, step, price = 97000, extra = {}) =>
  run(["poll", dir], async () => reply(step, catalog(price, extra)), clock(at(step)));
const stamp = (step) => ({
  scope: { store: "shop", country: "KR", currency: "KRW", edition: "edition" },
  registeredStep: 0,
  step,
  observedAt: at(step),
  validUntil: at(step + 1),
  depth: 2,
  approved: true,
});

test("Explicit enrollment pins a public query, saves private state and sends only current candidates", async (t) => {
  const dir = root(t),
    local = offline(),
    asked = [];
  const read = async (url, opt) => {
    asked.push(url);
    assert.equal(
      url,
      origin +
        "/wp-json/wc/store/v1/products?include=11,21&orderby=include&per_page=100&_fields=id,type,sku,prices,is_in_stock,is_purchasable,is_on_backorder,has_options,on_sale",
    );
    assert.equal(opt.method, "GET");
    assert.equal(opt.credentials, "omit");
    assert.equal(opt.redirect, "error");
    assert.equal(opt.cache, "no-store");
    assert.deepEqual(opt.headers, { Accept: "application/json", "Cache-Control": "no-cache" });
    assert.equal(opt.body, undefined);
    assert(opt.signal instanceof AbortSignal);
    return reply(0, catalog(), { age: null });
  };
  assert.equal(await run(args(dir), read, clock(base)), null);
  assert.equal(asked.length, 1);
  assert.equal(fs.statSync(dir).mode & 0o077, 0);
  assert.equal(fs.statSync(path.join(dir, "00.json")).mode & 0o077, 0);
  assert.equal(await run(["current", dir], local.fetch, clock(at(1) - 1)), null);
  await assert.rejects(run(args(dir), local.fetch, clock(at(1))));
  await assert.rejects(run(["poll", dir], local.fetch, clock(at(1) - 1)));
  const file = await poll(dir, 1);
  assert.deepEqual(JSON.parse(file), [
    "bounds-1",
    ["shop", "KR", "KRW", "edition"],
    0,
    1,
    at(1),
    at(2),
    2,
    [["LAMP", "97000", "97000", "103000"]],
  ]);
  assert(!file.includes(origin) && !file.includes("COAT") && !file.includes("110000"));
  assert.deepEqual(JSON.parse(B.open(file, stamp(1)).text)[7], [["LAMP", "97000", "97000"]]);
  assert.equal(await run(["current", dir], local.fetch, clock(at(2) - 1)), file);
  for (const stale of [at(1) - 1, at(2), at(2) + 5000])
    await assert.rejects(run(["current", dir], local.fetch, clock(stale)));
  assert.equal(await poll(dir, 2, 97000, { is_in_stock: false }), null);
  assert.equal(await run(["current", dir], local.fetch, clock(at(2))), null);
  const returned = await poll(dir, 3);
  assert.deepEqual(JSON.parse(returned)[7], JSON.parse(file)[7]);
  assert.equal(restore(dir).history.length, 4);
  assert.deepEqual(fs.readdirSync(dir).sort(), ["00.json", "01.json", "02.json", "03.json"]);
  for (let i = 0; i < 2; i++) assert.equal(await run(["stop", dir], local.fetch, clock(at(3))), null);
  assert.equal(restore(dir).stopped, true);
  assert.equal(fs.readdirSync(dir).length, 5);
  for (const cmd of ["poll", "current"])
    await assert.rejects(run([cmd, dir], local.fetch, clock(at(4))));
  local.check();
});
test("A fee rule persists across restarts, including uncertain and guaranteed free shipping at the thresholds", async (t) => {
  const dir = root(t);
  await start(dir, "5000,5000,89000,100000");
  for (const [step, price, low, high] of [
    [1, 100000, 100000, 100000],
    [2, 89000, 89000, 94000],
    [3, 88000, 93000, 93000],
  ]) {
    const file = await poll(dir, step, price);
    assert.deepEqual(JSON.parse(file)[7], [["LAMP", String(price), String(low), String(high)]]);
    assert.deepEqual(restore(dir).history.at(-1).rows[0], JSON.parse(file)[7][0]);
  }
});
test("A malformed approval, origin, product map or local setting never triggers a fetch", async (t) => {
  const dir = root(t),
    local = offline();
  for (const [index, value] of [
    [0, "unknown"],
    [2, "http://shop.example"],
    [2, origin + "/secret"],
    [2, "https://a@shop.example"],
    [2, "https://shop.example?key=bad"],
    [3, "11=LAMP,11=COAT"],
    [3, "11=LAMP,21=lamp"],
    [3, "011=LAMP"],
    [3, "0=LAMP"],
    [4, "/shop"],
    [5, ""],
    [6, "-1"],
    [6, "1.5"],
    [6, "6000,5000,89000,100000"],
    [6, "5000,5000,100000,89000"],
    [7, "0"],
    [7, "86401"],
    [8, "3"],
    [9, "--no"],
  ]) {
    const input = args(dir);
    input[index] = value;
    await assert.rejects(run(input, local.fetch, clock(base)));
  }
  for (const input of [
    args(dir).slice(0, -1),
    args(dir).concat("extra"),
    ["poll", dir, "--approve"],
    ["stop", dir, "--approve"],
  ])
    await assert.rejects(run(input, local.fetch, clock(base)));
  local.check();
  assert.equal(fs.existsSync(dir), false);
});
test("Reject stale, partial, malformed, redirected or oversized responses without recording a false observation", async (t) => {
  const dir = root(t);
  await start(dir);
  const raw = fs.readFileSync(path.join(dir, "00.json"));
  const responses = [
    ...[
      { "x-wp-total": "1" },
      { "x-wp-totalpages": "2" },
      { "x-wp-total": null },
      { "x-wp-totalpages": null },
      { "content-type": "text/html" },
      { "content-type": null },
      { date: null },
      { date: "not a date" },
      { date: new Date(at(1) - 3000).toUTCString() },
      { date: new Date(at(1) + 2000).toUTCString() },
      { age: "5" },
    ].map((headers) => reply(1, catalog(), headers)),
    ...[
      { status: 206 },
      { status: 304 },
      { redirected: true },
      { body: null },
      { body: [Buffer.from("[")] },
      { body: [Buffer.from([0xff, 0x80])] },
      { body: [Buffer.alloc(4 * 1024 * 1024), Buffer.from("x")] },
    ].map((extra) => reply(1, catalog(), {}, extra)),
    reply(1, catalog(97000, { sku: "lamp" })),
    reply(1, catalog(97000, { id: 12 })),
    reply(1, [catalog()[0]]),
    reply(1, [product(11, "COAT", 98000), product(21, "LAMP", 97000)]),
    reply(1, catalog(97000, { is_on_backorder: true })),
    reply(1, catalog(97000, { is_purchasable: false })),
  ];
  for (const value of responses)
    await assert.rejects(run(["poll", dir], async () => value, clock(at(1))));
  await assert.rejects(
    run(
      ["poll", dir],
      async () => {
        throw Error("temporary");
      },
      clock(at(1)),
    ),
  );
  assert.deepEqual(fs.readdirSync(dir), ["00.json"]);
  assert.deepEqual(fs.readFileSync(path.join(dir, "00.json")), raw);
  assert.equal(JSON.parse(await poll(dir, 1))[3], 1);
});
test("No enrollment on a sold-out item, a clock rollback, or expiry during collection or immediately before saving", async (t) => {
  const dir = root(t);
  await assert.rejects(
    run(args(dir), async () => reply(0, catalog(110000, { is_in_stock: false })), clock(base)),
  );
  for (const times of [
    [base, base - 1],
    [base, at(1)],
    [base, base + 50, base - 1],
    [base, base + 50, base + 49],
    [base, base + 1, at(1)],
  ]) {
    await assert.rejects(
      run(
        args(dir),
        async () => reply(0),
        () => times.shift(),
      ),
    );
    assert.equal(fs.existsSync(dir), false);
  }
  await start(dir);
  const ticks = [at(1), at(1) + 5, at(2) - 1, at(2)];
  await assert.rejects(
    run(
      ["poll", dir],
      async () => reply(1, catalog(90000)),
      () => ticks.shift(),
    ),
  );
  assert.equal(restore(dir).history.length, 2);
  const local = offline();
  await assert.rejects(run(["current", dir], local.fetch, clock(at(2))));
  local.check();
  assert.equal(JSON.parse(await poll(dir, 2))[3], 2);
});

test("Racing publishers compete for one immutable slot and a stop wins over an outstanding read", async (t) => {
  const dir = root(t),
    local = offline();
  await start(dir);
  let finish;
  const delayed = () =>
    new Promise((resolve) => {
      finish = resolve;
    });
  const slow = run(["poll", dir], delayed, clock(at(1)));
  const fast = await poll(dir, 1, 90000);
  finish(reply(1, catalog(93000)));
  await assert.rejects(slow);
  assert.equal(await run(["current", dir], local.fetch, clock(at(1))), fast);
  assert.deepEqual(fs.readdirSync(dir).sort(), ["00.json", "01.json"]);
  const pending = run(["poll", dir], delayed, clock(at(2)));
  await run(["stop", dir], local.fetch, clock(at(2)));
  finish(reply(2, catalog(87000)));
  await assert.rejects(pending);
  assert.deepEqual(fs.readdirSync(dir).sort(), ["00.json", "01.json", "02.json"]);
  const final = restore(dir);
  assert.equal(final.stopped, true);
  assert.equal(final.history.length, 2);
  await assert.rejects(run(["current", dir], local.fetch, clock(at(2))));
  local.check();
});
test("Private state rejects links, permissive modes, missing slots, unrelated names and corrupted bytes before fetching", async (t) => {
  const dir = root(t),
    local = offline();
  await start(dir);
  await poll(dir, 1);
  const head = path.join(dir, "01.json"),
    baseFile = path.join(dir, "00.json"),
    other = path.join(path.dirname(dir), "holding");
  const reject = (p = dir) => assert.rejects(run(["poll", p], local.fetch, clock(at(2))));
  fs.chmodSync(dir, 0o750);
  await reject();
  fs.chmodSync(dir, 0o700);
  fs.chmodSync(head, 0o640);
  await reject();
  fs.chmodSync(head, 0o600);
  fs.symlinkSync(dir, other, "dir");
  await reject(other);
  fs.unlinkSync(other);
  fs.renameSync(head, other);
  fs.symlinkSync(other, head);
  await reject();
  fs.unlinkSync(head);
  fs.renameSync(other, head);
  fs.renameSync(baseFile, other);
  await reject();
  fs.renameSync(other, baseFile);
  const extra = path.join(dir, "readme.txt");
  fs.writeFileSync(extra, "extra", { mode: 0o600 });
  await reject();
  fs.unlinkSync(extra);
  const raw = fs.readFileSync(head, "utf8");
  for (const broken of [
    raw + "\n",
    raw.slice(1),
    raw.replace("97000", "97001"),
    "x".repeat(1024 * 1024 + 1),
  ]) {
    assert.notEqual(broken, raw);
    fs.writeFileSync(head, broken);
    await reject();
  }
  local.check();
  fs.writeFileSync(head, raw);
  assert.equal(restore(dir).history.length, 2);
});
test("A full 64-step history is still readable and can be stopped without silently rolling the cohort", async (t) => {
  const dir = root(t),
    local = offline();
  await start(dir);
  let last;
  for (let i = 1; i <= 63; i++) last = await poll(dir, i, 110000 - i);
  assert.equal(JSON.parse(last)[3], 63);
  assert.equal(await run(["current", dir], local.fetch, clock(at(63))), last);
  await assert.rejects(run(["poll", dir], local.fetch, clock(at(64))));
  assert.equal(restore(dir).history.length, 64);
  await run(["stop", dir], local.fetch, clock(at(64)));
  assert.equal(restore(dir).stopped, true);
  assert.equal(fs.readdirSync(dir).length, 65);
  local.check();
});
test("Demo remains entirely local and emits the bounds file without private state", async () => {
  const local = offline();
  const out = await run(["demo"], local.fetch, clock(base));
  const steps = JSON.parse(out);
  assert.equal(steps[0].file, null);
  assert.equal(steps.length, 5);
  for (const { file } of steps.slice(1)) assert.equal(JSON.parse(file)[0], "bounds-1");
  assert(!/https:|history|config/.test(out));
  local.check();
});
