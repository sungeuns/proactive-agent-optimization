"use strict";
// No remote calls: the only process boundary is the private local CLI rehearsal.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const S = require("../tools/stamp.js");
const { watch } = require("../tools/stamp_agent.cjs");
const { policy, restart, temporary, demo } = require("../tools/stamp_run.cjs");
const base = policy("stamp", "X34", 2000, 30000);
const cart = (fee = 301, unit = 9700) => ["X34", unit, unit + fee, fee];
const reload = (x) => JSON.parse(JSON.stringify(x));
function history(pairs, method = "stamp", fields = {}) {
  let state = null;
  return pairs.map(([p, f], i) => {
    state = S.next(state, {
      market: base.market,
      approved: true,
      at: 3000 + i,
      until: 28000,
      rows: [["X34", p, f]],
      ...fields,
    });
    return S.pack(state, method);
  });
}
const high = [9700, 301],
  low = [9700, 0],
  higher = [9701, 0];
const [first, second, third] = history([high, low, higher]);

function device(options = {}, saved) {
  const config = { ...base, ...options };
  const w = watch(config, saved);
  const d = {
    now: 5000,
    row: cart(),
    controller: new AbortController(),
    writes: [],
    issued: [],
    notices: [],
    sequence: [],
    checkpoint: () => reload(d.writes.at(-1)),
    w,
    accept(text, overrides = {}) {
      return w.accept({
        text,
        signal: d.controller.signal,
        clock: () => d.now,
        save(value) {
          d.writes.push(reload(value));
          d.sequence.push("save");
        },
        quote(request, signal) {
          assert.ok(Object.isFrozen(request) && Object.isFrozen(request.market));
          assert.ok(!signal.aborted);
          d.issued.push(request);
          d.sequence.push("quote");
          return { row: d.row, observedAt: d.now, forRequest: request };
        },
        report(notice, signal) {
          assert.ok(Object.isFrozen(notice));
          assert.ok(!signal.aborted);
          d.notices.push(notice);
          d.sequence.push("report");
        },
        ...overrides,
      });
    },
  };
  return d;
}

test("Stamp CLI restarts actual processes, reports once, rejects unknown commands", async () => {
  const cli = require.resolve("../tools/stamp_run.cjs");
  const run = (...args) =>
    spawnSync(process.execPath, [cli, ...args], { stdio: "ignore", timeout: 30000, env: {} });
  const r = run("demo");
  assert.ifError(r.error);
  assert.equal(r.status, 0);
  const output = await demo();
  assert.match(output, /10,001[\s\S]*9,701[\s\S]*추가 조회 0회.*중복 보고 0회/);
  assert.doesNotMatch(output, /private\.json|binding|fingerprint/);
  for (const args of [["other"], ["--private-turn"], ["demo", "extra"]]) {
    const bad = run(...args);
    assert.equal(bad.status, 1);
  }
});

test("A failed host call leaves a private spent checkpoint recoverable by the next fresh child", async (t) => {
  const tmp = temporary();
  t.after(() => tmp.close());
  const dir = tmp.allocate(),
    file = path.join(dir, "private.json");
  const read = () => JSON.parse(fs.readFileSync(file, "utf8")).state;
  const start = Date.now() - 100,
    end = start + 20000;
  const config = policy("stamp", "X34", start, end);
  let state = null;
  const issue = (n, fee) => {
    state = S.next(state, {
      market: config.market,
      at: start + n,
      until: end,
      rows: [["X34", 9700, fee]],
      approved: true,
    });
    return S.pack(state, config.method);
  };
  const initial = issue(1, 301);
  let failureObserved = false;
  await assert.rejects(
    restart(dir, config, initial, true, (type) => {
      assert.equal(type, "quote");
      assert.equal(read().spent, 1);
      failureObserved = true;
      throw Error("synthetic failure");
    }),
  );
  assert.ok(failureObserved);
  assert.deepEqual(fs.readdirSync(dir), ["private.json"]);
  if (process.platform !== "win32") assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(read().memory.fee, null);
  const noWork = () => assert.fail("unexpected action");
  assert.equal((await restart(dir, config, initial, false, noWork)).outcome, "duplicate");
  const current = issue(2, 0);
  const run = await restart(dir, config, current, false, (type, r) => {
    assert.equal(read().spent, 2);
    assert.equal(read().done, type === "report");
    if (type === "quote") return { row: cart(0), at: Date.now() };
    assert.equal(r.total, 9700);
  });
  assert.equal(run.outcome, "reported");
  assert.deepEqual(
    run.events.map((e) => e.type),
    ["quote", "report"],
  );
  assert.deepEqual(
    run.writes.map((e) => [e.spent, e.rev, e.done]),
    [
      [2, 2, false],
      [2, 2, true],
    ],
  );
  const done = await restart(dir, config, current, false, noWork);
  assert.deepEqual([done.outcome, done.writes, done.events], ["closed", [], []]);
});

