"use strict";

// Response-body accounting only. The survey replay did not transfer these
// WooCommerce responses. No store, network or local browser is required.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const root = path.join(__dirname, "../results");
const out = path.join(root, "postage-cost.json");
const pins = {
  "postage-history": "8e6dbd477d3d75cce2d4a92075daf561332949cb9a0daac19f972a986987a362",
  "measured/postage-store": "b460645a8fb681885119b1d67095a4a4279d062980c64d1bdc988378fee8dc98",
  "postage-live": "2e9636526bcb64c3f51a8758711d15eb2ca9a1462369e7fb81f0fa2e6f63f85c",
};
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const round = (x) => Number(x.toFixed(4));
const width = (x) => Buffer.byteLength(x, "utf8");
function read(key) {
  const b = fs.readFileSync(path.join(root, key + ".json"));
  assert.equal(createHash("sha256").update(b).digest("hex"), pins[key]);
  return JSON.parse(b);
}

function units(source, live) {
  const scenes = Object.values(source.scenes);
  assert.equal(scenes.length, 8);
  assert.equal(live.pin, pins["measured/postage-store"]);
  const carts = [],
    price = [],
    terms = [];
  const plain = "id\tprice\tavailability",
    extra = "\tshipping\tfree_shipping_threshold";
  for (const { now, decision, carts: active } of scenes) {
    assert.equal(active.length, 3);
    const settings = now.local.settings;
    const method = (id) => settings.methods.find((m) => m.enabled && m.method_id === id).settings;
    const flat = method("flat_rate"),
      threshold = method("free_shipping").min_amount.value;
    const offers = [plain],
      joined = [plain + extra];
    for (const [i, [id, sku, unit]] of now.api.entries()) {
      const rec = active[i],
        product = settings.products[i];
      assert.equal(rec.item, id);
      assert.equal(product.sku, sku);
      assert.ok(Number.isSafeInteger(rec.bytes) && rec.bytes > 0);
      carts.push(rec.bytes);
      const item = sku + "\t" + unit + " KRW\tin_stock";
      const k = product.shipping_class_id;
      const fee =
        Number(flat.cost.value) + Number(flat[k ? "class_cost_" + k : "no_class_cost"].value);
      offers.push(item);
      joined.push(item + "\tKR:::" + fee + " KRW\tKR:" + threshold + " KRW");
    }
    price.push(width(offers.join("\n")));
    terms.push(width(joined.join("\n")));
    assert.equal(price.at(-1), decision.sizes.priceTsv);
    assert.equal(terms.at(-1), decision.sizes.termsTsv);
  }
  const t = live.tally;
  assert.equal(carts.length, live.activeCarts);
  assert.equal(sum(carts) / carts.length, t.priceTsv.cartBytes / t.priceTsv.attempts);
  assert.equal(sum(price) * live.orders, t.priceTsv.publicBytes);
  assert.equal(sum(terms) * live.orders, t.termsTsv.publicBytes);
  const avg = (xs) => sum(xs) / xs.length;
  const size = (header, bundle) => ({ header, three: bundle });
  return {
    n: carts.length,
    cart: avg(carts),
    min: Math.min(...carts),
    max: Math.max(...carts),
    price: size(width(plain), avg(price)),
    full: size(width(plain + extra), avg(terms)),
    added: size(width(extra), avg(terms) - avg(price)),
  };
}

