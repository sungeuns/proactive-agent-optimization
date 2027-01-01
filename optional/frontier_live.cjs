"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs"),
  { htmlPrice, palette, decoder, label } = require("./pricewindow_live.cjs");
const F = require("../tools/frontier.js"),
  { watch } = require("../tools/frontier_agent.cjs");
const modes = ["dailyHtml", "matchedHtml", "over", "unit", "total", "either", "first", "second"];
const profiles = ["all", "dual", "loss"];
const output = path.resolve(__dirname, "../results/frontier-live.json"),
  pins = [
    "0db8a747d7eb9306ed384cdf290c613e1913b3f208c3b0a84840989b5bd6e346",
    "f966b6004fa6aacd0130107e84e2c30a767f318d23d2e89891260aa4dc2b64ec",
  ];
function register(_, first) {
  const scope = { store: first.rows[0].id[0], country: "KR", currency: "KRW", edition: "withfee" };
  const entries = [];
  for (const mode of modes)
    for (const profile of profiles)
      for (const row of first.rows) {
        const item = row.id;
        const config = {
          scope,
          registeredAt: first.observedAt,
          registeredStep: 0,
          item,
          localId: item + "-" + mode + "-" + profile,
          price: row.price,
          unitLimit: profile === "all" ? "100000" : "97000",
          ceiling: "100000",
          approved: true,
          reserve: 1000,
          maxAge: 3000,
          until: first.observedAt + 60000,
          depth: mode === "second" ? 2 : 1,
        };
        entries.push({
          item,
          mode,
          profile,
          config,
          watch: watch(config),
          missed: false,
          task: null,
        });
      }
  return {
    scope,
    entries,
    history: [],
    stats: Object.fromEntries(modes.map((k) => [k, { sent: 0, rows: 0, steps: [] }])),
  };
}
function packet(group, snap, mode) {
  const { history, scope } = group;
  const depth = mode === "second" ? 2 : 1;
  const published = F.issue({ scope, history, approved: true, depth });
  if (["first", "second"].includes(mode)) return published;
  let rows = snap.rows.filter(([, p]) => p !== null);
  if (mode === "matchedHtml") {
    const html = published.rows.map((r) => "<p>" + r.join(" ") + "</p>").join("");
    const parsed = Array.from(html.matchAll(/<p>([AB][0-4]) (\d+) (\d+)<\/p>/g), (m) => m.slice(1));
    assert.deepEqual(parsed, published.rows);
    rows = parsed;
  } else if (mode === "over") rows = rows.map(([id, p, t]) => [id, p, String(Number(t) + 1000)]);
  else if (mode !== "dailyHtml") {
    rows = rows.filter(([id, p, t]) => {
      const baseline = Number(history[0].rows.find((x) => x[0] === id)[1]);
      if (Number(p) >= baseline) return false;
      const prior = history
        .slice(1, -1)
        .map((f) => f.rows.find((x) => x[0] === id))
        .filter((x) => x[1] !== null && Number(x[1]) < baseline);
      const price = !prior.some((x) => Number(x[1]) <= Number(p)),
        bill = !prior.some((x) => Number(x[2]) <= Number(t));
      return mode === "unit" ? price : mode === "total" ? bill : price || bill;
    });
  }
  const text = rows.length
    ? JSON.stringify([
        "front-1",
        Object.values(scope),
        0,
        snap.step,
        snap.observedAt,
        snap.validUntil,
        depth,
        rows,
      ])
    : null;
  return { rows, text };
}
function select(group, r) {
  const { step, observedAt, deadline: validUntil, terms, now } = r;
  group.step = step;
  const rows = r.rows.map((x) => {
    const p = htmlPrice(x.html);
    assert.equal(p, x.price);
    return x.stock
      ? [x.id, p, String(Number(p) + (Number(p) < terms.minimum ? terms.fee : 0))]
      : [x.id, null, null];
  });
  const snap = { step, observedAt, validUntil, rows };
  group.history.push(snap);
  if (!step || step === 11)
    return group.entries.map((x) => {
      x.task = null;
      return null;
    });
  const packets = new Map();
  for (const mode of modes) {
    const m = packet(group, snap, mode);
    packets.set(mode, m.text);
    if (m.text) {
      const s = group.stats[mode];
      s.sent++;
      s.rows += m.rows.length;
      s.steps.push(step);
    }
  }
  return group.entries.map((x) => {
    x.task = null;
    if (step === 6) x.watch = watch(x.config, JSON.parse(JSON.stringify(x.watch.checkpoint())));
    const [, p, t] = rows.find((y) => y[0] === x.item);
    // A synthetic per-device outage on each watch's first affordable observation.
    if (
      x.profile === "loss" &&
      !x.missed &&
      p !== null &&
      Number(p) <= 97000 &&
      Number(t) <= 100000
    ) {
      x.missed = true;
      return null;
    }
    const message = packets.get(x.mode);
    if (!message) return null;
    const decision = x.watch.observe(message, { step, observedAt, validUntil }, now);
    assert(["check", "closed", "quiet"].includes(decision.state));
    x.task = decision.task;
    return x.task?.price ?? null;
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
    assert.equal(series.length, 12);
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
          assert(eligible);
          log.checked.push(i);
        }
        if (screen[j]) {
          assert(eligible && r.decision[j] && !log.shown.length);
          assert.equal(screen[j], label(x.item, c.total));
          log.shown.push(i);
        }
      }
    }
    traffic[store] = group.stats;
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
        x.mode === "dailyHtml" ||
        x.mode === "second" ||
        (["first", "matchedHtml"].includes(x.mode) && x.profile !== "loss")
      )
        assert.deepEqual(log.shown, reachable.slice(0, 1));
    }
  }
  return { summary, histories, traffic, timings, diagnostics, version: data.screen.version };
}
function load(i) {
  const buf = fs.readFileSync(
    path.join(path.dirname(output), "measured", i ? "frontier-repeat.json" : "frontier-live.json"),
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