test("Policy approval, amounts, observation windows and checkpoint bindings survive JSON round trips", async () => {
  for (const patch of [
    { approved: 1 },
    { approved: false },
    { market: ["shop"] },
    { item: "bad name" },
    { localId: "" },
    { budget: 0 },
    { budget: 1e12 },
    { checks: 0 },
    { checks: 289 },
    { checks: 1.5 },
    { maxAge: 80 },
    { reserve: -1 },
    { feeAge: 0 },
    { maxAge: 86400001 },
    { feeAge: 86400001 },
    { registered: -0 },
    { until: 1000 },
    { until: 86401001 },
    { method: "other" },
    { unknown: 1 },
  ])
    assert.throws(() => device(patch));
  const d = device();
  assert.deepEqual(watch(base, d.w.snapshot()).snapshot(), d.w.snapshot());
  assert.equal(await d.accept(first), "over");
  const saved = d.checkpoint();
  for (const patch of [
    { market: ["shop", "day", "KRW", "other"] },
    { item: "X35" },
    { localId: "two" },
    { budget: 9999 },
    { checks: 3 },
    { registered: 999 },
    { until: 29999 },
    { feeAge: 900 },
    { maxAge: 900 },
    { reserve: 81 },
    { method: "json" },
  ])
    assert.throws(() => device(patch, saved));
  for (const edit of [
    (s) => s.state.spent--,
    (s) => (s.state.done = true),
    (s) => s.state.last++,
    (s) => s.state.memory.rev++,
    (s) => (s.state.memory.fee = 0),
    (s) => (s.state.memory.marker = 0),
    (s) => delete s.state.memory,
    (s) => (s.binding = ""),
    (s) => (s.extra = true),
  ]) {
    const x = reload(saved);
    edit(x);
    assert.throws(() => device({}, x));
  }
  const restored = device({}, saved);
  saved.state.memory.fee = 42;
  assert.deepEqual(restored.w.snapshot(), d.w.snapshot());
});

test("Recovered negative quotes invalidate at the last fee change even when its snapshot was missed", async () => {
  const d = device();
  assert.equal(await d.accept(first), "over");
  assert.deepEqual(d.sequence, ["save", "quote", "save"]);
  assert.deepEqual(d.issued, [{ item: "X34", market: base.market, rev: 1, before: 28000 }]);
  assert.deepEqual(
    d.writes.map((x) => [x.state.spent, x.state.memory.fee]),
    [
      [1, null],
      [1, 301],
    ],
  );
  const again = device({}, d.checkpoint());
  again.row = cart(0, 9701);
  assert.equal(await again.accept(third), "reported");
  assert.deepEqual(again.sequence, ["save", "quote", "save", "report"]);
  assert.deepEqual(again.notices, [
    { localId: "one", item: "X34", rev: 3, unit: 9701, total: 9701, shipping: 0, before: 28000 },
  ]);
  assert.equal(again.writes.at(-1).state.done, true);
  const closed = device({}, again.checkpoint());
  assert.equal(await closed.accept(third), "closed");
  assert.deepEqual(closed.sequence, []);
});

test("No fee change, restock, and the exact cached-fee lifetime have distinct costs", async () => {
  const frames = history([high, high, [9701, 301], high, [null, null], high]);
  const d = device({ feeAge: 100, checks: 3 });
  assert.equal(await d.accept(frames[0]), "over");
  d.now += 99;
  assert.equal(await d.accept(frames[2]), "held");
  assert.equal(d.checkpoint().state.memory.feeAt, 5000);
  d.now++;
  assert.equal(await d.accept(frames[3]), "over");
  assert.equal(await d.accept(frames[4]), "held");
  assert.equal(d.checkpoint().state.memory.fee, null);
  assert.equal(await d.accept(frames[5]), "over");
  assert.deepEqual(
    d.issued.map((q) => q.rev),
    [1, 4, 6],
  );
  assert.ok(d.w.finished());
  const cap = device({ checks: 1 });
  assert.equal(await cap.accept(first), "over");
  assert.equal(await device({ checks: 1 }, cap.checkpoint()).accept(second), "closed");
});

