"use strict";

// Compare the anonymised replay with actual in-process Twin sessions.
// Only --record/--replay need the price survey. Cart responses are synthetic.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { csv, source } = require("./twin_queue.cjs");
const { pins } = require("./windowcap_transfer.cjs");
const replica = require("./patience_replica.cjs");
const { scenario, order, run, terms, encode } = require("./patience_target.cjs");
const { start } = require("../tools/twin_agent.cjs");
const out = path.join(__dirname, "../results/patience-session.json");
const month = "2026-07",
  days = 14,
  size = 10000,
  limit = 100;
const scope = { store: "synthetic", currency: "MYR" };
const money = (n) => Math.floor(n / 100) + "." + String(n % 100).padStart(2, "0");
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
const free = new Set([3, 6, 9, 12]);
function summary(found, selected, masks) {
  const bytes = Buffer.alloc(2 * size);
  let within = 0,
    one = 0,
    any = 0;
  found.forEach((day, i) => {
    bytes.writeInt16LE(day, i * 2);
    if (day < 0) return;
    any++;
    const event = masks[i];
    assert.ok(event.actual & (1 << day));
    if (event.strict && day >= event.start && day < event.end) {
      within++;
      if (event.end === event.start + 1) one++;
    }
  });
  const checks = selected.flat().length;
  assert.equal(any, checks);
  assert.equal(new Set(selected.flat()).size, checks);
  assert.ok(selected.length === days && selected.every((list) => list.length <= limit));
  return {
    month,
    size,
    days,
    limit,
    goalPercent: 20,
    feePercent: 5,
    waivedDays: [...free],
    sourceSha256: pins[month],
    foundInt16LESha256: sha(bytes),
    orderedSelectionsSha256: sha(JSON.stringify(selected)),
    daily: selected.map((a) => a.length),
    checks,
    within,
    one,
    any,
  };
}

function replay(active) {
  const data = JSON.parse(fs.readFileSync(replica.out));
  const flags = replica.unpack(data.panels)[month];
  const masks = flags.map((f) => scenario(f, 20, "waiver"));
  const approved = order(month, 0);
  const trial = run(masks, approved, "current", limit);
  const ordered = [],
    history = [];
  const seen = new Set();
  for (let d = 0; d < days; d++) {
    const first = [],
      old = [];
    for (const id of approved) {
      const hit = trial.found[id - 1];
      if (hit >= 0 && hit < d) continue;
      if (masks[id - 1].current & (1 << d)) {
        (seen.has(id) ? old : first).push(id);
        seen.add(id);
      }
    }
    // All selected requests pass in this scenario, so simultaneous ties
    // retain registration order. An unselected candidate is still seen.
    const picks = first.concat(old).slice(0, limit);
    for (const id of picks) {
      assert.equal(trial.found[id - 1], d);
      seen.delete(id);
    }
    ordered.push(picks);
    history.push(new Set(seen));
  }
  const baseline = summary(trial.found, ordered, masks);
  assert.equal(baseline.checks, trial.checks);
  const ref = data.cells["20_waiver"].monthly[month];
  for (const k of ["checks", "within", "one", "any"])
    assert.equal(baseline[k], ref.scores.current100[k]);
  assert.deepEqual(baseline.daily, ref.dailyCurrent[100]);
  if (!active) return baseline;

  const { lines } = source(month, pins[month]);
  const budgets = lines.map((prices, i) => {
    const masksFromPrice = encode(prices);
    for (const k of [0, 1, 4, 5, 6, 7]) assert.equal(masksFromPrice[k], flags[i][k]);
    return terms(prices[0], 20);
  });
  const config = {
    ...scope,
    priority: "unseen",
    registeredAt: 0,
    expiresAt: 15 * 86400,
    maxAge: 30,
    approved,
    baseline: csv(lines, 0),
    budget: budgets.map(({ ceiling }, i) => ({ before: i + 1, ceiling: money(ceiling) })),
  };
  const found = new Int16Array(size).fill(-1),
    selected = [];
  let saved;
  for (let d = 0; d < days; d++) {
    const session = start(config, saved);
    if (saved) assert.deepEqual(session.checkpoint(), saved);
    const day = d + 1,
      observedAt = 86400 * day;
    const fee = (i) => (free.has(day) ? 0 : budgets[i].charge);
    const rows = [];
    for (let i = 0; i < size; i++)
      if (found[i] < 0 && lines[i][day])
        rows.push({
          before: i + 1,
          price: money(lines[i][day]),
          minFee: money(fee(i)),
        });
    const tasks = session.plan({
      ...scope,
      observedAt,
      now: observedAt + 1,
      limit,
      current: csv(lines, day),
      fees: { ...scope, observedAt, confirmed: true, rows },
    });
    const picks = tasks.map((t) => t.before);
    assert.deepEqual(picks, ordered[d]);
    selected.push(picks);
    for (const t of tasks) {
      const i = t.before - 1,
        price = lines[i][day],
        extra = fee(i);
      assert.equal(found[i], -1);
      assert.equal(t.to, money(price));
      const quote = {
        ...scope,
        before: t.before,
        quantity: 1,
        observedAt: observedAt + 2,
        available: true,
        price: money(price),
        extra: money(extra),
        total: money(price + extra),
      };
      assert.ok(session.accepts(t, quote, observedAt + 3));
      assert.ok(session.remove(t.before));
      assert.equal(session.accepts(t, quote, observedAt + 3), false);
      found[i] = d;
    }
    saved = JSON.parse(JSON.stringify(session.checkpoint()));
    assert.deepEqual(new Set(saved.previous), history[d]);
    assert.deepEqual(
      saved.pending,
      approved.filter((id) => found[id - 1] === -1),
    );
  }
  assert.deepEqual(found, trial.found);
  const result = summary(found, selected, masks);
  assert.deepEqual(result, baseline);
  return result;
}

if (require.main === module) {
  const action = process.argv[2] ?? "--check";
  assert.ok(["--record", "--replay", "--check"].includes(action) && process.argv.length <= 3);
  const report = replay(action !== "--check");
  if (action === "--record") fs.writeFileSync(out, JSON.stringify(report, null, 2) + "\n");
  else assert.deepEqual(report, JSON.parse(fs.readFileSync(out)));
  console.log("Patience", action, report);
}
module.exports = { out, replay };