function perFile(unit, rows, overhead = 0) {
  assert.ok(Number.isInteger(rows) && rows > 0 && overhead >= 0);
  return unit.header + (rows * (unit.three - unit.header)) / 3 + overhead;
}
function cost(run, cart, fee) {
  const bytes = run.checks * cart + run.reads * fee;
  return {
    bytes: round(bytes),
    perFirst: round(bytes / run.within),
    perAny: round(bytes / run.any),
  };
}
// Strict improvement: equality still costs as much as the baseline.
function bound(before, after, cart, metric = null) {
  const a = metric ? before[metric] : 1,
    b = metric ? after[metric] : 1;
  const coefficient = after.reads * a - before.reads * b;
  assert.ok(coefficient > 0);
  return ((before.checks * b - after.checks * a) * cart) / coefficient;
}
function maxRows(unit, budget, overhead) {
  return Math.max(
    0,
    Math.ceil(((budget - overhead - unit.header) * 3) / (unit.three - unit.header)) - 1,
  );
}
// Sensitivity only: group existing active price candidates at each requested
// shop. This is a hypothetical payload, not a log of actual store exports.
function grouped(history, u, runs) {
  const h = require("./postage_history.cjs"),
    panels = h.unpack(history.panels);
  const result = {};
  for (const [key, mode] of [
    ["current", "current"],
    ["shared", "shopChanged"],
  ]) {
    const sizes = [];
    for (const rows of Object.values(panels)) {
      const { found } = h.simulate(rows, 10, true, 100, mode);
      for (let d = 0; d < 14; d++) {
        const n = new Map(),
          requested = new Set();
        rows.forEach((row, i) => {
          if ((found[i] >= 0 && found[i] < d) || !(row.price10 & (1 << d))) return;
          n.set(row.shop, (n.get(row.shop) || 0) + 1);
          if (mode === "current" || row.changed & (1 << d)) requested.add(row.shop);
        });
        for (const id of requested) sizes.push(n.get(id));
      }
    }
    assert.equal(sizes.length, runs[key].reads);
    const entry = (result[key] = {
      files: sizes.length,
      rows: sum(sizes),
      mean: round(sum(sizes) / sizes.length),
      max: Math.max(...sizes),
      above3: sizes.filter((n) => n > 3).length,
    });
    for (const form of ["added", "full"]) {
      const average =
        perFile(u[form], 1) +
        ((u[form].three - u[form].header) / 3) * (entry.rows / entry.files - 1);
      entry[form] = { meanBytes: round(average), ...cost(runs[key], u.cart, average) };
    }
  }
  return result;
}
function build() {
  const live = read("postage-live"),
    history = read("postage-history");
  const u = units(read("measured/postage-store"), live);
  const { price, current, shopChanged } = history.cells["10_relaxed_100"].all.runs;
  const compact = ({ checks, reads, within, any }) => ({ checks, reads, within, any });
  const runs = { price: compact(price), current: compact(current), shared: compact(shopChanged) };
  const thresholds = {};
  for (const [label, before, after] of [
    ["priceCurrent", price, current],
    ["priceShared", price, shopChanged],
    ["sharedCurrent", shopChanged, current],
  ]) {
    thresholds[label] = {};
    for (const key of [null, "within", "any"]) {
      const ceiling = bound(before, after, u.cart, key);
      thresholds[label][key || "total"] = {
        ceiling: round(ceiling),
        maxRowsAdded: maxRows(u.added, ceiling, 0),
        maxRowsFull: maxRows(u.full, ceiling, 0),
      };
    }
  }
  const combinations = {};
  for (const rows of [1, 3, 5, 6, 10, 30, 100]) {
    const group = (combinations[rows] = {});
    for (const [label, overhead] of [
      ["joined", 0],
      ["separate", 0],
      ["separate300", 300],
      ["separate1000", 1000],
    ]) {
      const fee = perFile(label === "joined" ? u.added : u.full, rows, overhead);
      const entry = (group[label] = { file: round(fee), fractionOfCart: round(fee / u.cart) });
      for (const [mode, r] of Object.entries(runs)) entry[mode] = cost(r, u.cart, fee);
    }
  }
  const allFiles = sum(Object.values(history.groups)) * history.days;
  const broadcast = {
    reads: allFiles,
    ...cost({ ...current, reads: allFiles }, u.cart, u.added.three),
  };
  const uniformOverhead = [0, 300, 1000].map((bytes) => {
    const cart = u.cart + 3 * bytes,
      file = u.full.three + bytes;
    return {
      bytes,
      price: cost(price, cart, 0),
      current: cost(current, cart, file),
      shared: cost(shopChanged, cart, file),
    };
  });
  return {
    pins,
    units: { ...u, cart: round(u.cart) },
    runs,
    thresholds,
    totalShare: round(((price.checks - current.checks) / current.reads) * 100),
    lowHighCartThreshold: [u.min, u.max].map((c) => round(bound(price, current, c))),
    combinations,
    activeRows: grouped(history, u, runs),
    broadcast,
    uniformOverhead,
  };
}
if (require.main === module) {
  const data = build();
  if (process.argv.length === 3 && process.argv[2] === "--record")
    fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  else {
    assert.equal(process.argv.length, 2);
    assert.deepEqual(data, JSON.parse(fs.readFileSync(out)));
  }
  console.log("Bytes per shop update", data.thresholds);
}
module.exports = { out, build, bound, perFile, maxRows, cost, units };
