"use strict";
// Replay the captured seller observations. An independent test starts at the
// guest receipts, so no cart or product identifier enters the public summary.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { recorder, project } = require("../tools/patrol.cjs");
const { measure } = require("../tools/patrol_signals.cjs");

const file = (name) => path.join(__dirname, "..", name);
const sha = (data) => createHash("sha256").update(data).digest("hex");
const result = file("results/patrol.json");
const source = "d86ee15befcbc8a628897d8c60cc9e3774d7b57aa2a0869a6358360b0c38d00d";
const plan = "957792fa936a297962eb4c95ab0b1e9953cd61b88687cfaf41cd99b249e81ffa";
const budgets = [9999, 10000, 10001];

function combined(a, b) {
  return { checks: a.checks + b.checks, found: a.found + b.found, timely: a.timely + b.timely };
}

function compare(trace, budget) {
  const special = measure(project(trace, "special"), budget);
  const standard = measure(project(trace, "default"), budget);
  const a = special.summary.best;
  const b = standard.summary.best;
  const independentBest = { steps: { special: a.step, default: b.step }, ...combined(a, b) };
  // Both zones must pick one identical observation. Maximize items found,
  // including later recoveries, with the earliest observation breaking ties.
  const sharedBest = special.fixed
    .map((row, step) => ({ step, ...combined(row, standard.fixed[step]) }))
    .reduce((best, row) => (row.found > best.found ? row : best));
  assert(sharedBest.found <= independentBest.found);
  return { special: special.summary, default: standard.summary, independentBest, sharedBest };
}

function replay(shop, index) {
  assert.equal(shop.reverse, index === 1);
  assert.equal(shop.orders, 0);
  assert.equal(shop.samples.length, 26);
  const session = recorder();
  for (const reading of shop.samples) session.push(reading);
  const trace = session.finish();
  return {
    reverse: shop.reverse,
    budgets: Object.fromEntries(budgets.map((limit) => [limit, compare(trace, limit)])),
  };
}

function build() {
  const raw = fs.readFileSync(file("results/measured/patrol-store.json"));
  assert.equal(sha(raw), source);
  assert.equal(sha(fs.readFileSync(file("research/patrol-plan.ko.md"))), plan);
  const sample = JSON.parse(raw);
  assert.equal(sha(fs.readFileSync(file("research/patrol-store-plan.ko.md"))), sample.plan);
  assert.equal(sample.budget, 10000);
  assert.equal(sample.stores.length, 2);
  return { plan, source, budget: sample.budget, stores: sample.stores.map(replay) };
}

function main(args) {
  assert(args.length === 1 && ["--check", "--build"].includes(args[0]));
  const output = JSON.stringify(build(), null, 2) + "\n";
  if (args[0] === "--build") fs.writeFileSync(result, output, { flag: "wx" });
  assert.equal(fs.readFileSync(result, "utf8"), output);
  console.log("Patrol: verified two stores, two zones and three budgets.", sha(output));
}

if (require.main === module) main(process.argv.slice(2));
