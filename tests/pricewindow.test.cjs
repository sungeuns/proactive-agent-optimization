"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto");
const P = require("../tools/pricewindow.js"),
  A = require("../tools/pricewindow_agent.cjs");
const dir = path.resolve(__dirname, "../examples/twin");
const profile = path.join(dir, "pricewindow.json"),
  config = JSON.parse(fs.readFileSync(profile)),
  { scope } = config;
const paths = ["first", "second", "third"].map((name) =>
  path.join(dir, "pricewindow-" + name + ".csv"),
);
const files = paths.map((p) => fs.readFileSync(p, "utf8"));
const pack = A.fromShopify(config, files);
const hash = (s) => createHash("sha256").update(s).digest("hex");
const table = (text, step = 2) => A.read(text, { scope, step, pin: hash(text) });
const q = {
  scope,
  item: "LAMP",
  registeredStep: 0,
  registeredAt: 0,
  price: "110000",
  ceiling: "100000",
  until: 600,
  reserve: 10,
  maxAge: 100,
  localId: "local",
  priceOnly: true,
  approved: true,
};
function quote(task, n) {
  return {
    ...scope,
    item: "LAMP",
    price: "98000",
    extra: "2000",
    total: "100000",
    step: 2,
    forTask: task,
    available: true,
    quantity: 1,
    observedAt: n,
  };
}
test("the public converter discloses just approved price rows and its time scope", () => {
  const exported = A.command(["export-approved", profile, ...paths]);
  assert.equal(exported, pack.text);
  assert.equal(A.command(["demo"]), A.command(["audit", profile, ...paths]));
  assert.equal(JSON.parse(A.command(["demo"])).pin, hash(exported));
  assert.deepEqual(JSON.parse(pack.below).prices, [
    ["LAMP", "98000"],
    ["BAG", "87000"],
  ]);
  assert.deepEqual(P.audit(files, "KRW", true), {
    total: 10,
    eligible: 10,
    lower: 2,
    repeat: 1,
    held: 0,
  });
  assert.equal(P.demo().previous, null);
  assert.equal(P.demo().current, "98000");
  assert.equal(P.demo({ wake: 4 }).current, null);
  assert.throws(() => P.demo({ ceiling: "110000" }));
  assert.doesNotMatch(exported, /스탠드|customer|ceiling|quantity|기본|등록|localId|110000/);
  assert.throws(() => A.fromShopify({ ...config, approved: false }, files));
  assert.throws(() => A.fromShopify({ ...config, extra: "private" }, files));
  assert.throws(() => A.command(["export", profile, ...paths]));
});
test("a gap is not a stale price, and SKU reuse blocks publication", () => {
  const edit = (fn) => [files[0], fn(files[1]), files[2]];
  const gone = edit((s) => s.replace(/^.*LAMP.*\n/m, ""));
  assert.equal(P.audit(gone, "KRW", true).repeat, 1);
  assert.ok(JSON.parse(A.fromShopify(config, gone).below).prices.some((r) => r[0] === "LAMP"));
  const removed = files.map((s, i) => (i === 2 ? s.replace(/^.*LAMP.*\n/m, "") : s));
  assert.ok(!JSON.parse(A.fromShopify(config, removed).below).prices.some((r) => r[0] === "LAMP"));
  const changed = edit((s) => s.replace("LAMP,종류,기본", "LAMP,종류,소형"));
  assert.equal(P.audit(changed, "KRW", true).held, 1);
  assert.throws(() => A.fromShopify(config, changed));
  assert.throws(() => P.audit(files, "KRW", false));
});
test("all covered strict caps survive missed days and partial rebounds", () => {
  let checked = 0;
  const options = [0, 75, 80, 85, 90];
  for (let seed = 0; seed < 5 ** 6; seed++) {
    const p = Array.from({ length: 6 }, (_, i) => options[Math.floor(seed / 5 ** i) % 5]);
    const seq = p.map((x) => (x ? [["X", String(x)]] : []));
    for (let start = 0; start < 5; start++) {
      const hits = P.select(seq.slice(start), "KRW");
      const today = p[5];
      assert.equal(hits.length, Number(!!today && p.slice(start, 5).some((n) => n > today)));
      for (let r = start; r < 5; r++)
        if (p[r]) {
          for (const cap of [p[r] - 1, 75, 80, 85])
            if (cap < p[r]) {
              checked++;
              assert.equal(
                hits.some((x) => +x[1] <= cap),
                today > 0 && today <= cap,
              );
            }
        }
    }
  }
  assert.ok(checked > 400000);
});
test("one shared immutable table can serve private requests, one accepts exactly once", () => {
  const current = table(pack.below);
  const a = A.watch(q),
    b = A.watch({ ...q, localId: "second", ceiling: "97999" });
  const { task } = a.observe(current, 220);
  assert.equal(task.price, "98000");
  assert.equal(b.observe(current, 220).state, "quiet");
  assert.equal(a.observe(current, 220).state, "old");
  for (const change of [
    { price: "97000" },
    { total: "100001", extra: "2001" },
    { extra: "1999" },
    { available: false },
    { quantity: 2 },
    { observedAt: 202 },
    { item: "BAG" },
    { edition: "two" },
    { forTask: { ...task } },
  ])
    assert.equal(a.accepts(task, { ...quote(task, 221), ...change }, 221), false);
  assert.ok(a.accepts(task, quote(task, 221), 221));
  assert.equal(a.accepts(task, quote(task, 222), 222), false);
  const again = A.watch(q, JSON.parse(JSON.stringify(a.checkpoint())));
  assert.equal(again.observe(current, 223).state, "closed");
});
test("older registrations require a fresh full listing, also after restart", () => {
  const short = A.build(
    scope,
    config.stamps.slice(1).map((r) => ({ ...r, prices: [["LAMP", "98000"]] })),
    true,
  );
  const w = A.watch(q);
  assert.equal(w.observe(table(short.below), 210).state, "full-required");
  const saved = w.checkpoint(),
    restart = A.watch(q, saved);
  assert.equal(restart.observe(table(short.below), 211).state, "old");
  assert.equal(restart.observe(table(short.full), 212).task.item, "LAMP");
  assert.throws(() => A.watch({ ...q, ceiling: "99000" }, saved));
  assert.throws(() => A.watch(q, { ...saved, state: [0, 0, 0, false, false] }));
});
test("full fallback is tied to both timestamps across a restart and cannot extend a short deadline", () => {
  const source = JSON.parse(pack.below);
  const short = table(JSON.stringify({ ...source, from: 1, validUntil: 240 }));
  const full = (changes = {}) =>
    table(JSON.stringify({ ...JSON.parse(pack.full), validUntil: 240, ...changes }));
  for (const restart of [false, true]) {
    const start = () => {
      const w = A.watch(q);
      assert.equal(w.observe(short, 210).state, "full-required");
      return restart ? A.watch(q, JSON.parse(JSON.stringify(w.checkpoint()))) : w;
    };
    for (const mismatch of [
      { observedAt: 199 },
      { observedAt: 201 },
      { validUntil: 239 },
      { validUntil: 300 },
    ]) {
      const w = start();
      assert.throws(() => w.observe(full(mismatch), 215));
    }
    const w = start();
    assert.throws(() => w.observe(full(), 209));
    const { task } = w.observe(full(), 229);
    assert.equal(task.before, 240);
    assert.equal(w.accepts(task, quote(task, 240), 240), false);
    assert.equal(start().observe(full(), 230).state, "expired");
    const saved = start().checkpoint();
    saved.state[5] = 300;
    assert.throws(() => A.watch(q, saved));
  }
});
test("a conflicting verified publication invalidates a task, identical rereads do not", () => {
  const w = A.watch(q);
  const { task } = w.observe(table(pack.below), 210);
  assert.equal(w.observe(table(pack.below), 211).state, "old");
  assert.ok(w.accepts(task, quote(task, 212), 212));
  for (const alternative of [
    pack.full,
    pack.below.replace('"98000"', '"98001"'),
    JSON.stringify({ ...JSON.parse(pack.below), prices: [] }),
  ]) {
    const agent = A.watch(q);
    const first = agent.observe(table(pack.below), 210).task;
    assert.equal(agent.observe(table(alternative), 211).state, "old");
    assert.equal(agent.observe(table(pack.below), 212).state, "old");
    assert.equal(agent.accepts(first, quote(first, 213), 213), false);
  }
});
test("an impossible next observation retires the pending task before rejecting the time", () => {
  for (const observedAt of [199, 200, 221]) {
    const w = A.watch(q);
    const { task } = w.observe(table(pack.below), 210);
    const next = JSON.stringify({ ...JSON.parse(pack.full), step: 3, from: 3, observedAt });
    assert.throws(() => w.observe(table(next, 3), 220));
    assert.equal(w.accepts(task, quote(task, 222), 222), false);
  }
});
test("withdrawal, deadline, time rewind, changed edition and lost task fail closed", () => {
  const a = A.watch(q),
    current = table(pack.below),
    task = a.observe(current, 220).task;
  assert.throws(() => a.observe(current, 219));
  const copy = A.watch(q, a.checkpoint());
  assert.equal(copy.accepts(task, quote(task, 221), 221), false);
  assert.equal(copy.observe(current, 221).state, "old");
  a.stop();
  assert.equal(a.accepts(task, quote(task, 222), 222), false);
  const late = A.watch(q);
  assert.equal(late.observe(current, 290).state, "expired");
  const b = A.watch(q),
    pending = b.observe(current, 289).task;
  assert.equal(b.accepts(pending, quote(pending, 300), 300), false);
  const c = A.watch(q),
    d = c.observe(current, 201).task;
  const next = JSON.stringify({
    ...JSON.parse(pack.full),
    step: 3,
    observedAt: 222,
    validUntil: 280,
    from: 3,
    prices: [],
  });
  assert.equal(c.observe(table(next, 3), 223).state, "quiet");
  assert.equal(c.accepts(d, quote(d, 224), 224), false);
  for (const change of [
    { approved: false },
    { priceOnly: false },
    { ceiling: q.price },
    { ceiling: "0" },
  ])
    assert.throws(() => A.watch({ ...q, ...change }));
});
test("scope, order, canonical encoding and price integrity", () => {
  for (const text of [
    pack.full + " ",
    pack.full.replace('"v":1', '"v":1,"v":1'),
    pack.full.replace('"kind"', '"extra":1,"kind"'),
    pack.full.replace('"BAG"', '"lamp"'),
  ])
    assert.throws(() => table(text));
  for (const change of [{ scope: { ...scope, country: "GB" } }, { pin: "anything" }, { step: 1 }])
    assert.throws(() => A.read(pack.text, { pin: pack.pin, step: 2, scope, ...change }));
  assert.throws(() => A.watch(q).observe({ ...table(pack.full) }, 210));
  const bad = structuredClone(config);
  bad.stamps[1].step = 10;
  assert.throws(() => A.fromShopify(bad, files));
  assert.throws(() => P.select([[["x", "1"]], [["x", "0"]]], "KRW"));
  assert.throws(() => P.select([[["x", "1.2"]], [["x", "1.10"]]], "USD"));
  assert.deepEqual(P.select([[["x", "999999999999999.99"]], [["x", "999999999999999.98"]]], "MYR"), [
    ["x", "999999999999999.98"],
  ]);
});
test("stress counts first re-checks without sharing item identifiers", () => {
  const text = A.command(["stress", profile, ...paths]);
  assert.doesNotMatch(text, /LAMP|110000|SKU|스탠드/);
  const report = JSON.parse(text);
  assert.equal(report.registered, 10);
  assert.equal(report.drops, 3);
  assert.deepEqual(
    Object.values(report.result).map((x) => x.rows),
    [20, 3, 4, 4],
  );
  assert.deepEqual(report.result.last.firstAfterGap, [0, 0, 0]);
  assert.deepEqual(report.result.lastTwo.firstAfterGap, [1, 0, 0]);
  assert.deepEqual(report.result.full.firstAfterGap, report.result.window.firstAfterGap);
  assert.throws(() => A.stress({ ...config, approved: false }, files));
  assert.throws(() => A.stress({ ...config, stamps: config.stamps.slice().reverse() }, files));
});
test("a second valid observation handles one loss, but fails for two missed holds", () => {
  const low = files[0].replace("110000", "98000");
  const five = {
    ...config,
    encoding: "identity",
    stamps: Array.from({ length: 5 }, (_, step) => ({
      step,
      observedAt: step,
      validUntil: step + 1,
    })),
  };
  const same = A.stress(five, [files[0], low, low, low, low]).result;
  assert.deepEqual(same.full.firstAfterGap, [1, 1, 1]);
  assert.deepEqual(same.last.firstAfterGap, [0, 0, 0]);
  assert.deepEqual(same.lastTwo.firstAfterGap, [1, 0, 0]);
  assert.deepEqual(same.window.firstAfterGap, [1, 1, 1]);
  assert.equal(same.lastTwo.bytes, 2 * Buffer.byteLength('[["LAMP","98000"]]') + 4);
  const gap = low.replace(/^.*LAMP.*\n/m, "");
  const r = A.stress(five, [files[0], low, gap, gap, low.replace("98000", "99000")]).result;
  assert.deepEqual(r.lastTwo.firstAfterGap, [1, 1, 1]);
  assert.deepEqual(r.last.firstAfterGap, [0, 0, 0]);
  assert.deepEqual(r.lastTwo, r.window);
});

