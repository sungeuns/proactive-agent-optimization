"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { htmlPrice, palette, decoder, label } = require("./pricewindow_live.cjs");
const { scope, register: enroll, settle } = require("./since_live.cjs");
const watch = require("../tools/aisle_agent.cjs");
const A = require("../tools/aisle.js");
const { plan } = require("../tools/when.js");
const slots = Array.from({ length: 10 }, (_, i) => i + 1);
const budgets = [1, 2, 4];
const modes = [
  "evenHtml",
  "evenJson",
  "left",
  "right",
  "starts",
  "popular",
  "windowHtml",
  "windowJson",
];
const announced = [
  [1, 3],
  [2, 6],
  [4, 9],
  [4, 10],
  [8, 11],
];
function clock(mode, budget, windows) {
  const spaced = plan({ slots, budget, windows: [] }).times;
  if (mode.startsWith("even")) return spaced;
  if (mode === "left" || mode === "right")
    return Array.from({ length: budget }, (_, i) =>
      mode === "left"
        ? 1 + Math.floor((i * slots.length) / budget)
        : Math.ceil(((i + 1) * slots.length) / budget),
    );
  if (mode === "starts")
    return [...new Set([...windows.map((r) => r[1]), ...spaced])]
      .slice(0, budget)
      .sort((a, b) => a - b);
  if (mode === "popular") {
    const choices = [],
      remaining = windows.slice();
    while (choices.length < budget) {
      const gain = (t) => remaining.filter(([, s, e]) => s <= t && t < e).length;
      const [next] = slots
        .filter((t) => !choices.includes(t))
        .sort((a, b) => gain(b) - gain(a) || a - b);
      choices.push(next);
      for (let k = remaining.length - 1; k >= 0; k--)
        if (remaining[k][1] <= next && next < remaining[k][2]) remaining.splice(k, 1);
    }
    return choices.sort((a, b) => a - b);
  }
  const text = windows.map(([id, s, e]) => "<p>" + id + " " + s + " " + e + "</p>").join("");
  const decoded =
    mode === "windowHtml"
      ? Array.from(text.matchAll(/<p>([AB][0-4]) (\d+) (\d+)<\/p>/g), ([, id, a, b]) => [id, +a, +b])
      : JSON.parse(JSON.stringify(windows));
  assert.deepEqual(decoded, windows);
  return plan({ slots, budget, windows: decoded }).times;
}
function register(_, first) {
  const group = enroll(_, first, modes, () => watch.watch);
  const windows = first.rows.map(({ id }, i) => [id, ...announced[i]]);
  const plans = {};
  for (const x of group.entries) {
    x.when = { all: 1, late: 2, lost: 4 }[x.when];
    x.times = plans[x.mode + x.when] ??= clock(x.mode, x.when, windows);
    assert.equal(new Set(x.times).size, x.when);
  }
  group.plans = plans;
  return group;
}
function select(group, r) {
  const { step, observedAt, deadline: validUntil, now } = r;
  group.step = step;
  const details = { scope, step, observedAt, validUntil, parts: 1 };
  const items = r.rows.map((x) => x.id);
  const available = r.rows.filter((x) => x.stock);
  const html = available.map((x) => [x.id, htmlPrice(x.html)]);
  const json = available.map((x) => [x.id, x.price]);
  assert.deepEqual(html, json);
  const wrap = (prices) =>
    watch.whole(details, items, A.create({ ...details, prices, approved: true }));
  const page = wrap(html),
    table = wrap(json);
  return group.entries.map((x) => {
    x.task = null;
    if (step === 6) x.watch = x.start(x.config, JSON.parse(JSON.stringify(x.watch.checkpoint())));
    if (!x.times.includes(step) || x.watch.anchor() === null) return null;
    const d = x.watch.observe(x.mode.endsWith("Html") ? page : table, now);
    assert.ok(["quiet", "check"].includes(d.state));
    x.task = d.task;
    return x.task?.price ?? null;
  });
}
if (require.main === module && process.argv[2] === "--lab") {
  lab({ register, select, settle, palette }).catch((e) => {
    console.error(e);
    process.stdin.destroy();
    process.exitCode = 1;
  });
}
const out = path.resolve(__dirname, "../results/when-live.json");
const pins = [
  "d8cd175b8353fc580078a2cacca487ccd26218b8299880983f36a4d2bd8cd87f",
  "26d985f119bdca82b15751add19da35c90afc66600657d3a4928958f065f70ee",
];
function load(i) {
  const raw = fs.readFileSync(
    path.join(path.dirname(out), "measured", i ? "when-repeat.json" : "when-live.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(raw).digest("hex"), pins[i]);
  return JSON.parse(raw);
}
function fixed(truth, budget) {
  const scores = [];
  function visit(chosen, min) {
    if (chosen.length === budget) {
      const hit = truth.filter((row) => row.some((x) => chosen.includes(x))).length;
      const first = truth.filter((row) => chosen.includes(row[0])).length;
      scores.push({ chosen, hit, first });
    } else for (let k = min; k <= slots.length; k++) visit([...chosen, k], k + 1);
  }
  visit([], 1);
  const result = { choices: scores.length };
  for (const key of ["hit", "first"]) {
    const sorted = scores.slice().sort((a, b) => b[key] - a[key]);
    result[key] = {
      best: sorted[0][key],
      bestSlots: sorted[0].chosen,
      worst: sorted.at(-1)[key],
      sum: sorted.reduce((s, x) => s + x[key], 0),
    };
  }
  return result;
}
function audit(data, trial) {
  const {
    register: beginTrial,
    select: choose,
    settle: confirm,
  } = trial ?? { register, select, settle };
  assert.equal(data.network, 0);
  assert.equal(data.orders, 0);
  assert.deepEqual(Object.keys(data.scenes), ["A", "B"]);
  const diagnostics = { adjusted: 0, largest: 0 },
    decode = decoder(data.screen.calibration, diagnostics);
  const histories = {},
    timings = [],
    summary = {},
    truth = [];
  let schedules;
  for (const [scene, series] of Object.entries(data.scenes)) {
    assert.equal(series.length, 12);
    const group = beginTrial(null, series[0]);
    if (trial) (schedules ??= {})[scene] = group.plans;
    else if (!schedules) schedules = group.plans;
    else assert.deepEqual(schedules, group.plans);
    const logs = group.entries.map(() => ({ eligible: [], seen: [], checks: [] }));
    for (const [i, r] of series.entries()) {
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
      assert.equal(step, i);
      assert.equal(deadline, begin + 3000);
      if (i) assert.ok(begin >= series[i - 1].deadline);
      assert.deepEqual(
        r.rows.map((x) => x.id),
        [0, 1, 2, 3, 4].map((j) => scene + j),
      );
      assert.deepEqual(choose(group, r), decision);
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
      assert.ok(ticks.every((t, k) => Number.isSafeInteger(t) && (!k || t >= ticks[k - 1])));
      assert.ok(second.start - first.finish >= 500);
      const frame = decode(first.image);
      assert.deepEqual(frame, confirm(group, { rows: carts, at: cartMs }));
      assert.deepEqual(decode(second.image), frame);
      assert.deepEqual(decode(blank.image), Array(120).fill(""));
      timings.push({ scene, step, gap: second.start - first.finish, remaining: deadline - cleared });
      for (const [index, x] of group.entries.entries()) {
        const cart = carts[x.item],
          log = logs[index];
        const eligible =
          cart.status === "ready" &&
          cart.count === 1 &&
          cart.sku === x.item &&
          cart.currency === "KRW" &&
          cart.total <= 100000;
        if (eligible) log.eligible.push(i);
        if (decision[index]) {
          assert.ok(x.times.includes(i));
          log.checks.push(i);
        }
        if (frame[index]) {
          assert.ok(
            x.times.includes(i) &&
              eligible &&
              decision[index] &&
              frame[index] === label(x.item, cart.total) &&
              cleared < deadline,
          );
          assert.equal(log.seen.length, 0);
          log.seen.push(i);
        }
      }
    }
    truth.push(...logs.slice(0, 5).map((x) => x.eligible));
    for (const [i, x] of group.entries.entries()) {
      const log = logs[i];
      const key = x.mode + x.when;
      histories[x.item + "-" + key] = log;
      const s = (summary[key] ??= { eligible: 0, first: 0, shown: 0, checks: 0, A: 0, B: 0 });
      s.eligible += Number(log.eligible.length > 0);
      s.first += Number(log.seen.length > 0 && log.seen[0] === log.eligible[0]);
      s.shown += log.seen.length;
      s[scene] += log.seen.length;
      s.checks += log.checks.length;
    }
  }
  const bounds = Object.fromEntries(budgets.map((b) => [b, fixed(truth, b)]));
  return {
    summary,
    histories,
    schedules,
    bounds,
    diagnostics,
    timings,
    version: data.screen.version,
  };
}
function report() {
  const first = audit(load(0)),
    second = audit(load(1));
  for (const k of ["summary", "schedules", "histories", "bounds"])
    assert.deepEqual(first[k], second[k]);
  const { version, diagnostics, timings } = second;
  return { pins, ...first, repeat: { version, diagnostics, timings } };
}
if (require.main === module && process.argv[2] !== "--lab") {
  const mode = process.argv[2];
  const result = mode === "--pipe" ? audit(JSON.parse(fs.readFileSync(0))) : report();
  if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
  if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
  console.table(result.summary);
}
module.exports = { audit, report, load, fixed, select, announced };
