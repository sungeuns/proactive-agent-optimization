"use strict";
// Single-machine fetch against the shipped SSE service. Host calls are local.
const test = require("node:test"),
  assert = require("node:assert/strict"),
  { setTimeout: delay } = require("node:timers/promises");
const { run } = require("../tools/refill_agent.cjs"),
  { group } = require("../tools/refill.cjs"),
  { feed, serve } = require("../tools/rejoin_serve.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const answer = (task) => ({
  ...scope,
  item: task.item,
  step: task.step,
  quantity: 1,
  forTask: task,
  available: true,
  price: task.price,
  extra: "3000",
  total: task.total,
  observedAt: Date.now(),
});
const ids = (tasks) => tasks.map((t) => t.item).sort();
async function fixture(t, size, maxChecks = 1) {
  const source = feed(),
    controller = new AbortController(),
    now = Date.now();
  const grants = Array.from({ length: size }, (_, i) => ({
    format: "meter-1",
    scope,
    item: "S" + i,
    localId: "watch" + i,
    depth: 2,
    approved: true,
    registeredAt: now - 60000,
    registeredStep: 0,
    reserve: 20,
    maxAge: 9000,
    until: now + 20000,
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    maxChecks,
  }));
  const openings = [],
    saved = [],
    calls = [],
    reports = [],
    hooks = {};
  const server = await serve({
    source,
    port: 0,
    approved: true,
    sync: () => {
      openings.push(Date.now());
      hooks.open?.();
    },
  });
  t.after(async () => {
    controller.abort();
    await server.close();
  });
  const config = {
    port: Number(new URL(server.url).port),
    grants,
    signal: controller.signal,
    timeoutMs: 5000,
    retries: 0,
    save: async (state, signal) => {
      await hooks.save?.(state, signal);
      saved.push(JSON.parse(JSON.stringify(state)));
    },
    quoteMany: (tasks, signal) => {
      assert(Object.isFrozen(tasks));
      assert(tasks.length && tasks.every(Object.isFrozen));
      assert(!signal.aborted);
      assert(saved.length > 0);
      calls.push(tasks);
      return hooks.quote ? hooks.quote(tasks, signal) : tasks.map(answer);
    },
    report: async (task, signal) => {
      assert(!signal.aborted);
      const slot = grants.findIndex((g) => g.item === task.item);
      assert(saved.at(-1).state[3][slot][1]);
      assert(calls.some((batch) => batch.includes(task)));
      await hooks.report?.(task, signal);
      reports.push(task);
    },
  };
  const publish = (step = 1, observedAt = Date.now(), validUntil = observedAt + 10000) =>
    source.publish({
      scope,
      step,
      observedAt,
      validUntil,
      depth: 2,
      rows: grants.map((g) => [g.item, "97000", "100000"]),
    });
  return {
    grants,
    source,
    controller,
    calls,
    reports,
    saved,
    openings,
    hooks,
    publish,
    run: (props = {}) => run({ ...config, ...props }),
    restore: () => group(grants, saved.at(-1)),
  };
}

test("Select exactly one lookup API and check all batch limits before opening a stream", async (t) => {
  const f = await fixture(t, 1);
  f.publish();
  for (const option of [
    { quote: answer },
    { quoteMany: undefined },
    { quoteMany: true },
    { concurrency: 2 },
    { quoteMany: undefined, quote: answer, batchSize: 1 },
    ...[0, 101, -1, 1.5, "25", null, NaN].map((batchSize) => ({ batchSize })),
  ])
    await assert.rejects(f.run(option));
  assert.equal(f.openings.length, 0);
  assert.deepEqual(f.calls, []);
});

test("One hundred frozen reservations are committed before the first of four default batches", async (t) => {
  const f = await fixture(t, 100);
  let running = false;
  f.publish();
  f.hooks.quote = async (tasks) => {
    assert(!running);
    running = true;
    assert.equal(f.saved[0].state[3].length, 100);
    assert(f.saved[0].state[3].every(([used, closed]) => used === 1 && !closed));
    await delay(1);
    running = false;
    return tasks.map(answer);
  };
  await f.run();
  assert.deepEqual(
    f.calls.map((x) => x.length),
    [25, 25, 25, 25],
  );
  assert.deepEqual(ids(f.calls.flat()), ids(f.grants));
  assert.deepEqual(ids(f.reports), ids(f.grants));
  assert(f.restore().done());
  await f.run({ saved: f.saved.at(-1) });
  assert.equal(f.openings.length, 1);
});

