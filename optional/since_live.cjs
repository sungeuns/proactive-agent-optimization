"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { htmlPrice, convert, palette, decoder, label } = require("./pricewindow_live.cjs");
const api = require("../tools/pricewindow_agent.cjs");
const hash = (s) => require("node:crypto").createHash("sha256").update(s).digest("hex");
const out = path.resolve(__dirname, "../results/since-live.json");
const pin = "a4ba9453ad9fd42efccddddd011b61cb537ba2494ca8da41528433b47de2ab84";
const scope = { store: "test", country: "KR", currency: "KRW", edition: "withfee" };
const modes = ["html", "full", "cache", "common", "onRead", "sinceHtml", "sinceJson", "noReturns"];
const times = ["all", "late", "lost"];
const awake = (when, n) => n >= 1 && n <= 4 && !(when === "late" && n === 1);
const lost = (when, n) => when === "lost" && n === 1;
const table = (text, step) => api.read(text, { scope, step, pin: hash(text) });

function register(_, first, policies = modes, make = () => api.watch) {
  const entries = policies.flatMap((mode) =>
    times.flatMap((when) =>
      first.rows.map((row) => {
        assert.equal(htmlPrice(row.html), row.price);
        const item = row.id;
        const config = {
          scope,
          localId: item + mode + when,
          item,
          registeredStep: 0,
          registeredAt: first.observedAt,
          price: row.price,
          ceiling: "100000",
          approved: true,
          sinceApproved: true,
          priceOnly: true,
          until: first.observedAt + 60000,
          reserve: 1000,
          maxAge: 3000,
        };
        const start = make(mode);
        return { mode, when, item, config, prior: 0, start, watch: start(config) };
      }),
    ),
  );
  return { entries, files: [], caches: new Map() };
}
function cacheUpdate(prior, today) {
  const next = new Map(today),
    delta = [];
  for (const [key, p] of today) if (prior.get(key) !== p) delta.push([key, p]);
  for (const key of prior.keys()) if (!next.has(key)) delta.push([key, null]);
  const fetched = new Map(prior);
  for (const [key, p] of JSON.parse(JSON.stringify(delta))) {
    if (p === null) fetched.delete(key);
    else fetched.set(key, p);
  }
  assert.deepEqual(fetched, next);
  return fetched;
}
function select(group, r) {
  const { step, observedAt, deadline: validUntil, now } = r;
  assert.equal(group.files.length, step);
  const available = r.rows.filter((x) => x.stock);
  const prices = available.map((x) => [x.id, x.price]);
  const page = available.map((x) => [x.id, htmlPrice(x.html)]);
  assert.deepEqual(page, prices);
  group.files.push({ step, observedAt, validUntil, prices });
  group.step = step;
  if (!step) {
    for (const when of times) group.caches.set(when, new Map(prices));
    return Array(120).fill(null);
  }
  const common = api.build(scope, group.files, true);
  const asFull = (rows) => table(JSON.stringify({ ...JSON.parse(common.full), prices: rows }), step);
  const full = table(common.full, step),
    html = asFull(page),
    below = table(common.below, step);
  const caches = {};
  for (const when of times)
    if (awake(when, step)) {
      const next = cacheUpdate(group.caches.get(when), prices);
      group.caches.set(when, next);
      caches[when] = asFull([...next]);
    }
  const byAnchor = new Map();
  function get(a) {
    if (!byAnchor.has(a)) {
      const source = api.since(scope, group.files, true, a).selected;
      const at = new Map(group.files[a].prices);
      const rows = JSON.parse(source).prices;
      byAnchor.set(a, {
        sinceJson: table(source, step),
        sinceHtml: table(convert(source), step),
        // Simulate all policy differences at the candidate stage. The
        // original public prices and final private checks stay identical.
        onRead: asFull(rows),
        noReturns: asFull(rows.filter(([id]) => at.has(id))),
      });
    }
    return byAnchor.get(a);
  }
  return group.entries.map((x) => {
    x.task = null;
    if (!awake(x.when, step) || x.watch.anchor() === null) return null;
    const a = x.mode === "onRead" ? x.prior : x.watch.anchor();
    const chosen = { html, full, cache: caches[x.when], common: below }[x.mode] ?? get(a)[x.mode];
    const decision = x.watch.observe(chosen, now);
    assert.ok(["quiet", "check"].includes(decision.state));
    x.prior = step;
    x.task = decision.task;
    return x.task?.price ?? null;
  });
}
function settle(group, { rows, at }) {
  return group.entries.map((x) => {
    if (lost(x.when, group.step)) {
      // No response crosses the boundary. Discard volatile tasks on restart.
      const state = JSON.parse(JSON.stringify(x.watch.checkpoint()));
      x.watch = x.start(x.config, state);
      return "";
    }
    if (!x.task) return "";
    const c = rows[x.item],
      task = x.task;
    const quote = {
      ...scope,
      forTask: task,
      item: x.item,
      step: task.step,
      quantity: c.count,
      price: String(c.total - c.shipping),
      extra: String(c.shipping),
      total: String(c.total),
      observedAt: at,
      available:
        c.sku === x.item &&
        c.currency === "KRW" &&
        c.status === "ready" &&
        !c.coupon_applied &&
        c.tax === 0,
    };
    if (!x.watch.accepts(task, quote, at)) return "";
    assert.equal(x.watch.accepts(task, quote, at), false);
    return label(x.item, c.total);
  });
}
if (require.main === module && process.argv[2] === "--lab") {
  lab({ register, select, settle, palette }).catch((e) => {
    console.error(e);
    process.stdin.destroy();
    process.exitCode = 1;
  });
}
function audit(data, trial = { modes, register, select }) {
  assert.equal(data.network, 0);
  assert.equal(data.orders, 0);
  assert.deepEqual(Object.keys(data.scenes), ["A", "B"]);
  const diagnostics = { adjusted: 0, largest: 0 };
  const decode = decoder(data.screen.calibration, diagnostics);
  const fresh = () =>
    Object.fromEntries(
      trial.modes.map((m) => [
        m,
        {
          paths: 0,
          anyTime: 0,
          eligible: 0,
          reachable: 0,
          first: 0,
          firstReachable: 0,
          delayed: 0,
          miss: 0,
          checks: 0,
          ignored: 0,
          invalid: 0,
          late: 0,
          duplicate: 0,
        },
      ]),
    );
  const summary = fresh(),
    bySchedule = Object.fromEntries(times.map((t) => [t, fresh()]));
  const histories = {},
    timings = [];
  for (const [scene, series] of Object.entries(data.scenes)) {
    assert.equal(series.length, 6);
    const group = trial.register(null, series[0]);
    const logs = group.entries.map(() => ({
      any: false,
      eligible: [],
      reachable: [],
      checks: [],
      shown: [],
      anchors: [],
      invalid: 0,
      late: 0,
    }));
    for (const r of series) {
      const {
        step,
        now,
        begin,
        observedAt,
        deadline,
        planned,
        decision,
        carts,
        cartMs,
        cleared,
        screen,
      } = r;
      assert.equal(deadline, begin + 3000);
      if (step) assert.ok(begin >= series[step - 1].deadline);
      assert.deepEqual(trial.select(group, r), decision);
      const { first, second, cleared: blank } = screen;
      const ticks = [
        begin,
        observedAt,
        now,
        planned,
        cartMs,
        now + first.start,
        now + first.finish,
        now + second.start,
        now + second.finish,
        now + blank.start,
        now + blank.finish,
        cleared,
      ];
      assert.ok(ticks.every((t, i) => Number.isSafeInteger(t) && (!i || t >= ticks[i - 1])));
      assert.ok(second.start - first.finish >= 500);
      const frame = decode(first.image);
      assert.deepEqual(frame, settle(group, { rows: carts, at: cartMs }));
      assert.deepEqual(decode(second.image), frame);
      assert.deepEqual(decode(blank.image), Array(120).fill(""));
      timings.push({ scene, step, gap: second.start - first.finish, remaining: deadline - cleared });
      for (const [i, x] of group.entries.entries()) {
        const c = carts[x.item],
          log = logs[i];
        if (step >= 1 && step <= 4) log.anchors.push(x.watch.anchor());
        if (decision[i]) log.checks.push(step);
        const possible =
          c.sku === x.item && c.status === "ready" && c.count === 1 && c.total <= 100000;
        if (possible) log.any = true;
        const eligible = possible && awake(x.when, step);
        if (eligible) log.eligible.push(step);
        if (eligible && !lost(x.when, step)) log.reachable.push(step);
        if (!frame[i]) continue;
        if (!eligible || lost(x.when, step) || frame[i] !== label(x.item, c.total)) log.invalid++;
        else if (cleared >= deadline) log.late++;
        else log.shown.push(step);
      }
    }
    for (const [i, x] of group.entries.entries()) {
      const log = logs[i];
      const a = log.eligible[0] ?? null,
        b = log.reachable[0] ?? null,
        c = log.shown[0] ?? null;
      histories[[x.item, x.when, x.mode].join("-")] = {
        eligible: a,
        reachable: b,
        shown: c,
        checks: log.checks,
        anchors: log.anchors,
      };
      for (const s of [summary[x.mode], bySchedule[x.when][x.mode]]) {
        s.paths++;
        s.anyTime += Number(log.any);
        s.eligible += Number(a !== null);
        s.reachable += Number(b !== null);
        s.first += Number(a !== null && a === c);
        s.firstReachable += Number(b !== null && b === c);
        s.delayed += Number(a !== null && c !== null && a < c);
        s.miss += Number(a !== null && c === null);
        s.checks += log.checks.length;
        s.ignored += log.checks.filter((step) => lost(x.when, step)).length;
        s.invalid += log.invalid;
        s.late += log.late;
        s.duplicate += Math.max(0, log.shown.length - 1);
      }
    }
  }
  return { version: data.screen.version, summary, bySchedule, diagnostics, timings, histories };
}
function read() {
  const raw = fs.readFileSync(path.join(path.dirname(out), "measured/since-live.json"));
  assert.equal(hash(raw), pin);
  return JSON.parse(raw);
}
if (require.main === module && process.argv[2] !== "--lab") {
  const mode = process.argv[2];
  const result = { pin, ...audit(mode === "--pipe" ? JSON.parse(fs.readFileSync(0)) : read()) };
  if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
  if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
  console.table(result.summary);
}
module.exports = { audit, read, scope, register, settle, awake };
