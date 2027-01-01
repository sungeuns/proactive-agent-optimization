"use strict";
// Real Node fetch against an ephemeral loopback stream. Cart I/O and durable
// writes belong to the embedding host and are simulated with local callbacks.
const test = require("node:test"),
  assert = require("node:assert/strict");
const { setTimeout: delay } = require("node:timers/promises");
const { run } = require("../tools/refill_agent.cjs");
const { group } = require("../tools/refill.cjs");
const { feed, serve } = require("../tools/rejoin_serve.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const cart = (task) => ({
  ...scope,
  item: task.item,
  step: task.step,
  forTask: task,
  quantity: 1,
  available: true,
  price: task.price,
  extra: "3000",
  total: task.total,
  observedAt: Date.now(),
});
async function fixture(t, items = ["A"], options = {}) {
  const source = feed(),
    started = Date.now(),
    controller = new AbortController();
  const grants = items.map((item) => ({
    format: "meter-1",
    scope,
    item,
    localId: "watch-" + item,
    depth: 2,
    approved: true,
    registeredAt: started - 60000,
    registeredStep: 0,
    reserve: 20,
    maxAge: 9000,
    until: started + 20000,
    unitLimit: "97000",
    ceiling: "100000",
    price: "110000",
    maxChecks: 2,
    ...options,
  }));
  const openings = [],
    saved = [],
    checked = [],
    reported = [];
  const view = (step = 1, observedAt = started - 5, validUntil = started + 10000) => ({
    scope,
    step,
    observedAt,
    validUntil,
    depth: 2,
    rows: items.map((id) => [id, "97000", "100000"]),
  });
  const hooks = {};
  const server = await serve({
    source,
    port: 0,
    approved: true,
    sync: () => {
      openings.push(Date.now());
      hooks.sync?.();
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
    quote: (task, signal) => {
      checked.push(task);
      return hooks.quote ? hooks.quote(task, signal) : cart(task);
    },
    report: async (task, signal) => {
      await hooks.report?.(task, signal);
      reported.push(task);
    },
  };
  return {
    source,
    view,
    controller,
    openings,
    saved,
    checked,
    reported,
    hooks,
    grants,
    run: (overrides = {}) => run({ ...config, ...overrides }),
    restore: () => group(grants, saved.at(-1)),
  };
}

test("All reservations are saved before lookup, then each acceptance is saved before reporting", async (t) => {
  const f = await fixture(t, ["A", "B", "C", "D", "E"]);
  f.source.publish(f.view());
  let active = 0,
    peak = 0,
    committing = false;
  const firstPair = Promise.withResolvers();
  f.hooks.quote = async (task, signal) => {
    assert(!signal.aborted);
    assert(Object.isFrozen(task));
    assert(f.saved.length >= 1);
    assert(f.saved[0].state[3].every(([used, closed]) => used === 1 && !closed));
    active++;
    peak = Math.max(peak, active);
    if (active === 2) firstPair.resolve();
    await firstPair.promise;
    await delay(2, undefined, { signal });
    active--;
    return cart(task);
  };
  f.hooks.save = async () => {
    assert(!committing);
    committing = true;
    await delay(2);
    committing = false;
  };
  f.hooks.report = async (task, signal) => {
    assert(!signal.aborted);
    assert(!committing);
    committing = true;
    const idx = f.grants.findIndex((g) => g.item === task.item);
    assert(f.saved.at(-1).state[3][idx][1]);
    assert.equal(f.saved.length, 2 + f.reported.length);
    await delay(2);
    committing = false;
  };
  await f.run({ concurrency: 2 });
  assert.equal(peak, 2);
  assert.equal(active, 0);
  assert.deepEqual(
    f.checked.map((x) => x.item),
    ["A", "B", "C", "D", "E"],
  );
  assert.deepEqual(f.reported.map((x) => x.item).sort(), ["A", "B", "C", "D", "E"]);
  assert.equal(f.saved.length, 6);
  assert(f.restore().done());
  await f.run({ saved: f.saved.at(-1) });
  assert.equal(f.openings.length, 1);
  assert.equal(f.reported.length, 5);
});

for (const restart of [false, true])
  test(
    restart
      ? "A saved reservation survives a host crash without a duplicate check on restart"
      : "One fresh subscription at offer expiry recovers a suppressed tie after a cart rejection",
    async (t) => {
      const f = await fixture(t, ["A"], { maxAge: 550 });
      let due, emitted, first;
      f.hooks.sync = () => {
        if (!due) {
          first = Date.now();
          due = first + 900;
          f.source.publish(f.view(1, first, due));
        } else if (Date.now() >= due && emitted === undefined) {
          emitted = f.source.publish(f.view(2, due, due + 3000));
        }
      };
      const crash = Error("host quote failed");
      f.hooks.quote = (task) => {
        if (task.step === 1 && restart) throw crash;
        return { ...cart(task), available: task.step === 2 };
      };
      if (restart) {
        await assert.rejects(f.run(), (e) => e === crash);
        assert.equal(f.saved.length, 1);
        assert.equal(f.restore().resumeAt(), due);
      }
      await f.run({ saved: f.saved.at(-1) });
      assert.equal(emitted, null);
      assert.equal(f.checked[0].before, first + 550);
      assert.equal(f.openings.length, restart ? 3 : 2);
      assert(f.openings.at(-1) >= due);
      assert.deepEqual(
        f.checked.map((t) => t.step),
        [1, 2],
      );
      assert.deepEqual(f.reported, [f.checked[1]]);
      assert(f.restore().done());
    },
  );

test("A merchant stop interrupts a blocked cart, saves closure and prevents any retry", async (t) => {
  const f = await fixture(t, ["A", "B"]);
  f.source.publish(f.view());
  let cartSignal;
  f.hooks.quote = (_, signal) => {
    cartSignal = signal;
    f.source.stop();
    return new Promise(() => {});
  };
  await f.run({ retries: 1 });
  assert(cartSignal.aborted);
  assert(f.restore().done());
  assert.equal(f.saved.length, 2);
  await f.run({ saved: f.saved.at(-1) });
  assert.equal(f.openings.length, 1);
  assert.equal(f.checked.length, 1);
  assert.deepEqual(f.reported, []);
});

test("An already revoked feed returns 204, commits closure and never opens a second stream", async (t) => {
  const f = await fixture(t);
  f.source.stop();
  await f.run({ retries: 2 });
  assert(f.restore().done());
  assert.equal(f.saved.length, 1);
  assert.equal(f.openings.length, 1);
  assert.deepEqual(f.checked, []);
  assert.deepEqual(f.reported, []);
});

test("Caller cancellation interrupts both workers without issuing queued work", async (t) => {
  const f = await fixture(t, ["A", "B", "C"]);
  f.source.publish(f.view());
  const signals = [],
    reason = Error("caller stopped");
  f.hooks.quote = (_, signal) => {
    signals.push(signal);
    if (signals.length === 2) f.controller.abort(reason);
    return new Promise(() => {});
  };
  await assert.rejects(f.run({ concurrency: 2, retries: 1 }), (e) => e === reason);
  assert.equal(signals.length, 2);
  assert(signals.every((s) => s.aborted));
  assert.equal(f.saved.length, 1);
  assert.equal(f.openings.length, 1);
  assert.deepEqual(f.reported, []);
});

for (const stage of ["save", "quote", "report"])
  test("A host " + stage + " error propagates without network retry", async (t) => {
    const f = await fixture(t);
    f.source.publish(f.view());
    const fault = Error(stage + " failed");
    f.hooks[stage] = async () => {
      throw fault;
    };
    await assert.rejects(f.run({ retries: 1 }), (e) => e === fault);
    assert.equal(f.openings.length, 1);
    assert.equal(f.checked.length, stage === "save" ? 0 : 1);
    assert.deepEqual(f.reported, []);
    if (stage === "report") {
      assert(f.restore().done());
      await f.run({ saved: f.saved.at(-1) });
      assert.equal(f.openings.length, 1);
    }
  });

test("A failed acceptance write prevents notification even after a valid quote", async (t) => {
  const f = await fixture(t);
  f.source.publish(f.view());
  const fault = Error("second write failed");
  f.hooks.save = () => {
    if (f.saved.length) throw fault;
  };
  await assert.rejects(f.run(), (e) => e === fault);
  assert.equal(f.saved.length, 1);
  assert.equal(f.checked.length, 1);
  assert.deepEqual(f.reported, []);
});

for (const stage of ["quote", "report"])
  test("EOF during the last " + stage + " cannot reopen a spent subscription", async (t) => {
    const f = await fixture(t, ["A"], { maxChecks: 1 });
    f.source.publish(f.view());
    let interrupted;
    f.hooks[stage] = (_, signal) => {
      interrupted = signal;
      f.source.reset();
      return new Promise(() => {});
    };
    await f.run({ retries: 1 });
    assert(interrupted.aborted);
    assert(f.restore().done());
    assert.equal(f.openings.length, 1);
    assert.equal(f.checked.length, 1);
    assert.deepEqual(f.reported, []);
  });

test("Malformed SSE is rejected before a lookup and cannot trigger network retries", async (t) => {
  for (const body of [
    "retry: 999\n: open\n\n",
    "retry: 1000\n: open\n\nevent: other\ndata: x\n\n",
    "retry: 1000\n: open\n\ndata: invalid-json\n\n",
    "retry: 1000\n: open\n\ndata: " + "x".repeat(16385) + "\n\n",
  ]) {
    const f = await fixture(t);
    f.source.attach = (res) => {
      res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
      res.write(body);
    };
    await assert.rejects(f.run({ retries: 1 }), (e) => e.name !== "TimeoutError");
    assert.equal(f.openings.length, 1);
    assert.deepEqual(f.saved, []);
    assert.deepEqual(f.checked, []);
    assert.deepEqual(f.reported, []);
  }
});

test("Invalid worker counts, approval or saved state are refused before connecting", async (t) => {
  const f = await fixture(t);
  for (const option of [
    { concurrency: 0 },
    { concurrency: 9 },
    { concurrency: 1.5 },
    { recovery: "unknown" },
    { saved: {} },
    { grants: [{ ...f.grants[0], approved: false }] },
  ]) {
    await assert.rejects(f.run(option));
  }
  assert.deepEqual(f.openings, []);
});

test("A stalled first worker cannot start a queued cart past that cart's deadline", async (t) => {
  const f = await fixture(t, ["A", "B"], { maxChecks: 1 });
  f.grants[1].maxAge = 250;
  f.hooks.sync = () => f.source.publish(f.view(1, Date.now()));
  f.hooks.quote = (task) => {
    // Stall the event loop so B's timeout cannot fire before its microtask.
    if (task.item === "A") Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 400);
    return cart(task);
  };
  await f.run({ concurrency: 2 });
  assert.deepEqual(
    f.saved[0].state[3].map(([used]) => used),
    [1, 1],
  );
  assert.deepEqual(
    f.checked.map((t) => t.item),
    ["A"],
  );
  assert.deepEqual(
    f.reported.map((t) => t.item),
    ["A"],
  );
});

test("A late first snapshot and one failed repeat leave a second check for the next live tie", async (t) => {
  const f = await fixture(t, ["A"], { maxAge: 600 });
  const start = Date.now();
  // The offer is still live at connect, but already too old for a local check.
  f.source.publish(f.view(1, start - 800, start + 400));
  f.hooks.quote = (task) => (task.step === 2 ? null : cart(task));
  async function publishTies() {
    let due = start + 400;
    for (const step of [2, 3]) {
      while (Date.now() < due) await delay(due - Date.now());
      const now = Date.now();
      due = now + (step === 2 ? 500 : 1500);
      assert.equal(f.source.publish(f.view(step, now, due)), null);
    }
    await delay(250);
    f.source.stop();
  }
  await Promise.all([f.run({ recovery: "repeat" }), publishTies()]);
  assert.equal(f.openings.length, 2);
  assert.deepEqual(
    f.checked.map((t) => t.step),
    [2, 3],
  );
  assert.deepEqual(
    f.reported.map((t) => t.step),
    [3],
  );
  assert(f.restore().done());
});