test("Explicit lookup caps include one, partial final batches and the full group", async (t) => {
  for (const [count, batchSize, expected] of [
    [2, 1, [1, 1]],
    [27, 7, [7, 7, 7, 6]],
    [100, 100, [100]],
  ]) {
    const f = await fixture(t, count);
    f.publish();
    await f.run({ batchSize });
    assert.deepEqual(
      f.calls.map((x) => x.length),
      expected,
    );
    assert.deepEqual(ids(f.reports), ids(f.grants));
  }
});

test("Check each receipt against its original position, exact task identity, prices and scope", async (t) => {
  const f = await fixture(t, 12);
  f.publish();
  f.hooks.quote = (tasks) => {
    const q = tasks.map(answer);
    [q[0], q[1]] = [q[1], q[0]];
    q[2].forTask = structuredClone(tasks[2]);
    q[3].available = false;
    q[4].observedAt = tasks[4].at - 1;
    q[5].quantity = 2;
    q[6].store = "different";
    Object.assign(q[7], { price: "96000", extra: "4000" });
    Object.assign(q[8], { extra: "2000", total: "99000" });
    q[9] = null;
    q[10] = {};
    return q;
  };
  await f.run();
  assert.equal(f.calls.length, 1);
  assert.deepEqual(f.reports, [f.calls[0][11]]);
  assert(f.restore().done());
});

test("A malformed response rejects the whole batch before any good prefix can be committed", async (t) => {
  const f = await fixture(t, 2);
  f.publish();
  for (const bad of [
    ([task]) => [answer(task)],
    (tasks) => [...tasks.map(answer), null],
    (tasks) => ({ answers: tasks.map(answer) }),
    ([task]) => {
      const a = [answer(task)];
      a.length = 2;
      return a;
    },
    ...[undefined, false, 1, "", []].map((x) => ([task]) => [answer(task), x]),
  ]) {
    const before = f.saved.length;
    f.hooks.quote = bad;
    await assert.rejects(f.run({ retries: 1 }), (e) => e.name !== "TimeoutError");
    assert.equal(f.saved.length, before + 1);
    assert(f.saved.at(-1).state[3].every(([used, closed]) => used === 1 && !closed));
    assert.deepEqual(f.reports, []);
    assert.equal(f.openings.length, f.calls.length);
  }
});

test("A null response spends the entire batch and does not interrupt later batches", async (t) => {
  const f = await fixture(t, 6);
  f.publish();
  f.hooks.quote = (tasks) =>
    f.calls.length === 1 ? null : f.calls.length === 2 ? [null, null] : tasks.map(answer);
  await f.run({ batchSize: 2 });
  assert.equal(f.calls.length, 3);
  assert.deepEqual(ids(f.reports), ids(f.calls[2]));
  assert(f.restore().done());
});

test("An earlier deadline goes first, times out independently and never mixes reserve values", async (t) => {
  const f = await fixture(t, 6);
  f.grants[1].maxAge = 350;
  for (const i of [2, 3, 4]) f.grants[i].maxAge = 2000;
  f.grants[3].reserve = 150;
  f.hooks.open = () => f.publish();
  let early;
  f.hooks.quote = (tasks, signal) => {
    const reserves = tasks.map((x) => f.grants.find((g) => g.item === x.item).reserve);
    for (const properties of [reserves, tasks.map((x) => x.before), tasks.map((x) => x.step)])
      assert.equal(new Set(properties).size, 1);
    if (tasks.some((x) => x.item === "S1")) {
      early = signal;
      return new Promise(() => {});
    }
    assert(early.aborted);
    return tasks.map(answer);
  };
  await f.run();
  assert.equal(f.calls.length, 4);
  assert.deepEqual(ids(f.calls[0]), ["S1"]);
  const deadlines = f.calls.map((a) => a[0].before);
  assert.deepEqual(
    deadlines,
    deadlines.toSorted((a, b) => a - b),
  );
  assert.deepEqual(ids(f.reports), ["S0", "S2", "S3", "S4", "S5"]);
});

test("A slow reservation write skips expired work without sacrificing live carts", async (t) => {
  const f = await fixture(t, 3);
  f.grants[1].maxAge = 250;
  f.hooks.open = () => f.publish();
  f.hooks.save = async () => {
    if (!f.saved.length) await delay(350);
  };
  await f.run();
  assert(f.saved[0].state[3].every(([used]) => used === 1));
  assert.deepEqual(ids(f.calls.flat()), ["S0", "S2"]);
  assert.deepEqual(ids(f.reports), ["S0", "S2"]);
});

test("One local report expiring does not discard the still-live group behind it", async (t) => {
  const f = await fixture(t, 3);
  f.grants[1].maxAge = 350;
  f.hooks.open = () => f.publish();
  let short;
  f.hooks.report = (task, signal) => {
    if (task.item === "S1") {
      short = signal;
      return new Promise(() => {});
    }
    assert(short.aborted);
  };
  await f.run();
  assert.deepEqual(f.calls.map(ids), [["S1"], ["S0", "S2"]]);
  assert.deepEqual(ids(f.reports), ["S0", "S2"]);
  assert(f.restore().done());
});