const tracked = { ...q, sinceApproved: true };
const stampsFor = (values, start = 0) =>
  values.map((price, i) => ({
    step: start + i,
    observedAt: 100 * i,
    validUntil: 100 * (i + 1),
    prices: price ? [["LAMP", String(price)]] : [],
  }));
const reload = (watch, settings = tracked) =>
  A.watch(settings, JSON.parse(JSON.stringify(watch.checkpoint())));

test("retry distinguishes a missed file, a public exclusion and a private unresolved check", () => {
  for (const [prior, before, anchor, naive, recheck] of [
    ["fee", "retry", 0, false, true],
    ["unknown", "retry", 0, false, true],
    ["miss", "unseen", 0, true, true],
    ["quiet", "quiet", 1, true, true],
    ["done", "closed", null, false, false],
  ]) {
    const row = P.retry({ prior });
    assert.deepEqual(
      [row.before, row.anchor, row.naive, row.recheck],
      [before, anchor, naive, recheck],
    );
    assert.equal(row.total, "100000");
  }
  assert.equal(P.retry().fee, "3000");
  assert.throws(() => P.retry({ prior: "later" }));
});

test("since on five-date histories agrees with scanning all current prices at every wake", () => {
  // An unresolved cart never closes the simulated request. Only an absent
  // or publicly too expensive item can advance the independent reference.
  let checks = 0,
    eligible = 0,
    naiveMisses = 0;
  for (let seed = 0; seed < 5 ** 5; seed++) {
    const p = Array.from({ length: 5 }, (_, i) => Math.floor(seed / 5 ** i) % 5);
    const series = p.map((x) => (x ? [["X", String(x)]] : []));
    const kept = p.map((today, t) =>
      Array.from({ length: t }, (_, a) => {
        const rows = P.since(series.slice(0, t + 1), "KRW", a);
        const include =
          today > 0 && p.slice(0, a + 1).some((v) => v > today) && (!p[a] || today < p[a]);
        assert.deepEqual(rows, include ? series[t] : []);
        return rows.length > 0;
      }),
    );
    for (let r = 0; r < 4; r++)
      for (let cap = 1; cap < p[r]; cap++) {
        // Every subset of wake dates strictly between registration and day 4.
        for (let mask = 0; mask < 2 ** (3 - r); mask++) {
          let anchor = r,
            naive = r;
          for (let t = r + 1; t <= 4; t++) {
            if (t < 4 && !(mask & (1 << (t - r - 1)))) continue;
            const possible = p[t] > 0 && p[t] <= cap;
            if (possible) eligible++;
            assert.equal(kept[t][anchor] && possible, possible);
            if (possible && !kept[t][naive]) naiveMisses++;
            if (!possible) anchor = t;
            naive = t;
            checks++;
          }
        }
      }
  }
  assert.deepEqual([checks, eligible, naiveMisses], [120000, 40000, 6375]);
});

