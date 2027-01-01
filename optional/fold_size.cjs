"use strict";
const { trial } = require("../tools/fold_demo.cjs");
const { recorded } = require("../tools/tray_demo.cjs");
const { setTimeout: wait } = require("node:timers/promises");
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const hash = (file) =>
  require("node:crypto").createHash("sha256").update(fs.readFileSync(file)).digest("hex");
const output = path.resolve(__dirname, "../results/measured/fold-size.json");
const plan = path.resolve(__dirname, "../research/fold-size-plan.ko.md");
const pin = "e9c695eb17183fa8d360aa5f23417c836f45420f8f69eaddb69c2046046dbada";
const sizes = [0, 1, 2, 3, 5, 10, 15, 25],
  cases = [false, true].flatMap((slow) =>
    ["all", "drop", "stop"].flatMap((mode) => sizes.map((size) => ({ slow, mode, size }))),
  );
async function play({ slow, mode, size }) {
  const f = recorded(25),
    received = [];
  const start = Date.now() + 125;
  const expectedFailure = mode === "stop" ? Error("Controlled host stop") : undefined;
  let count = 0;
  const outcome = await trial({
    ...f,
    approved: true,
    publication: "json",
    fold: size > 0,
    reportSize: size || undefined,
    registeredAt: start - 5000,
    start,
    duration: 1200,
    host: slow ? 50 : 0,
    expectedFailure,
    async read(items, signal) {
      if (slow) await wait(500, undefined, { signal });
      return f.read(items);
    },
    deliver(tasks, signal) {
      signal.throwIfAborted();
      count++;
      if (expectedFailure) throw expectedFailure;
      if (mode === "drop" && count === 1) return;
      const t = Date.now() - start;
      if (t >= 1200) return;
      received.push([t, tasks.map((x) => [x.item, x.total])]);
    },
  });
  return { slow, mode, size, received, ...outcome };
}
function totals(r) {
  const timely = r.received.reduce((acc, [t, items]) => acc + (t < 940 ? items.length : 0), 0);
  const all = r.received.reduce((acc, [, items]) => acc + items.length, 0);
  return { timely, all, missed: 25 - all, saves: r.saves.length, calls: r.calls.length };
}
function check(data) {
  assert.equal(data.plan, hash(plan));
  assert.equal(data.runs.length, 2);
  const f = recorded(25),
    orig = require("../examples/rejoin/offers.json")[1].carts;
  const ready = f.items.map((sku, i) => [sku, String(orig["A" + (i % 5)].total)]);
  for (const [i, run] of data.runs.entries()) {
    const order = i ? [...cases].reverse() : cases;
    assert.equal(run.length, order.length);
    for (const [j, r] of run.entries()) {
      const { slow, mode, size } = order[j];
      const cap = size || 1;
      assert.deepEqual(
        [r.publication, r.fold, r.mode, r.slow, r.size],
        ["json", !!size, mode, slow, size],
      );
      assert.equal(r.checks.length, 1);
      assert.deepEqual(r.checks[0].items, f.items);
      assert.equal(r.wire.length, 1);
      assert.equal(r.wire[0].count, 25);
      assert(!r.wire[0].cancelled);
      assert.equal(r.saves[0][1], 0);
      assert(r.calls.length > 0 && r.calls.length <= Math.ceil(25 / cap));
      assert(
        r.saves.length === r.calls.length + 1 || (slow && r.saves.length === r.calls.length + 2),
      );
      const expected = [];
      for (const [k, call] of r.calls.entries()) {
        const offset = k * cap,
          end = Math.min(25, offset + cap);
        assert.deepEqual(call.items, f.items.slice(offset, end));
        const [saved, n] = r.saves[k + 1];
        assert.equal(n, end);
        assert(call.at >= saved && saved >= r.checks[0].at && call.at < 1200);
        if (call.ready === undefined) {
          assert(slow && k === r.calls.length - 1);
        } else {
          assert(call.ready >= call.at && call.ready < 1200);
          if (mode === "all" || (mode === "drop" && k > 0))
            expected.push([call.ready, ready.slice(offset, end)]);
        }
      }
      const v = totals(r);
      if (mode === "stop") {
        assert.equal(r.calls.length, 1);
        assert.equal(r.restoredDone, true);
      } else assert(!r.restoredDone);
      assert.equal(r.received.length, expected.length);
      for (const [k, [t, items]] of r.received.entries()) {
        assert.deepEqual(items, expected[k][1]);
        assert(t >= expected[k][0] && t < 1200);
      }
      if (!slow) assert.equal(v.timely, mode === "drop" ? 25 - cap : mode === "stop" ? 0 : 25);
    }
  }
  return data;
}
async function main(args) {
  assert(args.length === 0 || (args.length === 1 && args[0] === "--capture"));
  if (args.length) {
    assert(!fs.existsSync(output));
    const data = { plan: hash(plan), runs: [] };
    for (const order of [cases, [...cases].reverse()]) {
      const run = [];
      for (const c of order) {
        const r = await play(c);
        run.push(r);
        if (c.slow && c.mode !== "stop") console.log(c.mode, c.size, totals(r));
      }
      data.runs.push(run);
    }
    fs.writeFileSync(output, JSON.stringify(check(data)) + "\n", { flag: "wx" });
  } else assert.equal(hash(output), pin);
  check(JSON.parse(fs.readFileSync(output)));
  console.log("Fold · 96 handoff trials", hash(output));
}
module.exports = { totals, check };
if (require.main === module)
  main(process.argv.slice(2)).catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