for (const kind of ["host", "caller", "global", "merchant"])
  test("A " + kind + " interruption during report still ends the whole run", async (t) => {
    const f = await fixture(t, 2, 2);
    const reason = Error("report failure");
    f.publish();
    let notifications = 0;
    f.hooks.report = () => {
      notifications++;
      if (kind === "host") throw reason;
      if (kind === "caller") f.controller.abort(reason);
      if (kind === "merchant") f.source.stop();
      return new Promise(() => {});
    };
    const work = f.run({ batchSize: 1, timeoutMs: kind === "global" ? 450 : 4000 });
    if (kind === "merchant") {
      await work;
      assert(f.restore().done());
    } else if (kind === "global") await assert.rejects(work, (e) => e.name === "TimeoutError");
    else await assert.rejects(work, (e) => e === reason);
    assert.equal(notifications, 1);
    assert.equal(f.calls.length, 1);
    assert.deepEqual(f.reports, []);
  });

test("A crash after reservation retains per-item budgets and restart cannot retry the old step", async (t) => {
  const f = await fixture(t, 3, 2);
  f.grants[0].maxChecks = 1;
  let due;
  f.hooks.open = () => {
    if (!due) {
      const now = Date.now();
      due = now + 800;
      f.publish(1, now, due);
    } else if (Date.now() >= due) f.publish(2);
  };
  const failure = Error("host interrupted");
  f.hooks.quote = () => {
    throw failure;
  };
  await assert.rejects(f.run(), (e) => e === failure);
  assert.equal(f.restore().resumeAt(), due);
  f.hooks.quote = undefined;
  await f.run({ saved: f.saved.at(-1) });
  assert.deepEqual(
    f.calls.map((a) => a.map((t) => t.step)),
    [
      [1, 1, 1],
      [2, 2],
    ],
  );
  assert.deepEqual(ids(f.reports), ["S1", "S2"]);
  assert(f.restore().done());
  await f.run({ saved: f.saved.at(-1) });
  assert.equal(f.calls.length, 2);
});

for (const origin of ["merchant", "caller"])
  test("A " + origin + " stop aborts an unresolved batch and prevents the next one", async (t) => {
    const f = await fixture(t, 4, 2);
    f.publish();
    const reason = Error("withdrawn");
    let active;
    f.hooks.quote = (_, signal) => {
      active = signal;
      if (origin === "merchant") f.source.stop();
      else f.controller.abort(reason);
      return new Promise(() => {});
    };
    if (origin === "merchant") {
      await f.run({ batchSize: 2, retries: 1 });
      assert(f.restore().done());
    } else await assert.rejects(f.run({ batchSize: 2, retries: 1 }), (e) => e === reason);
    assert(active.aborted);
    assert.equal(f.openings.length, 1);
    assert.equal(f.calls.length, 1);
    assert.deepEqual(f.reports, []);
  });

test("A small first group does not lower the cap for the rest of the same observation", async (t) => {
  const f = await fixture(t, 25);
  f.publish();
  for (const firstBatchSize of [0, 1.5, "5", 26, null])
    await assert.rejects(f.run({ firstBatchSize }));
  await assert.rejects(f.run({ firstBatchSize: 6, batchSize: 5 }));
  await assert.rejects(f.run({ firstBatchSize: 1, quoteMany: undefined, quote: answer }));
  assert.equal(f.openings.length, 0);
  await f.run({ firstBatchSize: 5 });
  assert.deepEqual(
    f.calls.map((x) => x.length),
    [5, 20],
  );
  assert.deepEqual(
    f.calls.flat().map((t) => t.item),
    f.grants.map((g) => g.item),
  );
  assert.equal(f.reports.length, 25);
});

test("A missed leading group is recovered without rechecking the other twenty items", async (t) => {
  const f = await fixture(t, 25, 2);
  const start = Date.now();
  f.publish(1, start, start + 650);
  f.hooks.quote = (tasks) => (f.calls.length === 1 ? null : tasks.map(answer));
  const agent = f.run({ recovery: "repeat", batchSize: 25, firstBatchSize: 5 });
  await Promise.all([
    agent,
    (async () => {
      while (Date.now() < start + 700) await delay(start + 700 - Date.now());
      f.publish(2);
    })(),
  ]);
  assert.deepEqual(
    f.calls.map((x) => x.length),
    [5, 20, 5],
  );
  assert.deepEqual(ids(f.calls[0]), ids(f.calls[2]));
  assert.equal(f.reports.length, 25);
  assert.equal(new Set(ids(f.reports)).size, 25);
  assert.equal(f.openings.length, 1);
});