test("skipped dates must still contain valid, unambiguous observations", () => {
  const start = [["X", "110000"]],
    today = [["X", "98000"]];
  for (const middle of [
    null,
    [["X", "-1"]],
    [
      ["X", "90000"],
      ["x", "91000"],
    ],
  ]) {
    assert.throws(() => P.since([start, middle, today], "KRW", 0));
  }
  assert.deepEqual(P.since([start, [], today], "KRW", 0), today);
});

test("absolute anchor, canonical scope, size selection and owner approval", () => {
  const { gzipSync } = require("node:zlib");
  const series = stampsFor([110000, 98000, 98000], 40);
  const many = series.map((s, i) => ({
    ...s,
    prices: Array.from({ length: 50 }, (_, k) => ["P" + k, String((i ? 98000 : 110000) + k)]),
  }));
  for (const encoding of ["identity", "gzip"]) {
    const size = (text) =>
      encoding === "gzip" ? gzipSync(text, { level: 6 }).length : Buffer.byteLength(text);
    for (const rows of [series, many])
      for (const anchor of [40, 41]) {
        const exported = A.since(scope, rows, true, anchor, encoding);
        const body = JSON.parse(exported.selected);
        assert.equal(body.anchor, anchor);
        assert.equal(body.from, 40);
        assert.deepEqual(body.prices, anchor === 40 ? rows[2].prices : []);
        assert.equal(table(exported.selected, 42).anchor, anchor);
        assert.equal(exported.sinceBytes, size(exported.selected));
        const [shortest] = [exported.full, exported.below, exported.selected].sort(
          (a, b) => size(a) - size(b),
        );
        assert.equal(exported.text, shortest);
        assert.equal(exported.pin, hash(shortest));
        assert.equal(exported.kind, JSON.parse(shortest).kind);
        if (rows === many && anchor === 41) assert.equal(exported.kind, "since");
      }
  }
  assert.throws(() => A.since(scope, series, false, 41));
  assert.throws(() => A.since(scope, series, true, 40, "invalid"));
  for (const a of [-1, 0.5, 2, "0", null]) {
    assert.throws(() =>
      P.since(
        series.map((x) => x.prices),
        "KRW",
        a,
      ),
    );
  }
  const raw = JSON.parse(A.since(scope, series, true, 41).selected);
  for (const anchor of [0, 39, 42, 41.5, "41"]) {
    assert.throws(() => A.since(scope, series, true, anchor));
    assert.throws(() => table(JSON.stringify({ ...raw, anchor }), 42));
  }
  assert.throws(() => table(JSON.stringify({ ...raw, localId: "private" }), 42));
});

