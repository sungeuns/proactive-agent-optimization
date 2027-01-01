"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { gzipSync, gunzipSync } = require("node:zlib");
const A = require("../tools/aisle.js");
const agent = require("../tools/aisle_agent.cjs");

const csv = readFileSync(join(__dirname, "../examples/twin/pricewindow-third.csv"), "utf8");
const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
const spec = { scope, parts: 4, step: 2, observedAt: 200, validUntil: 300 };
const prepared = A.prepare(csv, { ...spec, approved: true });
const { text } = prepared;
const expected = { ...spec, bytes: 512 };
const config = {
  scope,
  item: "LAMP",
  localId: "private",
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
const items = ["PENCIL", "LAMP", "BAG", "LAMP"];
const view = agent.whole(spec, items, text);
const whole = {
  status: 200,
  headers: { "content-length": "512" },
  text,
};
function partial(i) {
  return {
    status: 206,
    headers: {
      "content-length": "128",
      "content-encoding": "identity",
      "content-range": `bytes ${128 * i}-${128 * i + 127}/512`,
    },
    text: text.slice(128 * i, 128 * (i + 1)),
  };
}
function quote(task, change = {}) {
  return {
    ...scope,
    forTask: task,
    step: 2,
    item: "LAMP",
    available: true,
    quantity: 1,
    observedAt: 221,
    price: "98000",
    extra: "2000",
    total: "100000",
    ...change,
  };
}
function catalog(change = {}) {
  return A.create({ ...spec, approved: true, prices: prepared.prices, ...change });
}

test("Shopify export requires approval and exposes only eligible SKU and normalized price", () => {
  for (const approved of [undefined, false, 1, "true"]) {
    assert.throws(() => A.prepare(csv, { ...spec, approved }));
    assert.throws(() => catalog({ approved }));
  }
  const dirty = csv
    .replace("98000", "98000.00")
    .replace("shopify,3,DENY", "shopify,0,DENY")
    .replace("glass,TRUE", "glass,FALSE");
  const result = A.prepare(dirty, { ...spec, approved: true, localId: "private" });
  assert.deepEqual(
    [result.total, result.count, result.reasons.inventory, result.reasons.unlisted],
    [10, 8, 1, 1],
  );
  assert.doesNotMatch(result.text, /DESK|GLASS|private|lamp|스탠드|기본|shopify|DENY|98000\.00/);
  assert.ok(result.text.includes('["LAMP","98000"]'));
  assert.throws(() => A.prepare(csv.replaceAll(",TRUE,", ",FALSE,"), { ...spec, approved: true }));
  assert.deepEqual(
    A.read(text).prices.map(([sku]) => sku),
    ["KETTLE", "MAT", "DESK", "BAG", "GLASS", "LAMP", "RUG", "BOTTLE", "PENCIL", "PILLOW"],
  );
});

test("ASCII FNV-1a vectors, exact line size, ordering and independent empty partitions", () => {
  assert.deepEqual(
    [1, 4, 16, 64, 256].map((k) => A.group("1-2", k)),
    [0, 3, 14, 56, 227],
  );
  assert.equal(text, catalog({ prices: prepared.prices.slice().reverse() }));
  assert.equal(Buffer.byteLength(text), 512);
  assert.ok(
    text
      .slice(0, -1)
      .split("\n")
      .every((s) => s.length === 127),
  );
  for (const parts of [1, 4, 16, 64, 256]) {
    const blank = catalog({ parts, prices: [] });
    assert.deepEqual(A.read(blank), { ...spec, parts, prices: [] });
    assert.equal(A.blocks(blank).length, parts);
    assert.equal(blank.length % (64 * parts), 0);
  }
  const usd = { ...scope, country: "US", currency: "USD" };
  assert.throws(() => catalog({ scope: usd, prices: [["ID", "1.2"]] }));
  assert.deepEqual(A.read(catalog({ scope: usd, prices: [["ID", "1.20"]] })).prices, [
    ["ID", "1.20"],
  ]);
  for (const prices of [
    [
      ["X", "1"],
      ["x", "2"],
    ],
    [["X", "0"]],
    [["X", "1.00"]],
    [["X", 1]],
    [["상품", "100"]],
    [["X", "01"]],
    [["X", "1", "name"]],
    [["../x", "1"]],
  ])
    assert.throws(() => catalog({ prices }));
  for (const change of [
    { parts: 8 },
    { step: -1 },
    { validUntil: 200 },
    { observedAt: 0.5 },
    { scope: { ...scope, country: "kr" } },
    { scope: { ...scope, customer: "x" } },
  ])
    assert.throws(() => catalog(change));
});

test("reject row substitution, unsorted contents, trailing bytes and mixed epochs", () => {
  const source = A.blocks(text)[2].text;
  const parsed = JSON.parse(source);
  assert.throws(() => A.piece(spec, 2, source + " "));
  assert.throws(() => A.piece(spec, 3, source));
  assert.throws(() => A.piece(spec, 2, source.replace("LAMP", "DESK")));
  parsed[10].reverse();
  assert.throws(() => A.piece(spec, 2, JSON.stringify(parsed)));
  for (const broken of [
    text.slice(0, -1),
    text + "\n",
    text.replace("  ", " \t"),
    text.slice(0, 128) + catalog({ step: 3 }).slice(128),
    text.slice(0, 128) + text.slice(256, 384) + text.slice(128, 256) + text.slice(384),
  ])
    assert.throws(() => A.read(broken));
});

test("group permission is separate from watch approval, deduplicated and never inferred", () => {
  const p = (groupApproved, ids = items) => A.plan({ ...expected, items: ids, groupApproved });
  assert.deepEqual(p(true), [
    { index: 2, range: "bytes=256-383" },
    { index: 3, range: "bytes=384-511" },
  ]);
  assert.deepEqual(agent.files(spec, items, true), ["part-02.json.gz", "part-03.json.gz"]);
  assert.equal(A.name(256, 3), "part-003.json.gz");
  const all = [{ index: null, range: null }];
  assert.deepEqual(p(true, ["DESK", "LAMP", "PENCIL", "MAT"]), all);
  for (const value of [undefined, false, 1, "yes"]) {
    assert.deepEqual(p(value), all);
    assert.equal(agent.files(spec, ["LAMP"], value).length, 4);
    assert.throws(() => agent.ranges(expected, ["LAMP"], value, [partial(2)]));
    assert.throws(() => agent.watch({ ...config, approved: value }));
  }
  assert.throws(() => p(true, []));
  assert.throws(() => agent.watch({ ...config, priceOnly: false }));
  for (const bytes of [0, 511, 16 * 1024 * 1024 + 256])
    assert.throws(() => A.plan({ ...expected, bytes, items, groupApproved: true }));
});

test("HTTP range validation, complete-200 fallback and exact local projection", () => {
  const a = partial(2),
    b = partial(3);
  const read = (...replies) => agent.ranges(expected, items, true, replies);
  assert.deepEqual(view, { step: 2, observedAt: 200, validUntil: 300, matched: 3, requested: 3 });
  for (const v of [
    read(a, b),
    read(whole),
    read(a, whole),
    agent.ranges(expected, items, false, [whole]),
  ]) {
    assert.deepEqual(v, view);
    assert.equal(agent.watch(config).observe(v, 220).task.price, "98000");
  }
  for (const bad of [
    [],
    [a],
    [b, a],
    [a, a],
    [whole, b],
    [a, b, b],
    [{ ...a, status: 200 }],
    [{ ...whole, status: 304 }],
    [{ ...whole, text: text.slice(1) }],
    [{ ...a, text: a.text.slice(1) }, b],
    [{ ...a, text: b.text }, b],
  ])
    assert.throws(() => read(...bad));
  for (const headers of [
    { "content-length": "127" },
    { "content-encoding": "gzip" },
    { "content-range": "bytes 255-382/512" },
    { "content-range": "bytes 256-383/513" },
    { "content-range": undefined },
  ])
    assert.throws(() => read({ ...a, headers: { ...a.headers, ...headers } }, b));
  assert.throws(() =>
    read({ ...whole, headers: { ...whole.headers, "content-range": "bytes 0-511/512" } }),
  );
  assert.throws(() => agent.whole({ ...spec, observedAt: 201 }, items, text));
});

test("independently compressed files require the precise complete set and current scope", () => {
  const files = agent.pack(text);
  const two = "part-02.json.gz",
    three = "part-03.json.gz";
  const wanted = new Map([
    [two, files.get(two)],
    [three, files.get(three)],
  ]);
  assert.equal(gunzipSync(files.get(two)).toString(), A.blocks(text)[2].text);
  assert.deepEqual(agent.unpack(spec, items, true, wanted), view);
  assert.deepEqual(agent.unpack(spec, items, false, files), view);
  assert.throws(() => agent.unpack(spec, items, true, files));
  assert.throws(() => agent.unpack(spec, items, false, wanted));
  assert.throws(() => agent.unpack(spec, items, true, new Map([[two, files.get(two)]])));
  for (const change of [{ step: 3 }, { validUntil: 301 }, { scope: { ...scope, edition: "two" } }]) {
    const mixed = new Map(wanted).set(two, agent.pack(catalog(change)).get(two));
    assert.throws(() => agent.unpack(spec, items, true, mixed));
  }
  for (const body of [
    files.get(three),
    files.get(two).subarray(0, -1),
    Buffer.alloc(0),
    gzipSync(Buffer.from([255])),
    gzipSync(A.blocks(text)[2].text + "\n"),
  ])
    assert.throws(() => agent.unpack(spec, items, true, new Map(wanted).set(two, body)));
});

test("a partial view belongs to its requested SKUs and cannot be copied or backdated", () => {
  assert.ok(Object.isFrozen(view));
  assert.throws(() => agent.watch(config).observe({ ...view }, 220));
  assert.throws(() => agent.watch({ ...config, item: "RUG" }).observe(view, 220));
  assert.throws(() =>
    agent.watch({ ...config, scope: { ...scope, store: "other" } }).observe(view, 220),
  );
  const absent = agent.whole(spec, ["LAMP"], catalog({ prices: [] }));
  assert.equal(agent.watch(config).observe(absent, 220).state, "quiet");
  assert.throws(() => agent.watch(config).observe(view, 199));
  assert.equal(agent.watch(config).observe(view, 290).state, "expired");
  assert.equal(agent.watch(config).observe(view, 300).state, "expired");
  assert.equal(agent.watch(config).observe(view, 600).state, "closed");
});

test("individual fresh and exact cart costs, one confirmation per watch", () => {
  const first = agent.watch(config),
    second = agent.watch({ ...config, localId: "second" });
  const { task } = first.observe(view, 220);
  const other = second.observe(view, 220).task;
  assert.ok(Object.isFrozen(task));
  assert.equal(second.accepts(task, quote(task), 221), false);
  for (const change of [
    { extra: "2001", total: "100001" },
    { extra: "1000" },
    { available: false },
    { quantity: 2 },
    { price: "97000", total: "99000" },
    { item: "RUG" },
    { step: 1 },
    { currency: "USD" },
    { observedAt: 219 },
    { observedAt: 222 },
    { forTask: other },
  ])
    assert.equal(first.accepts(task, quote(task, change), 221), false);
  assert.equal(first.accepts(task, quote(task), 221), true);
  assert.equal(first.accepts(task, quote(task), 222), false);
  assert.equal(second.accepts(other, quote(other), task.before), false);
  assert.equal(agent.watch(config, first.checkpoint()).observe(view, 222).state, "closed");
});

test("restarts discard old quotes, and later observations and opt-out revoke pending tasks", () => {
  const w = agent.watch(config);
  const { task } = w.observe(view, 220);
  const state = JSON.parse(JSON.stringify(w.checkpoint()));
  const next = agent.watch(config, state);
  assert.equal(next.observe(view, 221).state, "old");
  assert.equal(next.accepts(task, quote(task), 221), false);
  assert.throws(() => agent.watch({ ...config, item: "RUG" }, state));
  state.state[0] = 100;
  assert.throws(() => agent.watch(config, state));
  const later = { ...spec, step: 3, observedAt: 222, validUntil: 350 };
  const vanished = agent.whole(later, ["LAMP"], catalog({ ...later, prices: [] }));
  assert.equal(w.observe(vanished, 222).state, "quiet");
  assert.equal(w.accepts(task, quote(task, { observedAt: 223 }), 223), false);
  assert.equal(w.observe(view, 224).state, "old");
  const stop = agent.watch(config);
  const stopped = stop.observe(view, 220).task;
  stop.stop();
  assert.equal(stop.accepts(stopped, quote(stopped), 221), false);
  assert.equal(agent.watch(config, stop.checkpoint()).observe(vanished, 223).state, "closed");
  assert.equal(agent.sample().restored, "closed");
});

test("same-step regrouping or unrelated edits retain only the unchanged SKU's quote", () => {
  const first = agent.whole(spec, ["LAMP"], text);
  const current = agent.watch(config);
  const { task } = current.observe(first, 220);
  const regrouped = agent.ranges(expected, items, true, [partial(2), partial(3)]);
  assert.equal(current.observe(regrouped, 221).state, "old");
  const changedOther = agent.whole(spec, items, text.replace("87000", "87001"));
  assert.equal(current.observe(changedOther, 222).state, "old");
  assert.equal(current.accepts(task, quote(task, { observedAt: 223 }), 223), true);
  for (const changed of [text.replace("98000", "98001"), catalog({ prices: [] })]) {
    const watcher = agent.watch(config);
    const pending = watcher.observe(first, 220).task;
    assert.equal(watcher.observe(agent.whole(spec, items, changed), 221).state, "old");
    assert.equal(watcher.accepts(pending, quote(pending), 221), false);
    assert.equal(watcher.observe(first, 222).state, "old");
    assert.equal(watcher.accepts(pending, quote(pending), 222), false);
  }
});

test("a newer edition retires a live quote even if the exact code and price are reused", () => {
  const newer = { ...spec, scope: { ...scope, edition: "two" }, step: 3, observedAt: 221 };
  const switched = agent.whole(newer, items, catalog(newer));
  const w = agent.watch(config);
  const { task } = w.observe(view, 220);
  assert.throws(() => w.observe(switched, 220));
  assert.equal(w.observe(switched, 221).state, "closed");
  assert.equal(w.accepts(task, quote(task), 222), false);
  assert.equal(agent.watch(config, w.checkpoint()).observe(view, 223).state, "closed");
  for (const other of [
    { observedAt: 199 },
    { scope: { ...newer.scope, store: "other" } },
    { validUntil: 222 },
  ]) {
    const safe = agent.watch(config),
      changed = { ...newer, ...other };
    const pending = safe.observe(view, 220).task;
    assert.throws(() => safe.observe(agent.whole(changed, items, catalog(changed)), 222));
    assert.equal(safe.accepts(pending, quote(pending), 222), true);
  }
});
test("only an explicit empty publication can replace a fully unavailable catalog", () => {
  const unavailable = csv.replaceAll("shopify,3,DENY", "shopify,0,DENY");
  const next = { ...spec, step: 3, observedAt: 221, approved: true };
  assert.throws(() => A.prepare(unavailable, next));
  const opt = { ...next, allowEmpty: true };
  assert.throws(() =>
    A.prepare(csv.replaceAll("shopify,3,DENY", "shopify,0,DENY").replace("LAMP", "DESK"), opt),
  );
  const empty = A.prepare(unavailable, opt);
  assert.deepEqual(A.read(empty.text).prices, []);
  const w = agent.watch(config);
  const { task } = w.observe(view, 220);
  assert.equal(
    w.observe(agent.unpack(next, items, false, agent.pack(empty.text)), 221).state,
    "quiet",
  );
  assert.equal(w.accepts(task, quote(task), 222), false);
});

test("a declared daily publication verifies date, scope and exact expiry without a metadata fetch", () => {
  const start = Date.UTC(2026, 10, 16) / 1000;
  const cfg = { scope: { ...scope }, parts: 4, approved: true, utcDaily: true, groupApproved: true };
  const selected = ["LAMP"];
  const all = agent.pack(catalog({ step: start, observedAt: start, validUntil: start + 86400 }));
  const plan = agent.daily(cfg, selected, start + 1);
  assert.equal(plan.folder, "2026-11-16");
  assert.deepEqual(plan.names, ["part-02.json.gz"]);
  const part = new Map(plan.names.map((k) => [k, all.get(k)]));
  const next = agent.daily(cfg, selected, start + 86400);
  assert.equal(next.folder, "2026-11-17");
  assert.throws(() => next.read(part, start + 86400));
  for (const change of [{ utcDaily: false }, { approved: false }])
    assert.throws(() => agent.daily({ ...cfg, ...change }, selected, start));
  const common = agent.daily({ ...cfg, groupApproved: false }, selected, start);
  assert.equal(common.names.length, 4);
  assert.throws(() => common.read(part, start + 1));
  assert.equal(common.read(all, start + 1).matched, 1);
  for (const time of [-1, Date.UTC(2026, 10, 16), Infinity, NaN])
    assert.throws(() => agent.daily(cfg, selected, time));
  selected[0] = "DESK";
  cfg.scope.edition = "other";
  assert.equal(plan.read(part, start + 86399).matched, 1);
  assert.throws(() => plan.read(part, start));
  assert.throws(() => plan.read(part, start + 86400));
  for (const change of [
    { observedAt: start + 1 },
    { scope: cfg.scope },
    { validUntil: start + 86399 },
    { step: start + 1 },
  ]) {
    const wrong = agent.pack(
      catalog({ step: start, observedAt: start, validUntil: start + 86400, ...change }),
    );
    assert.throws(() => plan.read(new Map(plan.names.map((k) => [k, wrong.get(k)])), start + 5));
  }
});