test("Initial late observation has a restorable snapshot and the next fresh frame may proceed", async () => {
  const d = device({ maxAge: 2080 });
  // At t=5000 the entire remaining window is reserved.
  assert.equal(await d.accept(first), "late");
  assert.deepEqual(d.sequence, []);
  const saved = reload(d.w.snapshot());
  assert.deepEqual(saved.state, { last: 5000, spent: 0, done: false, memory: null });
  const next = device({ maxAge: 2080 }, saved);
  next.row = cart(300);
  assert.equal(await next.accept(history([high, [9700, 300]])[1]), "reported");
  assert.equal(next.notices[0].before, 5081);
  assert.equal(next.notices[0].total, 10000);
  for (const [patch, now] of [
    [{}, 28000],
    [{ until: 6000 }, 6000],
    [{ until: 6200 }, 6120],
  ]) {
    const late = device(patch);
    late.now = now;
    assert.equal(await late.accept(first), "late");
    assert.deepEqual(late.sequence, []);
  }
});

test("Deadlines checked after durable reservation, after the cart, and before report", async () => {
  for (const boundary of ["reserve", "quote", "notify"]) {
    const d = device({ until: 7500 });
    const result = await d.accept(first, {
      save(v, signal) {
        assert.equal(signal, d.controller.signal);
        d.writes.push(reload(v));
        if (boundary === "reserve") d.now = 7420;
        if (boundary === "notify" && v.state.done) d.now = 7500;
      },
      quote(req) {
        assert.equal(req.before, 7500);
        d.issued.push(req);
        if (boundary === "quote") d.now = 7500;
        return { row: cart(0), observedAt: 5000, forRequest: req };
      },
    });
    assert.equal(result, "late");
    assert.equal(d.issued.length, Number(boundary !== "reserve"));
    assert.equal(d.notices.length, 0);
    assert.equal(d.checkpoint().state.spent, 1);
    assert.equal(d.checkpoint().state.done, boundary === "notify");
  }
});

test("No actions on stale, replayed, cross-scope or conflicting public frames", async () => {
  const d = device();
  const unchanged = history([high, high])[1];
  assert.equal(await d.accept(unchanged), "over");
  const saved = d.checkpoint();
  const duplicate = device({}, saved);
  for (const frame of [first, unchanged]) assert.equal(await duplicate.accept(frame), "duplicate");
  assert.deepEqual(duplicate.sequence, []);
  const patched = (edit) => {
    const doc = S.decode(third, "stamp");
    edit(doc);
    return S.encode(doc, "stamp");
  };
  for (const bad of [
    second,
    patched((x) => (x[2][3] = "other")),
    patched((x) => (x[4] = 3001)),
    patched((x) => (x[4] = 6000)),
    patched((x) => x[5]--),
    patched((x) => (x[6][0][0] = "X35")),
    third, // Claims a change on a round we received with an unchanged fee.
    history([high], "json")[0],
    first + " ",
  ]) {
    const next = device({}, saved);
    await assert.rejects(next.accept(bad));
    assert.deepEqual(next.sequence, []);
    assert.ok(next.w.finished());
  }
  const back = device({}, saved);
  back.now--;
  await assert.rejects(back.accept(third));
  const early = device();
  await assert.rejects(early.accept(history([high], "stamp", { at: base.registered })[0]));
});

test("Price drift, unavailable and conflicting full-price quotes consume a check but never certify an amount", async () => {
  for (const [method, row, status] of [
    ["stamp", cart(0, 9699), "changed"],
    ["json", ["X34", null, null, null], "unavailable"],
    ["full", cart(1), "changed"],
  ]) {
    const d = device({ method });
    const frames = history([low, low], method);
    d.row = row;
    assert.equal(await d.accept(frames[0]), status);
    assert.deepEqual(d.sequence, ["save", "quote"]);
    const saved = d.checkpoint();
    assert.equal(saved.state.memory.fee, null);
    assert.equal(saved.state.spent, 1);
    const resumed = device({ method }, saved);
    resumed.row = cart(0);
    assert.equal(await resumed.accept(frames[1]), "reported");
    assert.equal(resumed.checkpoint().state.spent, 2);
  }
});

