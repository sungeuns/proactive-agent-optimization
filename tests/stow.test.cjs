"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const { plan, groups, readPublic } = require("../tools/stow.cjs");
const cli = require.resolve("../tools/stow.cjs");
const path = require.resolve("../examples/stow/public.json");
const text = fs.readFileSync(path, "utf8");
const snapshot = JSON.parse(text);
const scope = { issuer: "lab", zone: "63122", revision: 1, now: 150 };
const wants = [0, 1, 2, 3].map((i) => ({
  sku: "X0" + i,
  approved: i !== 3,
  anchor: 10001 + i,
  cap: 10000,
}));
const safe = { watch: [], now: [], fallback: ["X00", "X01", "X02"], denied: ["X03"] };
const expected = { watch: ["X00"], now: ["X01"], fallback: ["X02"], denied: ["X03"] };
const shared = [["X00", "X01"], ["X02"]];

test("A price equal to a local budget only nominates a fresh check", () => {
  const table = readPublic(text);
  assert.deepEqual(table, snapshot);
  assert.deepEqual(plan(table, scope, wants), expected);
  assert.deepEqual(groups(wants, 2), shared);
  assert.deepEqual(
    plan({ ...table, items: table.items.slice().reverse() }, scope, wants),
    expected,
  );
  assert.deepEqual(plan({ ...table, items: table.items.slice(0, 2) }, scope, wants), expected);
  assert.deepEqual(plan(table, scope, []), { watch: [], now: [], fallback: [], denied: [] });
  assert.deepEqual(groups([], 1), []);
  assert.deepEqual(
    plan(
      table,
      scope,
      wants.map((x) => ({ ...x, approved: false })),
    ),
    { watch: [], now: [], fallback: [], denied: ["X00", "X01", "X02", "X03"] },
  );
  assert.deepEqual(groups(wants.map((x) => ({ ...x, approved: false }))), []);
});

test("The reference cohort is atomic and uses the expected revision at the exact clock boundaries", () => {
  for (const now of [100, 199])
    assert.deepEqual(plan(snapshot, { ...scope, now }, wants), expected);
  for (const delta of [
    { now: 99 },
    { now: 200 },
    { now: 201 },
    { issuer: "store" },
    { zone: "04524" },
    { revision: 2 },
  ]) {
    assert.deepEqual(plan(snapshot, { ...scope, ...delta }, wants), safe);
  }
  for (const patch of [
    { issuer: "other" },
    { zone: "00000" },
    { quantity: 2 },
    { currency: "JPY" },
    { revision: 2 },
    { kind: "cart" },
    { from: 150, until: 150 },
    { from: -0 },
    { until: "200" },
    { coupon: "new" },
    { items: [] },
    { items: [null] },
    { items: [...snapshot.items, snapshot.items[0]] },
  ]) {
    assert.deepEqual(plan({ ...snapshot, ...patch }, scope, wants), safe);
  }
  for (const bad of [null, undefined, false, {}, [], { items: Array(10) }, { items: [null, null] }])
    assert.deepEqual(plan(bad, scope, wants), safe);
  for (const key of Object.keys(snapshot)) {
    const copy = { ...snapshot };
    delete copy[key];
    assert.deepEqual(plan(copy, scope, wants), safe);
  }
});

test("A mixed or corrupt row voids the version even if the row belongs to an unrelated item", () => {
  const other = snapshot.items[3];
  const corrupt = (row) =>
    assert.deepEqual(
      plan({ ...snapshot, items: [...snapshot.items.slice(0, 3), row] }, scope, wants),
      safe,
    );
  for (const key of Object.keys(other)) {
    const row = { ...other };
    delete row[key];
    corrupt(row);
  }
  for (const patch of [
    { revision: 2 },
    { zone: "12345" },
    { quantity: 2 },
    { shipping: null },
    { fees: -1, total: 10003 },
    { stock: "available" },
    { stock: 1 },
    { total: 10005 },
    { sku: "" },
    { sku: "X00" },
    { sku: "x00" },
    { sku: "X03\n" },
    { basketTotal: 40000 },
    { discount: 0 },
  ]) {
    corrupt({ ...other, ...patch });
  }
  for (const value of [-0, -1, 1.5, 1e12, false, true, null, NaN, Infinity, "1", {}, []]) {
    for (const k of ["unit", "shipping", "fees", "total"]) corrupt({ ...other, [k]: value });
  }
  const accessor = { ...other };
  Object.defineProperty(accessor, "fees", {
    get() {
      assert.fail("no data access");
    },
  });
  corrupt(accessor);
  assert.deepEqual(plan({ ...snapshot, items: Array(1) }, scope, wants), safe);
});

test("Independent tiny total comparisons preserve local-only decisions and stable batch contents", () => {
  let n = 0;
  for (const unit of [0, 1, 2, 3])
    for (const shipping of [0, 1, 2])
      for (const fees of [0, 1])
        for (const stock of [false, true])
          for (const approved of [false, true])
            for (const anchor of [null, 0, 1, 2, 3, 4, 5, 6, 7])
              for (let cap = 0; cap <= 7; cap++) {
                const sku = "X04",
                  total = unit + shipping + fees;
                const requests = [{ sku, approved, anchor, cap }];
                const row = { sku, unit, shipping, fees, total, stock };
                const output = plan({ ...snapshot, items: [row] }, scope, requests);
                const trusted = stock && anchor !== null && anchor - cap >= 1;
                const now = approved && trusted && total - cap <= 0;
                const watch = approved && trusted && anchor - total === 0;
                assert.equal(output.now.length, Number(now));
                assert.equal(output.watch.length, Number(watch));
                assert.equal(output.denied.length, Number(!approved));
                assert.equal(output.fallback.length, Number(approved && !now && !watch));
                assert.deepEqual(Object.values(output).flat(), [sku]);
                assert.deepEqual(groups(requests), approved ? [[sku]] : []);
                n++;
              }
  assert.equal(n, 6912);
});