test("lost responses and unaffordable fees keep the registration anchor across restarts", () => {
  const series = stampsFor([110000, 98000, 98000]);
  const first = table(A.since(scope, series.slice(0, 2), true, 0).selected, 1);
  const next = table(A.since(scope, series, true, 0).selected);
  for (const mode of ["fee", "lost", "skipped"]) {
    let w = A.watch(tracked);
    assert.equal(w.anchor(), 0);
    if (mode !== "skipped") {
      const old = w.observe(first, 101).task;
      if (mode === "fee")
        assert.equal(
          w.accepts(old, { ...quote(old, 102), step: 1, extra: "3000", total: "101000" }, 102),
          false,
        );
      assert.equal(w.anchor(), 0);
      w = reload(w);
      assert.equal(w.accepts(old, { ...quote(old, 103), step: 1 }, 103), false);
      assert.equal(w.observe(first, 104).state, "old");
    }
    assert.equal(w.anchor(), 0);
    const task = w.observe(next, 201).task;
    assert.equal(task.price, "98000");
    assert.equal(w.accepts(task, quote(task, 202), 202), true);
    assert.equal(w.accepts(task, quote(task, 203), 203), false);
    assert.equal(w.anchor(), null);
    assert.equal(reload(w).anchor(), null);
  }
});

