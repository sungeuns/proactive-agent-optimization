"use strict";
const { readFileSync } = require("node:fs");
const C = require("../tools/roster.cjs");
const B = require("../tools/bookmark.cjs");
const assert = require("node:assert/strict");
const { op, input, grant, data, native, receipts } = B.parse(
  readFileSync(0, "utf8"),
);
const now = Math.floor(Date.now() / 1000);
function run() {
  if (op === "publish")
    return C.run(JSON.stringify({ action: "publish", input }), now);
  if (op === "register") {
    assert.ok(
      B.plan(grant.items) &&
        grant.authorized &&
        now < grant.end &&
        native.every((x) => x === false),
    );
    return { grant, state: "watching" };
  }
  if (!grant.authorized || now >= grant.end) return {};
  const o = B.parse(data.roster);
  const { eligible, ...blind } = o;
  const json = B.parse(data.json);
  assert.deepEqual(data.plain, blind);
  assert.deepEqual(json, blind);
  assert.deepEqual(data.table, o);
  assert.deepEqual(
    native,
    grant.items.map((r) => eligible.includes(r.id)),
  );
  const rank = (packet, mask) =>
    packet.rows
      .map(([id, sku, path, price, fee], i) => ({
        id,
        sku,
        fee,
        total: price - packet.amount + fee,
        active: !mask || mask[i],
      }))
      .filter((r) => r.active && r.total <= grant.budget)
      .sort((a, b) => a.total - b.total || a.id - b.id)[0];
  const compare = {
    plain: rank(data.plain),
    json: rank(json),
    direct: rank(o, native),
  };
  const snapshots = { table: data.table, roster: o };
  if (op === "choose") {
    const result = {};
    for (const [k, r] of Object.entries(compare)) result[k] = r.id;
    for (const [k, packet] of Object.entries(snapshots)) {
      const picked = C.choose(grant, packet, now);
      assert.equal(picked.state, "verify");
      result[k] = picked.id;
    }
    return result;
  }
  assert.equal(op, "confirm");
  const entries = {};
  for (const [k, p] of Object.entries(compare)) {
    const r = receipts[k],
      q = r.cart;
    if (q.status === "coupon_rejected") continue;
    assert.ok(
      r.check === grant.check &&
        r.id === p.id &&
        r.seq === o.seq &&
        r.label === grant.label &&
        r.checked >= o.read &&
        now >= r.checked &&
        now - r.checked < 5 &&
        now < o.until &&
        o.seq > grant.after &&
        q.status === "ready" &&
        q.sku === p.sku &&
        q.currency === "KRW" &&
        q.decimals === 0 &&
        q.tax === 0 &&
        q.count === 1 &&
        q.coupon_applied &&
        q.discount === grant.discount &&
        q.shipping === p.fee &&
        q.total === p.total,
    );
    entries[k] = { sku: q.sku, total: q.total };
  }
  for (const [k, packet] of Object.entries(snapshots)) {
    const result = C.confirm(grant, packet, receipts[k], now);
    assert.equal(result.state, "matched");
    entries[k] = { sku: result.sku, total: result.total };
  }
  return entries;
}
console.log(JSON.stringify(run()));