test("Groups have only approved codes, with no dependency on budget, anchor, stock or outcome", () => {
  for (let mask = 0; mask < 256; mask++) {
    const list = Array.from({ length: 8 }, (_, i) => ({
      sku: "X0" + (7 - i),
      approved: Boolean(mask & (1 << i)),
      anchor: 10004,
      cap: 1,
    }));
    const sequence = list.filter((x) => x.approved).map((x) => x.sku);
    const altered = list.map((x, i) => ({ ...x, cap: 999999999999, anchor: i % 2 ? null : 0 }));
    for (const width of [1, 2, 3, 4, 7, 8, 16, 10000]) {
      const output = groups(list, width);
      assert.deepEqual(output.flat(), sequence);
      assert.equal(output.length, Math.ceil(sequence.length / width));
      assert(output.every((g, i) => g.length === Math.min(width, sequence.length - width * i)));
      assert.deepEqual(groups(altered, width), output);
    }
  }
});

test("No partial consent survives a malformed local batch", () => {
  const reject = (w) => {
    assert.throws(() => plan(snapshot, scope, w));
    assert.throws(() => groups(w));
  };
  for (const list of [{}, null, Array(1), Array(10001), [null], [...wants, wants[3]]]) reject(list);
  for (const part of [
    { approved: 1 },
    { sku: "X00" },
    { sku: " bad " },
    { sku: "X2\n" },
    { anchor: undefined },
    { cap: null },
    { cap: "1" },
    { cap: 1e12 },
    { anchor: -0 },
    { anchor: 1.2 },
    { email: "secret" },
  ]) {
    reject([...wants.slice(0, 3), { ...wants[3], ...part }]);
  }
  for (const context of [
    null,
    {},
    { ...scope, id: 1 },
    { ...scope, issuer: "LAB" },
    { ...scope, revision: 0 },
    { ...scope, now: "150" },
    { ...scope, zone: 63122 },
  ]) {
    assert.throws(() => plan(snapshot, context, wants));
  }
  for (const width of [0, -1, 10001, 1.5, "4", NaN, null]) {
    assert.throws(() => plan(snapshot, scope, wants, width));
    assert.throws(() => groups(wants, width));
  }
});

test("Browser script agrees with the Node implementation without a file or network API", () => {
  const context = vm.createContext({});
  vm.runInContext(fs.readFileSync(cli, "utf8"), context);
  const api = context.OfferWatchStow;
  assert(Object.isFrozen(api));
  const roundTrip = (value) => JSON.parse(JSON.stringify(value));
  const table = api.readPublic(text);
  assert.deepEqual(roundTrip(api.plan(table, scope, wants)), expected);
  assert.deepEqual(roundTrip(api.groups(wants, 2)), shared);
});

test("Invalid JSON never echoes private fields, the CLI example needs no file", (t) => {
  for (const bad of [
    text
      .replace('"lab"', '"private-secret"')
      .replace('"revision": 1', '"revision": 1,"revision": 1'),
    text.replace('"fees":0', '"fees":0.0'),
    text.replace('"unit":9700', '"unit":97e2'),
    text.replace('"sku":"X00"', '"sku":"X01"'),
    text.replace('"stock":true', '"stock":true,"cap":12345'),
    '"private-secret"',
    null,
    "",
    "[]",
    "{",
    " ".repeat(2000001),
  ]) {
    assert.throws(
      () => readPublic(bad),
      (e) => !e.message.includes("private"),
    );
  }
  const filePath = require("node:path");
  const folder = fs.mkdtempSync(filePath.join(require("node:os").tmpdir(), "stow-cli-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  function run(...args) {
    const out = ["stdout", "stderr"].map((name) => filePath.join(folder, name));
    const descriptors = out.map((file) => fs.openSync(file, "w", 0o600));
    try {
      const child = spawnSync(process.execPath, [cli, ...args], {
        env: {},
        stdio: ["ignore", ...descriptors],
        timeout: 5000,
      });
      assert.ifError(child.error);
      const [stdout, stderr] = out.map((file) => fs.readFileSync(file, "utf8"));
      return { status: child.status, stdout, stderr };
    } finally {
      descriptors.forEach((fd) => fs.closeSync(fd));
    }
  }
  assert.deepEqual(JSON.parse(run().stdout), { local: expected, public: shared });
  assert.deepEqual(JSON.parse(run("--allow-local", path).stdout), { rows: 4, inStock: 3 });
  for (const args of [
    [path],
    ["--allow-local", "private-secret"],
    ["--allow-local", cli],
    ["--allow-local", path, "12345"],
  ]) {
    const r = run(...args);
    assert.equal(r.status, 1);
    assert.equal(r.stdout, "");
    assert.doesNotMatch(r.stderr, /private|12345|\//);
  }
});
