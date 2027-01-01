"use strict";
// Compare the existing readers against the same mapper rows. Never contact Google.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const W = require("../tools/when.js");
const L = require("../tools/launch.js");
const M = require("../tools/mixed.js");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "one" };
const origin = "https://offerwatch.invalid";
const language = "en";
function whole(products, now) {
  try {
    return W.importRows(JSON.stringify({ products }), "json", now, scope);
  } catch {
    return null;
  }
}
function inspect(d) {
  const source = JSON.stringify({ products: d.products }),
    saved = JSON.stringify(d.admin),
    query = { source, kind: "json", scope, created: d.at, identity: "woo", saved, origin, language };
  const baseline = whole(d.products, d.at);
  const timed = [];
  for (const [i, product] of d.products.entries()) {
    const row = whole([product], d.at);
    if (row) timed.push(i + 1);
  }
  const checked = L.audit({ ...query, label: scope.country, now: d.at });
  const result = M.inspect(query);
  const release = M.publish(result, { approved: true, confirmed: true });
  assert.throws(() => M.publish(result, { approved: true }));
  assert.throws(() => M.publish(result, { confirmed: true, approved: false }));
  const identity = M.inspect({ ...query, identity: "same", saved: null });
  // Order is immaterial. Check the same schedule after reversing both sources.
  const reversed = M.inspect({
    ...query,
    source: JSON.stringify({ products: d.products.slice().reverse() }),
    saved: JSON.stringify(d.admin.slice().reverse()),
  });
  assert.deepEqual(reversed.windows.slice().reverse(), result.windows);
  const pair = W.review(release, {
    scope,
    created: d.at,
    registeredAt: d.at,
    items: result.windows.map((x) => x[0]),
    approved: true,
    until: d.at + 3 * 86400,
    reserve: 1,
    budget: 1,
    slots: [...new Set(result.windows.map((x) => x[1]))].sort((a, b) => a - b),
  });
  const mapped = checked.approved
    .filter(({ number }) => timed.includes(number))
    .map(({ number, sku }) => {
      const term = d.products[number - 1].productAttributes.salePriceEffectiveDate;
      return [sku, L.time(term.startTime), L.time(term.endTime)];
    });
  assert.deepEqual(result.windows, mapped);
  assert.equal(release, JSON.stringify({ v: "when-1", scope, created: d.at, windows: mapped }));
  assert.equal(result.included.length + result.held.length, d.products.length);
  // Re-extract the cleanly paired subset under the unmodified old importer.
  // It can keep an interval but still returns Google offer IDs, not SKUs.
  const selected = result.included.map((x) => d.products[x.number - 1]);
  const filtered = whole(selected, d.at);
  assert(filtered);
  // Isolate one unrelated regular-price row, holding every scheduled row fixed.
  const regular = d.products.find((x) => x.offerId === "gla_" + d.live.regular.id);
  assert(regular);
  assert.equal(whole([...selected, regular], d.at), null);
  for (const products of [selected, [...selected, regular]]) {
    const subset = M.inspect({ ...query, source: JSON.stringify({ products }) });
    assert.deepEqual(subset.windows, result.windows);
  }
  const visible = result.windows.map(([sku]) => sku);
  return {
    all: baseline,
    timed,
    legacy: checked.approved.map((x) => x.number),
    filtered: filtered.map((x) => x[0]),
    direct: identity.windows.length,
    included: result.included.map((x) => x.number),
    held: result.held,
    windows: result.windows,
    releaseBytes: Buffer.byteLength(release),
    originalBytes: Buffer.byteLength(source),
    adminBytes: Buffer.byteLength(saved),
    visible,
    oneRead: pair.times,
    oneReadCovers: pair.covered,
  };
}
function measure(trial) {
  const out = {};
  for (const [k, d] of Object.entries(trial.phases)) out[k] = inspect(d);
  return out;
}
if (require.main === module) {
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  process.stdout.write(JSON.stringify(input.map(measure)));
}
module.exports = { inspect, measure };
