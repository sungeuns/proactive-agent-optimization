"use strict";
// Prospective input assumptions are recorded in research/mixed-lists-plan.ko.md.
// This is a replay over the same receipts, never additional users or displays.
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const W = require("../tools/when.js"),
  M = require("../tools/meet.js"),
  agent = require("../tools/aisle_agent.cjs");
const { load, settings, input } = require("./mixed_live.cjs"),
  { register, settle } = require("./since_live.cjs");
const { select } = require("./when_live.cjs");
const output = path.resolve(__dirname, "../results/mixed-lists.json");
function choices(store, items, budget, sources) {
  const cfg = { ...settings(store, budget), items };
  const steps = (times) => times.map((t) => cfg.slots.indexOf(t) + 1);
  const bad = store === "A" ? 2 : 7;
  const at = (t) => cfg.created + t * 3600;
  const benefits = [
    [at(1), at(bad)],
    [at(bad + 1), at(11)],
  ];
  const combined = M.publish({ notice: sources.full, benefits, approved: true });
  return {
    pricedHtml: steps(W.plan({ ...cfg, windows: [] }).times),
    currentHtml: steps(W.plan({ ...cfg, windows: [] }).times),
    sale: steps(W.review(sources.full, cfg).times),
    partial: steps(W.review(sources.part, cfg).times),
    both: M.review(combined, cfg).steps,
  };
}
// A hypothetical separate price disclosure, excluded from the public when-1
// export. Equally informed HTML gets the same fields. No stock or receipts.
function forecast(store, source, items, budget, limit, shift, once, html) {
  const { created, windows } = JSON.parse(source);
  const promised = windows
    .filter(([id]) => items.includes(id))
    .map(([id, a, b]) => [id, (a - created) / 3600, (b - created) / 3600, 98000]);
  const high = store === "A" ? 2 : 7;
  const calendar = Array.from({ length: 10 }, (_, j) => [
    j + 1,
    (j + 1 === high ? 3000 : 2000) + shift,
  ]);
  function decode(rows) {
    if (!html) return JSON.parse(JSON.stringify(rows));
    const text = rows.map((r) => "<p>" + r.join(" ") + "</p>").join("");
    const parsed = Array.from(text.matchAll(/<p>([A-Z0-9 ]+)<\/p>/g), (m) =>
      m[1].split(" ").map((x) => (/^\d+$/.test(x) ? Number(x) : x)),
    );
    assert.deepEqual(parsed, rows);
    return parsed;
  }
  const notices = decode(promised),
    fees = new Map(decode(calendar)),
    attempted = new Set();
  return (step, seen, used) => {
    if (!fees.has(step) || used >= budget) return false;
    const due = notices.filter(
      ([id, a, b, price]) =>
        !seen.has(id) &&
        (!once || !attempted.has(id)) &&
        a <= step &&
        step < b &&
        price + fees.get(step) <= limit,
    );
    for (const [id] of due) attempted.add(id);
    return due.length > 0;
  };
}
function simulate(rows, items, limit, mode, schedule) {
  const feeShown = mode === "pricedHtml";
  function within(row, price) {
    if (!feeShown) return true;
    return price + (price < row.terms.minimum ? row.terms.fee : 0) <= limit;
  }
  const adaptive = typeof schedule === "function";
  const times = adaptive ? [] : schedule;
  const group = register(null, rows[0], [mode], () => agent.watch);
  group.entries = group.entries.filter((x) => x.when === "all" && items.includes(x.item));
  assert.equal(group.entries.length, items.length);
  for (const x of group.entries) {
    x.times = times;
    x.config.ceiling = String(limit);
    x.watch = x.start(x.config);
  }
  const used = [],
    seen = new Map();
  let checks = 0;
  for (const r of rows) {
    if (adaptive && schedule(r.step, seen, used.length)) times.push(r.step);
    if (times.includes(r.step) && seen.size < items.length) used.push(r.step);
    const tasks = select(group, r);
    for (const [i, task] of tasks.entries())
      if (task && !within(r, Number(task))) {
        tasks[i] = null;
        group.entries[i].task = null;
      }
    checks += tasks.filter(Boolean).length;
    const labels = settle(group, { rows: r.carts, at: r.cartMs });
    labels.forEach((s, i) => {
      if (s) {
        const id = group.entries[i].item;
        assert(!seen.has(id) && used.includes(r.step));
        seen.set(id, r.step);
      }
    });
  }
  // Independent oracle reads only captured cart observations and the plan.
  let valid = 0,
    first = 0,
    expectedChecks = 0;
  for (const id of items) {
    const good = rows
      .filter((r) => {
        const c = r.carts[id];
        return (
          c.status === "ready" &&
          c.count === 1 &&
          c.sku === id &&
          c.currency === "KRW" &&
          c.total <= limit
        );
      })
      .map((r) => r.step);
    const due = good.find((t) => times.includes(t));
    assert.equal(seen.get(id), due);
    if (good.length) valid++;
    if (due !== undefined && due === good[0]) first++;
    expectedChecks += rows.filter(
      (r) =>
        used.includes(r.step) &&
        r.step <= (due ?? 10) &&
        r.rows.some(
          (x) => x.id === id && x.stock && Number(x.price) <= limit && within(r, Number(x.price)),
        ),
    ).length;
  }
  assert.equal(checks, expectedChecks);
  return { valid, first, hits: seen.size, checks, used };
}
function replay(index) {
  const { scenes } = load(index),
    out = {};
  for (const limit of [99999, 100000, 101000]) {
    const ledger = new Map(),
      stats = {};
    for (const store of ["A", "B"]) {
      const rows = scenes[store],
        all = rows[0].rows.map((x) => x.id);
      const sources = { full: input(store, false).text, part: input(store, true).text };
      for (let mask = 1; mask < 32; mask++) {
        const items = all.filter((_, i) => mask & (1 << i));
        function add(mode, budget, times) {
          const name = mode + budget,
            r = simulate(rows, items, limit, mode, times);
          if (!ledger.has(name)) ledger.set(name, new Set());
          const e = (stats[name] ??= {
            lists: 0,
            watches: 0,
            valid: 0,
            hits: 0,
            first: 0,
            checks: 0,
            reads: 0,
            notices: 0,
            origin: 0,
            sharedNotices: 0,
            requests: 0,
            shared: 0,
          });
          e.lists++;
          e.watches += items.length;
          for (const k of ["valid", "first", "hits", "checks"]) e[k] += r[k];
          e.reads += r.used.length;
          const shared = ledger.get(name);
          for (const t of r.used) shared.add(store + "-" + t);
          if (mode !== "currentHtml" && mode !== "pricedHtml") {
            e.notices++;
            shared.add(store + "-notice");
          }
          e.sharedNotices = e.notices ? 2 : 0;
          e.origin = shared.size - e.sharedNotices;
          e.shared = shared.size + e.checks;
          e.requests = e.reads + e.notices + e.checks;
        }
        add(
          "currentHtml",
          10,
          Array.from({ length: 10 }, (_, i) => i + 1),
        );
        add(
          "pricedHtml",
          10,
          Array.from({ length: 10 }, (_, i) => i + 1),
        );
        for (const budget of [1, 2, 4]) {
          for (const [mode, times] of Object.entries(choices(store, items, budget, sources)))
            add(mode, budget, times);
          for (const [mode, shift] of [
            ["projected", 0],
            ["predictedHtml", 0],
            ["once", 0],
            ["tooLow", -1000],
            ["tooHigh", 1000],
          ]) {
            add(
              mode,
              budget,
              forecast(
                store,
                sources.full,
                items,
                budget,
                limit,
                shift,
                mode === "once",
                mode === "predictedHtml",
              ),
            );
          }
        }
      }
    }
    const baseline = stats.currentHtml10;
    for (const r of Object.values(stats)) {
      assert.equal(r.lists, 62);
      assert.equal(r.watches, 160);
      assert.equal(r.valid, limit < 100000 ? 0 : 144);
      assert.equal(baseline.first, baseline.valid);
      assert.equal(baseline.hits, baseline.valid);
      const parity = r.hits === baseline.hits && r.first === baseline.first && r.valid > 0;
      r.ten = parity && 10 * r.requests <= baseline.requests;
      r.tenShared = parity && 10 * r.shared <= baseline.shared;
    }
    for (const budget of [1, 2, 4])
      assert.deepEqual(stats["projected" + budget], stats["predictedHtml" + budget]);
    for (const b of [1, 2, 4, 10]) {
      const f = stats["pricedHtml" + b],
        regular = stats["currentHtml" + b];
      assert.deepEqual(
        [f.hits, f.first, f.reads, f.origin, f.checks],
        [regular.hits, regular.first, regular.reads, regular.origin, f.hits],
      );
    }
    out[limit] = stats;
  }
  out.mixtures = {};
  for (const p of [1, 10, 50, 100]) {
    const combined = {};
    for (const key of ["currentHtml10", "pricedHtml10", "projected4", "predictedHtml4"]) {
      const count = (field) => p * out[100000][key][field] + (100 - p) * out[99999][key][field];
      assert.equal(count("hits"), p * 144);
      assert.equal(count("first"), p * 144);
      combined[key] = { first: count("first"), requests: count("requests"), shared: count("shared") };
    }
    out.mixtures[p] = combined;
  }
  return out;
}
if (require.main === module) {
  const result = replay(0);
  assert.deepEqual(replay(1), result);
  if (process.argv[2] === "--record")
    fs.writeFileSync(output, JSON.stringify(result, null, 2) + "\n");
  else assert.deepEqual(JSON.parse(fs.readFileSync(output)), result);
  for (const [k, rows] of Object.entries(result)) {
    console.log("ceiling", k);
    console.table(rows);
  }
}
module.exports = { simulate, choices, replay, forecast };