test("Plausible but mismatched receipts, time travel, and invalid totals cannot report", async () => {
  for (const edit of [
    (x) => (x.forRequest = { ...x.forRequest }),
    (x) => x.observedAt--,
    (x) => x.observedAt++,
    (x) => (x.observedAt = 1.5),
    (x) => (x.extra = true),
    (x) => (x.row[0] = "X35"),
    (x) => x.row[2]++,
    (x) => x.row.pop(),
    (x) => x.row.push(0),
    (x) => (x.row = ["X34", 9700, 9699, -1]),
    (x) => (x.row = ["X34", 0, 0, 0]),
    (x) => (x.row = ["X34", null, null, 0]),
    (x) => (x.row = ["X34", 9700, 9700.5, 0.5]),
  ]) {
    const d = device();
    await assert.rejects(
      d.accept(first, {
        quote(forRequest) {
          const x = { forRequest, row: cart(0), observedAt: d.now };
          edit(x);
          return x;
        },
      }),
      String(edit),
    );
    assert.equal(d.writes.length, 1);
    assert.equal(d.checkpoint().state.memory.fee, null);
    assert.ok(d.w.finished());
    assert.deepEqual(d.notices, []);
  }
});

test("Write failures prevent the next side effect; a consumed report cannot run twice on restart", async () => {
  for (const failAt of [1, 2]) {
    const d = device();
    d.row = cart(0);
    await assert.rejects(
      d.accept(first, {
        save(x) {
          if (d.writes.length + 1 === failAt) throw Error("write failed");
          d.writes.push(x);
        },
      }),
      /write failed/,
    );
    assert.equal(d.issued.length, failAt - 1);
    assert.deepEqual(d.notices, []);
    assert.ok(d.w.finished());
  }
  const d = device();
  d.row = cart(0);
  await assert.rejects(
    d.accept(first, {
      report() {
        throw Error("no display");
      },
    }),
    /no display/,
  );
  assert.ok(d.checkpoint().state.done);
  const after = device({}, d.checkpoint());
  assert.equal(await after.accept(first), "closed");
  assert.deepEqual(after.sequence, []);
});

test("Abort before action or during a cooperative write never starts a cart request", async () => {
  const before = device();
  before.controller.abort();
  await assert.rejects(before.accept(first), { name: "AbortError" });
  assert.deepEqual(before.sequence, []);
  const during = device();
  await assert.rejects(
    during.accept(first, {
      save(s, signal) {
        during.controller.abort();
        signal.throwIfAborted();
      },
    }),
    { name: "AbortError" },
  );
  assert.deepEqual(during.sequence, []);
});

test(
  "Pending cart or display is cancellable; a concurrent accept cannot double spend",
  { timeout: 3000 },
  async () => {
    for (const action of ["quote", "report"]) {
      const d = device();
      d.row = cart(300);
      const ready = Promise.withResolvers(),
        late = Promise.withResolvers();
      const running = d.accept(first, {
        [action](payload, signal) {
          ready.resolve({ payload, signal });
          return late.promise;
        },
      });
      const { payload, signal } = await ready.promise;
      await assert.rejects(d.accept(second));
      d.controller.abort();
      await assert.rejects(running, { name: "AbortError" });
      assert.ok(signal.aborted);
      const saved = d.checkpoint();
      assert.equal(saved.state.spent, 1);
      assert.equal(saved.state.done, action === "report");
      late.resolve({ forRequest: payload, observedAt: d.now, row: cart(0) });
      await new Promise((resolve) => setImmediate(resolve));
      assert.deepEqual(d.checkpoint(), saved);
      assert.equal(await d.accept(second), "closed");
      const resumed = device({}, saved);
      resumed.row = cart(0);
      assert.equal(await resumed.accept(second), action === "quote" ? "reported" : "closed");
    }
  },
);

test("A stalled host receives a real timeout even without an external cancellation", async (t) => {
  const d = device({ reserve: 0, until: 5020 });
  const stalled = Promise.withResolvers();
  // AbortSignal.timeout uses an unreferenced timer. Resolve a fallback so the
  // process stays alive and the test fails promptly if no deadline is wired.
  const fallback = setTimeout(() => stalled.resolve(null), 2000);
  t.after(() => clearTimeout(fallback));
  let signal;
  await assert.rejects(
    d.accept(first, {
      quote(request, s) {
        signal = s;
        return stalled.promise;
      },
    }),
    { name: "TimeoutError" },
  );
  assert.ok(signal.aborted);
  assert.equal(d.controller.signal.aborted, false);
  assert.equal(d.checkpoint().state.spent, 1);
  assert.deepEqual(d.notices, []);
});
