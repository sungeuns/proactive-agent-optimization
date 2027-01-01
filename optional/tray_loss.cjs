"use strict";
// Controlled disposal of one fully received cart reply. Only --capture and
// --repeat start temporary loopback servers. Default verification is offline.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const plan = path.resolve(__dirname, "../research/tray-wire-plan.ko.md");
const fixture = path.resolve(__dirname, "../examples/rejoin/offers.json");
const file = path.resolve(__dirname, "../results/measured/tray-loss.json");
const pin = "df01fdb789802615f29e0bde4314ff72b85e71762cd9b3f6d2718c07249a6c26";
const hash = (data) => createHash("sha256").update(data).digest("hex");
const caps = [1, 5, 10, 25];
const duration = 1600;
const scenarios = caps.flatMap((batchSize) =>
  [
    ["none", false],
    ["batch", false],
    ["batch", true],
    ["item", false],
    ["item", true],
  ].map(([loss, retry]) => ({ batchSize, loss, retry })),
);
function checkTrial(r, scenario) {
  const { batchSize, loss, retry } = scenario;
  assert.deepEqual([r.batchSize, r.loss, r.retry], [batchSize, loss, retry]);
  const missing = loss === "none" ? 0 : loss === "batch" ? batchSize : 1;
  const n = retry ? missing : 0;
  const initial = Array.from({ length: 25 }, (_, i) => "S" + String(i).padStart(3, "0"));
  const batches = [];
  for (let i = 0; i < initial.length; i += batchSize)
    batches.push([1, initial.slice(i, i + batchSize)]);
  if (n) batches.push([2, initial.slice(0, n)]);
  assert.deepEqual(r.checks, batches);
  assert.equal(r.cartCount, 25 + n);
  assert.equal(r.wire.length, batches.length);
  for (const [j, row] of r.wire.entries()) {
    assert.equal(row.count, batches[j][1].length);
    assert.equal(row.reuse, j > 0);
    assert(row.request > row.sent && row.sent > 0 && row.response > row.received && row.received > 0);
  }
  assert.equal(
    r.privateBytes,
    r.wire.reduce((sum, x) => sum + x.request + x.response, 0),
  );
  assert.equal(r.total, r.privateBytes + r.publicRequest + r.publicResponse);
  const reports = initial.map((item, i) => [
    i < missing ? 2 : 1,
    item,
    String([100000, 99000, 98000, 100000, 101000][i % 5]),
  ]);
  assert.deepEqual(r.reports, [...reports.slice(missing), ...reports.slice(0, n)]);
  assert.equal(new Set(r.reports.map((x) => x[1])).size, r.reports.length);
  assert.deepEqual(r.byStep, [25 - missing, n]);
}
function normalize(record) {
  const { firstMs, lastMs, elapsedMs } = record.timing;
  // trial also checks the absolute deadline inside each report callback.
  // Its relative stopwatch starts just after the initial publication.
  const stepAt = (ms) => {
    assert(Number.isSafeInteger(ms) && ms >= 0 && ms <= elapsedMs);
    return ms < duration - 100 ? 1 : 2;
  };
  assert(Number.isSafeInteger(elapsedMs) && elapsedMs >= 0 && elapsedMs < duration * 2);
  assert.equal(stepAt(elapsedMs), record.retry ? 2 : 1);
  if (record.reports.length) {
    assert(firstMs <= lastMs);
    assert.equal(stepAt(firstMs), record.reports[0][0]);
    assert.equal(stepAt(lastMs), record.reports.at(-1)[0]);
  } else assert.deepEqual([firstMs, lastMs], [null, null]);
  const row = {};
  for (const field of [
    "batchSize",
    "loss",
    "retry",
    "cartCount",
    "publicRequest",
    "publicResponse",
    "privateBytes",
    "total",
    "checks",
    "reports",
    "wire",
  ])
    row[field] = record[field];
  row.byStep = [1, 2].map((step) => row.reports.filter(([s]) => s === step).length);
  return row;
}
function verify(data) {
  assert.equal(data.plan, hash(fs.readFileSync(plan)));
  assert.equal(data.fixture, hash(fs.readFileSync(fixture)));
  assert.equal(data.duration, duration);
  assert.equal(data.orders, 0);
  assert.equal(data.cases.length, scenarios.length);
  for (const [i, s] of scenarios.entries()) checkTrial(data.cases[i], s);
}
async function measure() {
  const { trial, recorded } = require("../tools/tray_demo.cjs");
  const cases = [];
  for (const scenario of scenarios) {
    const row = normalize(await trial({ ...recorded(25), ...scenario, approved: true, duration }));
    checkTrial(row, scenario);
    cases.push(row);
  }
  return {
    plan: hash(fs.readFileSync(plan)),
    fixture: hash(fs.readFileSync(fixture)),
    runtime: process.version,
    duration,
    orders: 0,
    cases,
  };
}
async function main(args) {
  assert(args.length === 0 || (args.length === 1 && ["--capture", "--repeat"].includes(args[0])));
  const encode = (data) => Buffer.from(JSON.stringify(data) + "\n");
  if (args[0] === "--capture") {
    const data = await measure();
    verify(data);
    fs.writeFileSync(file, encode(data), { flag: "wx" });
  }
  const raw = fs.readFileSync(file);
  if (args[0] !== "--capture") assert.equal(hash(raw), pin);
  verify(JSON.parse(raw));
  if (args[0] === "--repeat") assert.equal(hash(encode(await measure())), pin);
  console.log("Tray loss", scenarios.length, hash(raw));
}
if (require.main === module)
  main(process.argv.slice(2)).catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
module.exports = { verify, normalize };
