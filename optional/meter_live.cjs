"use strict";
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  path = require("node:path");
const { lab } = require("./postage_live.cjs"),
  { htmlPrice, label } = require("./pricewindow_live.cjs");
const { cellBytes } = require("./windowcap_check.cjs");
const hash = (x) => require("node:crypto").createHash("sha256").update(x).digest("hex");
const M = require("../tools/meter.cjs"),
  B = require("../tools/bounds.js"),
  { watch } = require("../tools/frontier_agent.cjs");
const modes = ["htmlPrice", "bounds", "fixed", "late", "htmlNow", "htmlSame", "first", "retry"];
const profiles = ["one", "all", "loss"];
const palette = [
  "",
  ...["A", "B"].flatMap((k) =>
    [0, 1, 2, 3, 4].flatMap((i) =>
      [95000, 96000, 97000, 98000, 99000, 100000].map((p) => label(k + i, p)),
    ),
  ),
];
const output = path.resolve(__dirname, "../results/meter-live.json");
const pins = [
  "4fcfff2db8acd892d0a6aa619940931f1e7296bd609caa3c881701419165a288",
  "b2cd394fe9435d6bde490860698c9d8765ac8903d261fa2106e1bc3f0091050e",
];
function register(_, r) {
  const scope = {
    store: r.meter.products[0].sku[0],
    country: "KR",
    currency: "KRW",
    edition: "winter",
  };
  const pairs = r.meter.products.map((x) => [x.id, x.sku]);
  const seller = (depth) =>
    M.start({ scope, pairs, duration: r.deadline - r.begin, depth, approved: true });
  const entries = [];
  for (const mode of modes)
    for (const profile of profiles)
      for (const x of r.meter.products) {
        const item = x.sku;
        const config = {
          scope,
          item,
          approved: true,
          registeredStep: 0,
          registeredAt: r.begin,
          depth: mode === "retry" ? 2 : 1,
          unitLimit: "97000",
          ceiling: "100000",
          reserve: 100,
          maxAge: r.deadline - r.begin,
          until: r.begin + 120000,
          price: x.prices.price,
          localId: mode + "-" + profile + "-" + item,
          format: ["bounds", "htmlPrice", "fixed", "late"].includes(mode) ? "front-1" : "meter-1",
        };
        entries.push({ item, config, mode, profile, watch: watch(config), checks: 0, missed: false });
      }
  const stats = Object.fromEntries(modes.map((k) => [k, { sent: 0, rows: 0, steps: [] }]));
  return {
    scope,
    entries,
    stats,
    first: seller(1),
    retry: seller(2),
    series: [],
    history: [],
    changes: 0,
  };
}
function select(g, r) {
  const { meter, step, observedAt, deadline: validUntil, now } = r;
  if (step === 5) for (const k of ["first", "retry"]) g[k] = JSON.parse(JSON.stringify(g[k]));
  const a = M.observe(g.first, meter, observedAt),
    b = M.observe(g.retry, meter, observedAt);
  g.first = a.state;
  g.retry = b.state;
  assert.equal(g.first.step, step);
  g.changes += Number(a.changed);
  const products = B.parse(JSON.stringify(meter.products));
  const raw = products.rows.filter((x) => x[1] !== null);
  for (const [sku, p] of raw) assert.equal(htmlPrice(r.html[sku]), p);
  g.history.push(B.frame(products, { step, observedAt, validUntil, maximumFee: 6000 }));
  g.series.push(meter);
  for (const e of g.entries) e.task = null;
  if (!step || step === 9) return g.entries.map(() => null);
  const stamp = { step, observedAt, validUntil };
  const wide = B.issue({ history: g.history, scope: g.scope, depth: 1, approved: true });
  const frame = (values, format = "front-1") =>
    values.length
      ? JSON.stringify([format, Object.values(g.scope), 0, step, observedAt, validUntil, 1, values])
      : null;
  const sum = (p, t) => String(Number(p) + (Number(p) < t.threshold ? t.fee : 0));
  const terms = (t) => raw.map(([sku, p]) => [sku, p, sum(p, t)]);
  const fromHtml = (subset) =>
    raw
      .filter(([sku]) => !subset || subset.has(sku))
      .map(([sku]) => {
        const html = r.html[sku] + "<p>" + meter.fee + " KRW under " + meter.threshold + " KRW</p>";
        const found = html.match(/<p>(\d+) KRW under (\d+) KRW<\/p>$/);
        const p = htmlPrice(html);
        return [sku, p, sum(p, { fee: Number(found[1]), threshold: Number(found[2]) })];
      });
  const packets = {
    htmlPrice: frame(raw.map(([s, p]) => [s, p, p])),
    bounds: wide.text,
    fixed: frame(terms(g.series[0])),
    late: frame(terms(g.series.at(-2))),
    htmlNow: frame(fromHtml(null), "meter-1"),
    htmlSame: frame(
      fromHtml(new Set(a.file ? JSON.parse(a.file)[7].map((x) => x[0]) : [])),
      "meter-1",
    ),
    first: a.file,
    retry: b.file,
  };
  assert.equal(packets.first, packets.htmlSame);
  for (const key of modes)
    if (packets[key]) {
      const rec = g.stats[key];
      rec.sent++;
      rec.steps.push(step);
      rec.rows += JSON.parse(packets[key])[7].length;
    }
  return g.entries.map((e) => {
    if (step === 5) e.watch = watch(e.config, JSON.parse(JSON.stringify(e.watch.checkpoint())));
    const row = raw.find(([s]) => s === e.item);
    if (
      e.profile === "loss" &&
      !e.missed &&
      row &&
      Number(row[1]) <= 97000 &&
      Number(sum(row[1], meter)) <= 100000
    ) {
      e.missed = true;
      return null;
    }
    if (!packets[e.mode] || (e.profile === "one" && e.checks)) return null;
    const d = e.watch.observe(packets[e.mode], stamp, now);
    e.task = d.task;
    if (e.task) e.checks++;
    return e.task?.price ?? null;
  });
}
function decoder(chart, diagnostics) {
  const ref = cellBytes(chart);
  const exact = new Map();
  ref.forEach((pixels, i) => {
    const key = hash(pixels),
      text = palette[i % palette.length];
    if (exact.has(key)) assert.equal(exact.get(key), text);
    exact.set(key, text);
  });
  assert.equal(exact.size, palette.length);
  function distance(a, b) {
    let delta = 0;
    for (let i = 0; i < a.length; i++) {
      if (a[i] === b[i]) continue;
      if (delta || Math.min(a[i], b[i]) < 230 || Math.abs(a[i] - b[i]) > 20) return Infinity;
      delta = Math.abs(a[i] - b[i]);
    }
    return delta;
  }
  const references = ref.slice(0, palette.length);
  return (image) =>
    cellBytes(image).map((bytes) => {
      const key = hash(bytes);
      if (exact.has(key)) return exact.get(key);
      const differences = references.map((other) => distance(other, bytes));
      const matches = differences.filter(Number.isFinite);
      assert.equal(matches.length, 1);
      diagnostics.adjusted++;
      diagnostics.largest = Math.max(diagnostics.largest, matches[0]);
      return palette[differences.indexOf(matches[0])];
    });
}
function settle(group, { rows, at }) {
  return group.entries.map((x) => {
    if (!x.task) return "";
    const c = rows[x.item],
      task = x.task;
    const q = {
      ...group.scope,
      forTask: task,
      step: task.step,
      item: c.sku,
      quantity: c.count,
      price: String(c.total - c.shipping),
      extra: String(c.shipping),
      total: String(c.total),
      observedAt: at,
      available: c.currency === "KRW" && c.status === "ready" && !c.coupon_applied && c.tax === 0,
    };
    if (!x.watch.accepts(task, q, at)) return "";
    assert(!x.watch.accepts(task, q, at));
    return label(x.item, c.total);
  });
}
const trial = { register, select, settle, palette };
function audit(data) {
  assert.equal(data.network, 0);
  assert.equal(data.orders, 0);
  const summary = {},
    histories = {},
    traffic = {},
    timings = [],
    diagnostics = { adjusted: 0, largest: 0 };
  const decode = decoder(data.screen.calibration, diagnostics);
  for (const store of ["A", "B"]) {
    const series = data.scenes[store],
      group = register(null, series[0]);
    assert.equal(series.length, 10);
    const logs = group.entries.map(() => ({ eligible: [], checked: [], shown: [] }));
    for (const [i, r] of series.entries()) {
      assert.equal(r.step, i);
      assert.deepEqual(select(group, r), r.decision);
      const { first, second, cleared } = r.screen,
        gap = second.start - first.finish,
        slack = r.deadline - r.cleared;
      const ticks = [
        r.begin,
        r.observedAt,
        r.now,
        r.planned,
        r.cartMs,
        r.now + first.start,
        r.now + first.finish,
        r.now + second.start,
        r.now + second.finish,
        r.now + cleared.start,
        r.now + cleared.finish,
        r.cleared,
      ];
      assert(
        ticks.every((t, j) => Number.isSafeInteger(t) && (!j || t >= ticks[j - 1])) &&
          gap >= 500 &&
          slack > 0,
      );
      timings.push({ store, i, gap, slack });
      const screen = decode(first.image);
      assert.deepEqual(screen, settle(group, { rows: r.carts, at: r.cartMs }));
      assert.deepEqual(decode(second.image), screen);
      assert.deepEqual(decode(cleared.image), Array(120).fill(""));
      for (const [j, x] of group.entries.entries()) {
        const log = logs[j],
          c = r.carts[x.item];
        const eligible =
          c.status === "ready" &&
          c.count === 1 &&
          c.sku === x.item &&
          c.currency === "KRW" &&
          c.total <= 100000 &&
          c.total - c.shipping <= Number(x.config.unitLimit);
        if (eligible) log.eligible.push(i);
        if (r.decision[j]) {
          assert(c.status === "ready");
          log.checked.push(i);
        }
        if (screen[j]) {
          assert(eligible && r.decision[j] && !log.shown.length);
          assert.equal(screen[j], label(x.item, c.total));
          log.shown.push(i);
        }
      }
    }
    traffic[store] = { changes: group.changes, ...group.stats };
    for (const [j, x] of group.entries.entries()) {
      const log = logs[j],
        k = x.mode + "-" + x.profile;
      histories[x.item + "-" + k] = log;
      const tally = (summary[k] ??= { eligible: 0, available: 0, first: 0, shown: 0, checks: 0 });
      const reachable = log.eligible.slice(x.profile === "loss" ? 1 : 0);
      tally.eligible += Number(!!log.eligible.length);
      tally.available += Number(!!reachable.length);
      tally.first += Number(log.shown.length > 0 && log.shown[0] === log.eligible[0]);
      tally.shown += log.shown.length;
      tally.checks += log.checked.length;
      if (
        x.mode === "htmlNow" ||
        x.mode === "retry" ||
        (["first", "htmlSame"].includes(x.mode) && x.profile !== "loss")
      )
        assert.deepEqual(log.shown, reachable.slice(0, 1));
    }
  }
  return { summary, histories, traffic, timings, diagnostics, version: data.screen.version };
}
function load(i) {
  const buf = fs.readFileSync(
    path.join(path.dirname(output), "measured", i ? "meter-repeat.json" : "meter-live.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(buf).digest("hex"), pins[i]);
  return JSON.parse(buf);
}
function report() {
  const first = audit(load(0)),
    repeat = audit(load(1));
  for (const k of ["summary", "histories", "traffic"]) assert.deepEqual(first[k], repeat[k]);
  return {
    pins,
    ...first,
    repeat: { timings: repeat.timings, version: repeat.version, diagnostics: repeat.diagnostics },
  };
}
if (require.main === module) {
  const arg = process.argv[2];
  if (arg === "--lab")
    lab(trial).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else if (arg === "--pipe") console.table(audit(JSON.parse(fs.readFileSync(0))).summary);
  else {
    const d = report();
    if (arg === "--record") fs.writeFileSync(output, JSON.stringify(d, null, 2) + "\n");
    else assert.deepEqual(d, JSON.parse(fs.readFileSync(output)));
    console.table(d.summary);
  }
}
module.exports = { load, report, audit, trial };