test("quiet prices and stock gaps advance the anchor, expired observations do not", () => {
  for (const middle of [102000, 0]) {
    const series = stampsFor([110000, middle, 98000]);
    const first = table(A.since(scope, series.slice(0, 2), true, 0).selected, 1);
    const w = A.watch(tracked);
    assert.equal(w.observe(first, 101).state, "quiet");
    assert.equal(w.anchor(), 1);
    const saved = w.checkpoint();
    saved.state[saved.state.length - 1] = 0;
    assert.throws(() => A.watch(tracked, saved));
    assert.throws(() => reload(w, q));
    const again = reload(w);
    assert.equal(again.anchor(), 1);
    const next = table(A.since(scope, series, true, 1).selected);
    assert.equal(again.observe(next, 201).task.price, "98000");
    // Matching the last quiet step is insufficient when the file excludes registration.
    const truncated = A.since(scope, series.slice(1), true, 1);
    assert.equal(w.observe(table(truncated.selected), 201).state, "full-required");
    assert.equal(reload(w).observe(table(truncated.full), 202).task.price, "98000");
    const late = A.watch(tracked);
    assert.equal(late.observe(first, 190).state, "expired");
    assert.equal(reload(late).anchor(), 0);
    late.stop();
    assert.equal(late.anchor(), null);
  }
});

