"use strict";
// The host provides a trusted, immutable publication and its exact expected
// timestamps. No networking, credentials, notifications or orders in this module.
const A = require("./aisle.js");
const price = require("./pricewindow_agent.cjs");
const { createHash } = require("node:crypto");
const { gzipSync, gunzipSync } = require("node:zlib");
const limit = 16 * 1024 * 1024;
const check = (v) => {
  if (!v) throw Error("승인한 매장, 회차, 상품과 응답 범위를 다시 확인하세요.");
};
const ids = new WeakMap();
function choose(spec, items, approved) {
  check(Array.isArray(items) && items.length > 0 && items.length <= 50000);
  const indexes = new Set();
  for (const sku of items) indexes.add(A.group(sku, spec.parts));
  return approved === true
    ? [...indexes].sort((a, b) => a - b)
    : Array.from({ length: spec.parts }, (_, i) => i);
}
function files(spec, items, approved) {
  return choose(spec, items, approved).map((i) => A.name(spec.parts, i));
}
function pack(text) {
  return new Map(A.blocks(text).map((x) => [x.name, gzipSync(x.text, { level: 6 })]));
}
// Optional explicit contract with a trusted publisher. Do not infer this from
// past timestamps. The host authenticates each downloaded file independently.
function daily({ scope, parts, approved, utcDaily, groupApproved }, items, now) {
  check(
    approved === true &&
      utcDaily === true &&
      Number.isSafeInteger(now) &&
      now >= 0 &&
      now < 253402300800,
  );
  check(Array.isArray(items) && items.length > 0 && items.length <= 50000);
  const step = now - (now % 86400);
  const spec = { scope: { ...scope }, parts, step, observedAt: step, validUntil: step + 86400 };
  const chosen = items.slice();
  const names = files(spec, chosen, groupApproved);
  const folder = new Date(step * 1000).toISOString().slice(0, 10);
  return Object.freeze({
    folder,
    names: Object.freeze(names),
    read(replies, receivedAt) {
      check(Number.isSafeInteger(receivedAt) && receivedAt >= now && receivedAt < spec.validUntil);
      return unpack(spec, chosen, groupApproved, replies);
    },
  });
}
// An incomplete view must never be usable as a full table by an unrelated watch.
function finish(spec, items, rows) {
  const { store, country, currency, edition } = spec.scope;
  const scope = { store, country, currency, edition };
  const { step, observedAt, validUntil } = spec;
  const allowed = new Set(items);
  const prices = rows.filter((r) => allowed.has(r[0]));
  const map = new Map(prices);
  check(
    map.size === prices.length &&
      new Set(prices.map((x) => x[0].toLowerCase())).size === prices.length,
  );
  // Changing a second watch cannot retire the first watch's valid quote.
  const forItem = (item) => {
    const data = JSON.stringify({
      v: 1,
      scope,
      step,
      observedAt,
      validUntil,
      from: step,
      kind: "full",
      prices: map.has(item) ? [[item, map.get(item)]] : [],
    });
    return price.read(data, { scope, step, pin: createHash("sha256").update(data).digest("hex") });
  };
  const result = Object.freeze({
    step,
    observedAt,
    validUntil,
    matched: prices.length,
    requested: allowed.size,
  });
  ids.set(result, { forItem, allowed, scope });
  return result;
}
function unpack(spec, items, approved, replies) {
  const keys = choose(spec, items, approved);
  check(replies instanceof Map && replies.size === keys.length);
  const rows = [];
  let remaining = limit;
  for (const i of keys) {
    const body = replies.get(A.name(spec.parts, i));
    check(Buffer.isBuffer(body) && body.length > 0 && body.length <= limit && remaining > 0);
    const raw = gunzipSync(body, { maxOutputLength: remaining });
    remaining -= raw.length;
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw);
    const part = A.piece(spec, i, text);
    check(rows.length + part.length <= 50000);
    for (const r of part) rows.push(r);
  }
  return finish(spec, items, rows);
}
function ranges(spec, items, approved, replies) {
  const requested = A.plan({ parts: spec.parts, bytes: spec.bytes, items, groupApproved: approved });
  check(Array.isArray(replies) && replies.length > 0 && replies.length <= requested.length);
  const rows = [];
  for (const [k, reply] of replies.entries()) {
    const result = A.receive({ ...spec, index: requested[k].index }, reply);
    if (result.all) {
      check(k === replies.length - 1);
      return finish(spec, items, result.prices);
    }
    check(rows.length + result.prices.length <= 50000);
    for (const r of result.prices) rows.push(r);
  }
  check(replies.length === requested.length);
  return finish(spec, items, rows);
}
function whole(spec, items, text) {
  return ranges({ ...spec, bytes: text.length }, items, false, [
    { status: 200, headers: { "content-length": String(text.length) }, text },
  ]);
}
function watch(settings, saved) {
  const w = price.watch(settings, saved),
    scope = { ...settings.scope },
    item = settings.item;
  return Object.freeze({
    ...w,
    observe(view, now) {
      const record = ids.get(view);
      check(record && record.allowed.has(item));
      // Only pass authenticated current publications here. A replacement
      // edition retires the previous meaning of this SKU, even on restart.
      if (record.scope.edition !== scope.edition) {
        const [, observed, clock] = w.checkpoint().state;
        check(["store", "country", "currency"].every((k) => record.scope[k] === scope[k]));
        check(
          Number.isSafeInteger(now) &&
            now >= clock &&
            view.observedAt >= observed &&
            view.observedAt <= now &&
            now < view.validUntil,
        );
        w.stop();
        return { state: "closed" };
      }
      return w.observe(record.forItem(item), now);
    },
  });
}
function sample() {
  const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
  const spec = { scope, step: 2, observedAt: 200, validUntil: 300, parts: 4 };
  const csv = require("node:fs").readFileSync(
    require("node:path").join(__dirname, "../examples/twin/pricewindow-third.csv"),
    "utf8",
  );
  const { text, count } = A.prepare(csv, { ...spec, approved: true });
  const compressed = pack(text),
    list = files(spec, ["LAMP"], true);
  const part = new Map(list.map((f) => [f, compressed.get(f)]));
  const result = unpack(spec, ["LAMP"], true, part);
  const config = {
    scope,
    item: "LAMP",
    localId: "example",
    registeredStep: 0,
    registeredAt: 0,
    price: "110000",
    ceiling: "100000",
    until: 600,
    reserve: 10,
    maxAge: 100,
    priceOnly: true,
    approved: true,
  };
  const w = watch(config);
  const { task } = w.observe(result, 220);
  check(task && task.price === "98000");
  const quote = {
    ...scope,
    forTask: task,
    step: 2,
    item: "LAMP",
    price: "98000",
    extra: "2000",
    total: "100000",
    available: true,
    quantity: 1,
    observedAt: 221,
  };
  check(w.accepts(task, quote, 221));
  check(watch(config, w.checkpoint()).observe(result, 222).state === "closed");
  return {
    count,
    parts: spec.parts,
    requested: list,
    bytes: part.get(list[0]).length,
    price: task.price,
    total: quote.total,
    restored: "closed",
  };
}
if (require.main === module) {
  if (process.argv.length === 3 && process.argv[2] === "demo")
    console.log(JSON.stringify(sample(), null, 2));
  else {
    console.error("node tools/aisle_agent.cjs demo");
    process.exitCode = 1;
  }
}
module.exports = { files, pack, unpack, ranges, whole, watch, sample, daily };
