"use strict";
// Exercise the real loopback subscription. Only the host's cart, checkpoint
// and notification callbacks are in memory.
const test = require("node:test"),
  assert = require("node:assert/strict"),
  { setTimeout: delay } = require("node:timers/promises");
const { run } = require("../tools/refill_agent.cjs"),
  { group } = require("../tools/refill.cjs"),
  { feed, serve } = require("../tools/rejoin_serve.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const ids = (tasks) => tasks.map((t) => t.item);
const receipt = (task) => ({
  ...scope,
  item: task.item,
  step: task.step,
  forTask: task,
  available: true,
  quantity: 1,
  price: task.price,
  extra: "3000",
  total: task.total,
  observedAt: Date.now(),
});
async function fixture(t, size, maxChecks = 1) {
  const source = feed(),
    controller = new AbortController(),
    now = Date.now();
  const grants = Array.from({ length: size }, (_, i) => ({
    format: "meter-1",
    scope,
    item: "A" + i,
    localId: "watch-" + i,
    approved: true,
    depth: 2,
    registeredStep: 0,
    registeredAt: now - 60000,
    until: now + 20000,
    reserve: 20,
    maxAge: 9000,
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    maxChecks,
  }));
  const saves = [],
    checks = [],
    reports = [],
    opens = [],
    hooks = {};
  function publish(step, at, until) {
    source.publish({
      scope,
      step,
      observedAt: at,
      validUntil: until,
      depth: 2,
      rows: grants.map((g) => [g.item, "97000", "100000"]),
    });
  }
  const server = await serve({
    source,
    port: 0,
    approved: true,
    sync() {
      const at = Date.now();
      opens.push(at);
      if (hooks.open) hooks.open(at);
      else if (opens.length === 1) publish(1, at, at + 10000);
    },
  });
  t.after(async () => {
    controller.abort();
    await server.close();
  });
  const config = {
    grants,
    port: Number(new URL(server.url).port),
    signal: controller.signal,
    retries: 0,
    timeoutMs: 5000,
    async save(cp, signal) {
      await hooks.save?.(cp, signal);
      saves.push(structuredClone(cp));
    },
    quoteMany(tasks, signal) {
      assert(!signal.aborted);
      assert(saves.length);
      checks.push(tasks);
      return hooks.quote ? hooks.quote(tasks, signal) : tasks.map(receipt);
    },
    async reportMany(tasks, signal) {
      assert(!signal.aborted);
      assert(tasks.length && Object.isFrozen(tasks) && tasks.every(Object.isFrozen));
      assert(tasks.every((task) => checks.at(-1).includes(task)));
      assert.equal(new Set(tasks.map((task) => task.before)).size, 1);
      for (const task of tasks) {
        const i = grants.findIndex((g) => g.item === task.item);
        assert(saves.at(-1).state[3][i][1]);
      }
      reports.push(tasks);
      await hooks.report?.(tasks, signal);
    },
  };
  return {
    source,
    controller,
    grants,
    opens,
    saves,
    checks,
    reports,
    hooks,
    publish,
    run: (options = {}) => run({ ...config, ...options }),
    restore: () => group(grants, saves.at(-1)),
  };
}

test("Reject ambiguous or incompatible delivery and publication options before connecting", async (t) => {
  const f = await fixture(t, 1);
  for (const options of [
    { quoteMany: undefined, quote: receipt },
    { report: () => {} },
    { report: null },
    { reportMany: undefined },
    { reportMany: true },
    { reportMany: null, report: () => {} },
    { reportMany: undefined, report: () => {}, reportSize: 1 },
    { quoteMany: undefined, quote: receipt, reportSize: 5 },
    ...[0, -1, 101, 1.5, "5", NaN, false, null].map((reportSize) => ({ reportSize })),
    { publication: "table", recovery: "repeat" },
    ...[null, false, "", "html", "JSON"].map((publication) => ({ publication })),
  ])
    await assert.rejects(f.run(options));
  assert.equal(f.opens.length, 0);
  assert.deepEqual(f.saves, []);
});

test("One reservation and one durable handoff per completed partition, including the smaller first one", async (t) => {
  const f = await fixture(t, 25, 2);
  f.hooks.report = (tasks) => {
    assert.throws(() => tasks.reverse(), TypeError);
    assert.throws(() => (tasks[0].total = "1"), TypeError);
    assert.equal(f.saves.length, f.reports.length + 1);
  };
  await f.run({ firstBatchSize: 5, batchSize: 25, recovery: "repeat", publication: "json" });
  assert.deepEqual(
    f.checks.map((tasks) => tasks.length),
    [5, 20],
  );
  assert.deepEqual(f.reports, f.checks);
  assert.deepEqual(ids(f.reports.flat()), ids(f.grants));
  assert.deepEqual(
    f.saves.map((cp) => cp.state[3].filter(([, closed]) => closed).length),
    [0, 5, 25],
  );
  assert(f.saves[0].state[3].every(([used]) => used === 1));
  assert(f.restore().done());
  await f.run({ saved: f.saves.at(-1) });
  assert.equal(f.opens.length, 1);
  assert.equal(f.reports.length, 2);
});

test("One 25-item cart reply supports independent, serial report sizes", async (t) => {
  for (const reportSize of [1, 5, 10, 25, 100]) {
    const f = await fixture(t, 25);
    let complete = 0;
    f.hooks.report = async (tasks) => {
      // Only this chunk and the earlier ones have been committed so far.
      const end = Math.min(25, complete + reportSize);
      assert.deepEqual(ids(tasks), ids(f.grants.slice(complete, end)));
      assert.deepEqual(
        f.saves.at(-1).state[3],
        f.grants.map((_, i) => [1, i < end, false]),
      );
      await delay(1);
      complete = end;
    };
    await f.run({ batchSize: 25, reportSize });
    assert.equal(complete, 25);
    assert.deepEqual(f.checks.map(ids), [ids(f.grants)]);
    assert.equal(f.reports.length, Math.ceil(25 / reportSize));
    assert.equal(f.saves.length, f.reports.length + 1);
  }
});

test("Count accepted rows only and flush a short remainder at every response boundary", async (t) => {
  const f = await fixture(t, 12);
  f.hooks.quote = (tasks) =>
    tasks.map((task) => (["A1", "A4", "A8"].includes(task.item) ? null : receipt(task)));
  await f.run({ batchSize: 6, reportSize: 3 });
  assert.equal(f.checks.length, 2);
  assert.deepEqual(f.reports.map(ids), [
    ["A0", "A2", "A3"],
    ["A5"],
    ["A6", "A7", "A9"],
    ["A10", "A11"],
  ]);
  assert.equal(f.saves.length, 5);
});

for (const failure of ["host", "caller"])
  test(
    failure + " interruption in the first report preserves unclosed rows and spent checks",
    async (t) => {
      const f = await fixture(t, 25, 2);
      const reason = Error("handoff interrupted");
      f.hooks.report = () => {
        if (failure === "host") throw reason;
        f.controller.abort(reason);
        return new Promise(() => {});
      };
      await assert.rejects(f.run({ reportSize: 5 }), (e) => e === reason);
      assert.equal(f.saves.length, 2);
      assert.deepEqual(f.reports.map(ids), [ids(f.grants.slice(0, 5))]);
      assert.deepEqual(f.checks.map(ids), [ids(f.grants)]);
      assert.deepEqual(
        f.restore().checkpoint().state[3],
        f.grants.map((_, i) => [1, i < 5, i >= 5]),
      );
      assert(!f.restore().done());
    },
  );

test("A report crossing its deadline cannot close the rest of the same cart response", async (t) => {
  const f = await fixture(t, 7);
  for (const g of f.grants.slice(0, 5)) g.maxAge = 400;
  let early;
  f.hooks.report = (_, signal) => {
    if (f.reports.length === 1) {
      early = signal;
      return new Promise(() => {});
    }
    assert(early.aborted);
  };
  await f.run({ reportSize: 2 });
  assert.deepEqual(f.checks.map(ids), [ids(f.grants.slice(0, 5)), ["A5", "A6"]]);
  assert.deepEqual(f.reports.map(ids), [
    ["A0", "A1"],
    ["A5", "A6"],
  ]);
  assert.deepEqual(
    f.restore().checkpoint().state[3],
    f.grants.map((_, i) => [1, i < 2 || i >= 5, false]),
  );
});

test("Single-item reporting still commits and hands off each item before the next one", async (t) => {
  const f = await fixture(t, 4);
  const seen = [];
  await f.run({
    reportMany: undefined,
    report(task) {
      seen.push(task);
      assert.equal(f.saves.length, seen.length + 1);
      assert.equal(f.saves.at(-1).state[3].filter(([, closed]) => closed).length, seen.length);
    },
  });
  assert.deepEqual(f.checks, [seen]);
  assert.equal(seen.length, 4);
});

test("Keep only the valid carts in request order and never hand off an empty result", async (t) => {
  const f = await fixture(t, 36);
  f.hooks.quote = (tasks) => {
    if (f.checks.length === 2) return null;
    if (f.checks.length === 3) return tasks.map(() => null);
    const q = tasks.map(receipt);
    [q[0], q[1]] = [q[1], q[0]];
    q[3].observedAt = tasks[3].at - 1;
    q[4].forTask = structuredClone(tasks[4]);
    q[5].available = false;
    q[6].quantity = 2;
    q[7].store = "other";
    q[8] = null;
    Object.assign(q[9], { extra: "2000", total: "99000" });
    q[10].step++;
    return q;
  };
  await f.run({ batchSize: 12 });
  assert.equal(f.checks.length, 3);
  assert.deepEqual(f.reports.map(ids), [["A2", "A11"]]);
  assert.equal(f.saves.length, 2);
  assert.equal(f.saves[1].state[3].filter(([, closed]) => closed).length, 2);
  assert(f.restore().done());
});

test("Malformed response fails before any accepted prefix can be committed", async (t) => {
  const f = await fixture(t, 3);
  f.hooks.quote = ([a, b]) => [receipt(a), receipt(b), "missing"];
  await assert.rejects(f.run());
  assert.equal(f.saves.length, 1);
  assert(f.saves[0].state[3].every(([used, closed]) => used === 1 && !closed));
  assert.deepEqual(f.reports, []);
});

test("Report partitions respect both the earlier deadline and reserve, even for singletons", async (t) => {
  const f = await fixture(t, 6);
  for (const i of [1, 3, 4]) f.grants[i].maxAge = 3000;
  for (const i of [2, 3]) f.grants[i].reserve = 200;
  await f.run();
  assert.deepEqual(f.reports.map(ids), [["A3"], ["A1", "A4"], ["A2"], ["A0", "A5"]]);
  assert.deepEqual(f.reports, f.checks);
  assert.equal(f.saves.length, 5);
});

test("A depleted reserve after reservation spends the allowance without starting those carts", async (t) => {
  const f = await fixture(t, 4);
  for (const i of [1, 2]) Object.assign(f.grants[i], { maxAge: 1600, reserve: 1200 });
  f.hooks.save = async () => {
    if (!f.saves.length) await delay(450);
  };
  await f.run();
  assert(f.saves[0].state[3].every(([used]) => used === 1));
  assert.deepEqual(f.checks.map(ids), [["A0", "A3"]]);
  assert.deepEqual(f.reports, f.checks);
});

for (const phase of ["quote", "save", "report"])
  test("Expiry during " + phase + " leaves later partitions available", async (t) => {
    const f = await fixture(t, 4);
    for (const i of [0, 2]) f.grants[i].maxAge = 400;
    let expired;
    f.hooks[phase] = (value, signal) => {
      if (phase === "save") {
        if (f.saves.length === 1) return delay(450);
      } else if (value[0].item === "A0") {
        expired = signal;
        return new Promise(() => {});
      } else if (phase === "quote") return value.map(receipt);
    };
    await f.run();
    if (phase !== "save") assert(expired.aborted);
    assert.deepEqual(f.checks.map(ids), [
      ["A0", "A2"],
      ["A1", "A3"],
    ]);
    assert.deepEqual(f.reports.map(ids), phase === "report" ? f.checks.map(ids) : [["A1", "A3"]]);
    assert.equal(f.saves.length, phase === "quote" ? 2 : 3);
    assert(f.restore().done());
  });

test("A failed terminal save suppresses the entire handoff", async (t) => {
  const f = await fixture(t, 3);
  const fault = Error("failed write");
  f.hooks.save = () => {
    if (f.saves.length) throw fault;
  };
  await assert.rejects(f.run(), (e) => e === fault);
  assert.equal(f.saves.length, 1);
  assert.deepEqual(f.reports, []);
  await f.run({ saved: f.saves[0] });
  assert.equal(f.opens.length, 1);
});

test("Restart after a failed handoff checks only the rejected row on the next observation", async (t) => {
  const f = await fixture(t, 4, 2);
  const fault = Error("host crashed");
  let due;
  f.hooks.open = (at) => {
    if (!due) f.publish(1, at, (due = at + 650));
    else if (at >= due) f.publish(2, at, at + 10000);
  };
  f.hooks.quote = (tasks) => tasks.map((task) => (task.item === "A2" ? null : receipt(task)));
  f.hooks.report = () => {
    throw fault;
  };
  await assert.rejects(f.run(), (e) => e === fault);
  assert.deepEqual(f.reports.map(ids), [["A0", "A1", "A3"]]);
  assert.equal(f.restore().resumeAt(), due);
  f.hooks.quote = f.hooks.report = undefined;
  while (Date.now() < due) await delay(due - Date.now());
  await f.run({ saved: f.saves.at(-1) });
  assert.deepEqual(f.checks.map(ids), [ids(f.grants), ["A2"]]);
  assert.deepEqual(f.reports.map(ids), [["A0", "A1", "A3"], ["A2"]]);
  assert.equal(f.reports[1][0].step, 2);
  assert(f.restore().done());
});

for (const origin of ["caller", "merchant"])
  test(origin + " stop cancels the grouped report and prevents a second partition", async (t) => {
    const f = await fixture(t, 4, 2);
    const reason = Error("cancelled");
    let pending;
    f.hooks.report = (_, signal) => {
      pending = signal;
      if (origin === "caller") f.controller.abort(reason);
      else f.source.stop();
      return new Promise(() => {});
    };
    const job = f.run({ batchSize: 2 });
    if (origin === "caller") await assert.rejects(job, (e) => e === reason);
    else {
      await job;
      assert(f.restore().done());
    }
    assert(pending.aborted);
    assert.deepEqual(f.reports.map(ids), [["A0", "A1"]]);
    assert.equal(f.checks.length, 1);
    assert(f.saves[1].state[3].slice(0, 2).every(([, closed]) => closed));
  });