test("wrong anchor, missing permission and truncated history require an exact same-step full file", () => {
  const series = stampsFor([110000, 98000, 98000]);
  for (const [settings, rows, anchor] of [
    [q, series, 0],
    [tracked, series, 1],
    [tracked, series.slice(1), 1],
  ]) {
    const data = A.since(scope, rows, true, anchor);
    const w = A.watch(settings);
    assert.equal(w.anchor(), settings === q ? null : 0);
    assert.equal(w.observe(table(data.selected), 205).state, "full-required");
    const again = reload(w, settings);
    assert.equal(again.anchor(), w.anchor());
    const wrong = JSON.stringify({ ...JSON.parse(data.full), validUntil: 301 });
    assert.throws(() => again.observe(table(wrong), 206));
    const task = reload(w, settings).observe(table(data.full), 207).task;
    assert.equal(task.price, "98000");
  }
  assert.throws(() => reload(A.watch(q)));
});

test("since CLI exports only the cheapest public representation and reports counts locally", () => {
  for (const anchor of ["0", "1"]) {
    const result = A.command(["since-audit", profile, anchor, ...paths]);
    assert.doesNotMatch(result, /LAMP|BAG|스탠드|localId|110000/);
    const info = JSON.parse(result);
    const exported = A.command(["since-export-approved", profile, anchor, ...paths]);
    assert.equal(info.pin, hash(exported));
    assert.equal(info.anchor, Number(anchor));
    assert.equal(info.since, anchor === "0" ? 2 : 1);
    assert.equal(table(exported).kind, info.kind);
    assert.equal(
      { full: info.fullBytes, below: info.belowBytes, since: info.sinceBytes }[info.kind],
      Math.min(info.fullBytes, info.belowBytes, info.sinceBytes),
    );
    assert.doesNotMatch(exported, /ceiling|localId|registeredAt|title|customer/);
  }
  for (const anchor of ["01", "-1", "2", "1.0", "1e0", ""])
    assert.throws(() => A.command(["since-export-approved", profile, anchor, ...paths]));
});
function response(m, b, partial) {
  const body = partial ? b.subarray(0, m.head) : b;
  return {
    status: partial ? 206 : 200,
    body,
    headers: {
      "content-length": String(body.length),
      ...(partial ? { "content-range": "bytes 0-" + (m.head - 1) + "/" + m.bytes } : {}),
    },
  };
}
test("one object, two independently verified read lengths and a safe ignored Range", () => {
  const {
    manifest: m,
    minPrefixPer10000,
    commonBytes,
    fullBytes,
  } = JSON.parse(A.command(["range-audit", profile, ...paths]));
  const b = A.command(["range-export-approved", profile, ...paths]);
  const best = Math.min(commonBytes, fullBytes);
  assert.equal(m.pin, hash(b));
  assert.equal(m.partPin, hash(b.subarray(0, m.head)));
  assert.equal(m.bytes, b.length);
  const cost = (n) => m.head * n + m.bytes * (10000 - n);
  if (minPrefixPer10000 === null) assert.ok(m.head >= best);
  else {
    assert.ok(cost(minPrefixPer10000) < best * 10000);
    if (minPrefixPer10000) assert.ok(cost(minPrefixPer10000 - 1) >= best * 10000);
  }
  const [head, rest, end] = require("node:zlib").gunzipSync(b).toString().split("\n");
  assert.equal(end, "");
  assert.deepEqual(JSON.parse(head).prices, [["BAG", "87000"]]);
  assert.deepEqual(JSON.parse(rest), [["LAMP", "98000"]]);
  const short = A.receive(m, response(m, b, true), true);
  const complete = A.receive(m, response(m, b, false), true);
  const unknown = A.watch(tracked);
  assert.equal(unknown.observe(short, 215).state, "full-required");
  assert.equal(reload(unknown).observe(complete, 216).task.price, "98000");
  for (const prefix of [true, false]) {
    const bag = A.watch({ ...tracked, item: "BAG", price: "89000", ceiling: "88000" });
    const prev = A.fromShopify({ ...config, stamps: config.stamps.slice(0, 2) }, files.slice(0, 2));
    assert.equal(bag.observe(table(prev.full, 1), 101).state, "quiet");
    const ask = A.request(m, [bag], 210);
    assert.equal(ask.partial, true);
    assert.equal(ask.headers.Range, "bytes=0-" + (m.head - 1));
    const earlier = A.watch(tracked);
    const together = A.request(m, [bag, earlier], 210);
    assert.deepEqual(together, { partial: false, headers: { "Accept-Encoding": "identity" } });
    assert.equal(A.request(m, [A.watch(q)], 210).partial, false);
    assert.equal(bag.observe(prefix ? short : complete, 215).task.price, "87000");
    assert.equal(earlier.observe(complete, 215).task.price, "98000");
    assert.throws(() => A.request(m, [bag], 217));
    earlier.stop();
    assert.throws(() => A.request(m, [earlier], 218));
  }
});
test("reject a cross-market, stale, compressed, shifted or corrupted range before observing a price", () => {
  const { body, manifest: m } = A.bundle(scope, stampsFor([110000, 98000, 98000]), true);
  assert.throws(() => A.request(m, [], 220));
  assert.throws(() => A.request(m, [{ anchor: () => 1 }], 220));
  assert.throws(() =>
    A.request({ ...m, scope: { ...scope, store: "other" } }, [A.watch(tracked)], 220),
  );
  assert.throws(() => A.request(m, [A.watch(tracked)], 601));
  const head = response(m, body, true),
    full = response(m, body, false);
  assert.throws(() => A.receive(m, head, false));
  for (const [key, value] of [
    ["content-range", "bytes 1-10/11"],
    ["content-encoding", "gzip"],
    ["content-length", "0"],
  ]) {
    assert.throws(() => A.receive(m, { ...head, headers: { ...head.headers, [key]: value } }, true));
  }
  assert.throws(() => A.receive(m, { ...head, status: 200 }, true));
  assert.throws(() => A.receive(m, { ...full, status: 416 }, true));
  for (const reply of [head, full]) {
    const altered = Buffer.from(reply.body);
    altered[altered.length - 1] ^= 1;
    assert.throws(() => A.receive(m, { ...reply, body: altered }, true));
    for (const patch of [
      { scope: { ...scope, edition: "later" } },
      { from: 1 },
      { step: 3 },
      { partPin: hash("bad") },
    ])
      assert.throws(() => A.receive({ ...m, ...patch }, reply, true));
  }
});
