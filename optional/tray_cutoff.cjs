"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { setTimeout: delay } = require("node:timers/promises");
const hash = (s) => require("node:crypto").createHash("sha256").update(s).digest("hex");
const file = path.resolve(__dirname, "../results/measured/tray-cutoff.json");
const plan = path.resolve(__dirname, "../research/tray-cutoff-plan.ko.md");
const pin = "ffbf769885a0b6730d69eed1067f88c03700096a2eaecad020e7483271dd3ead";
const costs = [10, 40, 80],
  caps = [1, 5, 10, 15, 25, "lead"];
async function sample(cost, cap) {
  const { recorded, trial } = require("../tools/tray_demo.cjs");
  const f = recorded(25),
    at = [],
    started = [];
  const r = await trial({
    ...f,
    approved: true,
    batchSize: cap === "lead" ? 25 : cap,
    firstBatchSize: cap === "lead" ? 5 : undefined,
    duration: 1000,
    read: async (names, signal) => {
      started.push(names.length);
      await delay(170 + cost * names.length, undefined, { signal });
      return f.read(names);
    },
    onReport(t, signal) {
      signal.throwIfAborted();
      at.push(Date.now() - (t.before - 1000));
    },
  });
  return {
    cost,
    cap,
    started,
    at,
    wires: r.wire,
    public: r.publicRequest + r.publicResponse,
    bytes: r.total,
    reports: r.reports,
  };
}
function grade(r) {
  let confirmed = 0,
    cancelled = 0,
    bytes = r.public;
  for (const x of r.wires) {
    if (x.cancelled) cancelled += x.count;
    else confirmed += x.count;
    bytes += x.request + x.response;
  }
  return { confirmed, cancelled, unsent: 25 - confirmed - cancelled, bytes };
}
function validate(data) {
  assert.equal(hash(fs.readFileSync(plan)), data.plan);
  assert.equal(data.runs.length, 2);
  const pairs = costs.flatMap((cost) => caps.map((cap) => [cost, cap]));
  for (const [i, run] of data.runs.entries()) {
    assert.equal(run.length, pairs.length);
    for (const [j, r] of run.entries()) {
      assert.deepEqual([r.cost, r.cap], pairs[i ? pairs.length - j - 1 : j]);
      const { confirmed, cancelled, unsent, bytes } = grade(r);
      assert.equal(bytes, r.bytes);
      assert.equal(r.public, 1460);
      assert.deepEqual(
        r.started,
        r.wires.map((x) => x.count),
      );
      assert.equal(r.at.length, r.reports.length);
      assert(
        r.at.every((t, k) => Number.isInteger(t) && t >= 0 && t < 1000 && (!k || t >= r.at[k - 1])),
      );
      assert(confirmed >= r.reports.length && unsent >= 0 && cancelled >= 0);
      let left = 25;
      for (const [k, x] of r.wires.entries()) {
        assert.equal(x.count, Math.min(left, r.cap === "lead" ? (k ? 25 : 5) : r.cap));
        if (x.cancelled) assert(k === r.wires.length - 1 && x.request > 0 && x.response === 0);
        else assert(x.sent > 0 && x.received > 0);
        left -= x.count;
      }
      const source = require("../examples/rejoin/offers.json")[1].carts;
      for (const [k, x] of r.reports.entries()) {
        assert.deepEqual(x, [
          1,
          "S" + String(k).padStart(3, "0"),
          String(source["A" + (k % 5)].total),
        ]);
      }
      if (confirmed > 0) assert(r.reports.length > 0);
    }
  }
  return data;
}
async function main(args) {
  assert(args.length === 0 || (args.length === 1 && args[0] === "--capture"));
  if (args.length) {
    assert(!fs.existsSync(file));
    const runs = [];
    for (const i of [0, 1]) {
      const run = [],
        pairs = costs.flatMap((cost) => caps.map((cap) => [cost, cap]));
      for (const [cost, cap] of i ? pairs.reverse() : pairs) {
        const row = await sample(cost, cap);
        run.push(row);
        console.log(i, cost, cap, row.reports.length, row.bytes);
      }
      runs.push(run);
    }
    fs.writeFileSync(
      file,
      JSON.stringify(validate({ plan: hash(fs.readFileSync(plan)), runs })) + "\n",
      { flag: "wx" },
    );
  }
  const raw = fs.readFileSync(file);
  if (!args.length) assert.equal(hash(raw), pin);
  validate(JSON.parse(raw));
  console.log("Tray · 36 enforced deadlines", hash(raw));
}
module.exports = { grade, validate };
if (require.main === module)
  main(process.argv.slice(2)).catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
