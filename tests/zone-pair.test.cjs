"use strict";
// In-memory two-cart receipts. The reference outcome scans all five products
// with the actual fee. It does not use the candidate selector or seller encoder.
const test = require("node:test");
const assert = require("node:assert/strict");
const { agent } = require("../tools/zone_agent.cjs");

const ids = ["A4", "A0", "A1", "A3", "A2"];
const units = { A0: 97000, A1: 96000, A2: 95000, A3: 97000, A4: 98000 };
const grant = (order = ids) => order.map((s) => [s, "110000"]);
const policy = (opts = {}) => ({
  scope: { store: "shop", country: "KR", currency: "KRW", edition: "winter" },
  localId: "private",
  postcode: "63122",
  approved: true,
  registeredAt: 1000,
  until: 5000,
  maxAge: 4000,
  reserve: 50,
  items: grant(),
  unitLimit: "98000",
  ceiling: "101000",
  maxShipping: "6000",
  format: "json",
  strategy: "pair",
  maxChecks: 2,
  allowOutsideEstimate: true,
  ...opts,
});
const message = (fee, format = "json", step = 1, at = 2000) => {
  const rows = Object.entries(units).map(([k, p]) => [k, String(p)]);
  const zones = [
    ["63122", fee, 100000],
    ["default", 3000, 100000],
  ];
  if (format === "json")
    return JSON.stringify([
      "zone-1",
      ["shop", "KR", "KRW", "winter"],
      step,
      at,
      at + 1500,
      rows,
      zones,
    ]);
  const lines = [
    `zone-1 shop KR KRW winter step ${step} at ${at} before ${at + 1500}`,
    "SKU Unit",
    ...rows.map((r) => r.join(" ")),
  ];
  if (format === "html") lines.push("Postcode Fee FreeFrom", ...zones.map((r) => r.join(" ")));
  return "<pre>" + lines.join("<br>") + "</pre>";
};
const receipt = (sku, fee, unit = units[sku]) => [
  sku,
  String(unit),
  String(unit + fee),
  String(fee),
];
const first = (order, fee) => order.find((k) => units[k] + fee <= 101000 && fee <= 6000);
const fixture = (opts = {}, cp) => {
  const cfg = policy(opts),
    watch = agent(cfg, cp),
    controller = new AbortController();
  const saved = [],
    calls = [],
    notices = [];
  let time = 2100;
  function run(estimate = 6000, actual = estimate, host = {}) {
    return watch.handle({
      text: message(estimate, cfg.format),
      clock: () => time,
      signal: controller.signal,
      save(s) {
        saved.push(structuredClone(s));
      },
      quote(r, signal) {
        const count = r.items.length;
        assert(count >= 1 && count <= 2 && new Set(r.items).size === count);
        assert.deepEqual(saved.at(-1).state.slice(3), [count, true]);
        assert(Object.isFrozen(r) && Object.isFrozen(r.items));
        calls.push(r.items);
        const answer = {
          forRequest: r,
          postcode: r.postcode,
          observedAt: time,
          rows: r.items.map((k) => receipt(k, actual)),
        };
        return host.respond ? host.respond(answer, signal) : answer;
      },
      report(n) {
        notices.push(n);
      },
      ...host.callbacks,
    });
  }
  return { watch, saved, calls, notices, run, controller, now: (t) => (time = t) };
};

test("A pair needs two enrolled products, two checks and explicit consent to inspect over-budget estimates", () => {
  for (const opts of [
    { approved: false },
    { items: grant(["A0"]) },
    { items: grant(["A0", "A0"]) },
    ...[0, 1, "2", 3, 5].map((maxChecks) => ({ maxChecks })),
    ...[false, undefined, 0, 1, "true", null, {}].map((allowOutsideEstimate) => ({
      allowOutsideEstimate,
    })),
  ])
    assert.throws(() => agent(policy(opts)));
  assert.doesNotThrow(() => agent(policy({ items: grant(["A0", "A2"]) })));
});

test("The one affordable product can have any rank from first through fifth, including an intra-price tie", async () => {
  for (let rank = 0; rank < 5; rank++) {
    const order = ids.filter((k) => k !== "A2");
    order.splice(rank, 0, "A2");
    for (const format of ["html", "json"]) {
      const c = fixture({ format, items: grant(order) });
      await c.run();
      assert.deepEqual(c.calls, [rank === 0 ? ["A2", "A1"] : ["A4", "A2"]]);
      assert.equal(c.notices.length, 1);
      assert.equal(c.notices[0].item, order[rank]);
      assert.equal(c.notices[0].total, "101000");
    }
  }
  const tie = fixture({ items: grant(["A4", "A3", "A0"]) });
  await tie.run(3000);
  assert.deepEqual(tie.calls, [["A4", "A3"]]);
});

test("All eight planned fee transitions distinguish the preferred item from an affordable fallback", async () => {
  // Prepared fee, actual fee, second candidate, displayed SKU, best possible SKU.
  for (const [estimate, actual, other, want, best] of [
    [3000, 3000, "A2", "A4", "A4"],
    [4000, 4000, "A0", "A0", "A0"],
    [5000, 5000, "A1", "A1", "A1"],
    [6000, 6000, "A2", "A2", "A2"],
    [6000, 3000, "A2", "A4", "A4"],
    [3000, 6000, "A2", "A2", "A2"],
    [6000, 4000, "A2", "A2", "A0"],
    [6001, 5000, "A2", "A2", "A1"],
  ]) {
    assert.equal(first(ids, actual), best);
    for (const format of ["html", "json"]) {
      const c = fixture({ format });
      await c.run(estimate, actual);
      assert.deepEqual(c.calls, [["A4", other]]);
      assert.deepEqual(c.notices, [
        {
          item: want,
          price: String(units[want]),
          total: String(units[want] + actual),
          shipping: String(actual),
          step: 1,
          before: 3500,
          localId: "private",
        },
      ]);
    }
  }
});

test("A price-only pair always checks first preference and the cheapest remaining unit", async () => {
  for (const actual of [3000, 4000, 5000, 6000, 6001]) {
    const c = fixture({ format: "price" });
    await c.run(3000, actual);
    assert.deepEqual(c.calls, [["A4", "A2"]]);
    assert.deepEqual(
      c.notices.map((n) => n.item),
      actual === 6001 ? [] : [actual === 3000 ? "A4" : "A2"],
    );
  }
});

test("An upward revision can strand both estimates despite a third affordable item", async () => {
  for (const fee of [4000, 5000]) {
    const c = fixture();
    await c.run(fee, 6000);
    assert.deepEqual(c.calls, [["A4", fee === 4000 ? "A0" : "A1"]]);
    assert.equal(first(ids, 6000), "A2");
    assert.deepEqual(c.notices, []);
    assert(c.watch.done());
  }
  const none = fixture();
  await none.run(6001);
  assert.deepEqual(none.calls, [["A4", "A2"]]);
  assert.deepEqual(none.notices, []);
});

test("The extra grant never expands the registered unit, total or shipping limits", async () => {
  for (const opts of [{ unitLimit: "95000" }, { ceiling: "95000" }]) {
    const c = fixture(opts);
    await c.run(6001, 0);
    assert.deepEqual(c.calls, [["A2"]]);
    assert.equal(c.saved[0].state[3], 1);
    assert.equal(c.notices[0].item, "A2");
    assert(c.watch.done());
  }
  const free = fixture({ maxShipping: "0" });
  await free.run(6000, 1);
  assert.deepEqual(free.calls, [["A4", "A2"]]);
  assert.deepEqual(free.notices, []);
  const none = fixture({ unitLimit: "94999" });
  await none.run();
  assert.deepEqual(none.saved[0].state.slice(3), [0, false]);
  assert.deepEqual(none.calls, []);
});

test("When price changes or stock runs out only the other independent receipt remains usable", async () => {
  for (const firstRow of [["A4", null, null, null], receipt("A4", 0, 97999), receipt("A4", 3001)]) {
    const c = fixture();
    await c.run(3000, 3000, {
      respond(q) {
        q.rows[0] = firstRow;
        return q;
      },
    });
    assert.deepEqual(
      c.notices.map((n) => n.item),
      ["A2"],
    );
  }
});

test("One invalid row or an unbound response invalidates the entire pair before reporting", async () => {
  for (const bad of [
    (q) => q.rows.reverse(),
    (q) => q.rows.pop(),
    (q) => q.rows.push(receipt("A0", 0)),
    (q) => (q.rows[1] = q.rows[0]),
    (q) => (q.rows[1][2] = "98001"),
    (q) => (q.rows[1][3] = null),
    (q) => (q.postcode = "04524"),
    (q) => (q.forRequest = structuredClone(q.forRequest)),
    (q) => (q.observedAt = 2099),
    (q) => (q.observedAt = 2101),
  ]) {
    const c = fixture();
    await assert.rejects(
      c.run(3000, 3000, {
        respond(q) {
          bad(q);
          return q;
        },
      }),
    );
    assert.deepEqual(c.notices, []);
    assert(fixture({}, c.saved[0]).watch.done());
  }
});

test("A pair is consumed before contact and stays consumed after a dropped quote or failed handoff", async () => {
  const lost = Error("lost handoff");
  for (const failReport of [false, true]) {
    const c = fixture();
    if (failReport)
      await assert.rejects(
        c.run(6000, 6000, {
          callbacks: {
            report() {
              throw lost;
            },
          },
        }),
        (e) => e === lost,
      );
    else await c.run(6000, 6000, { respond: () => null });
    const cp = c.saved[0];
    assert.deepEqual(cp.state, [1, 3500, 2100, 2, true]);
    for (const changes of [
      { allowOutsideEstimate: false },
      { format: "price" },
      { strategy: "prefer", maxChecks: 1 },
      { postcode: "04524" },
      { items: grant(ids.toReversed()) },
    ])
      assert.throws(() => agent(policy(changes), cp));
    const restored = fixture({}, cp);
    restored.now(3500);
    await restored.run(3000, 3000, { callbacks: { text: message(3000, "json", 2, 3500) } });
    assert.deepEqual([restored.calls, restored.notices, restored.saved], [[], [], []]);
  }
});

test("A failed save or cancellation at the save boundary cannot leak the chosen pair", async () => {
  for (const cancel of [false, true]) {
    const c = fixture(),
      reason = Error("stop");
    await assert.rejects(
      c.run(3000, 3000, {
        callbacks: {
          save(record) {
            assert.deepEqual(record.state.slice(3), [2, true]);
            if (cancel) c.controller.abort(reason);
            else throw reason;
          },
        },
      }),
      (e) => e === reason,
    );
    assert.deepEqual([c.calls, c.notices], [[], []]);
    assert(c.watch.done());
  }
});

test("Cancelling while both receipts are pending prevents a later response from reviving the watch", async () => {
  const c = fixture();
  const pending = Promise.withResolvers(),
    seen = Promise.withResolvers();
  const operation = c.run(6000, 6000, {
    respond(q, s) {
      seen.resolve({ q, s });
      return pending.promise;
    },
  });
  const { q, s } = await seen.promise;
  const reason = new Error("withdrawn");
  c.controller.abort(reason);
  await assert.rejects(operation, (e) => e === reason);
  assert(s.aborted);
  pending.resolve(q);
  await Promise.resolve();
  assert.deepEqual(c.notices, []);
  assert(fixture({}, c.saved[0]).watch.done());
});

test("The entire pair shares the earliest deadline and neither receipt can extend it", async () => {
  for (const [opts, end] of [
    [{}, 3500],
    [{ maxAge: 800 }, 2800],
    [{ until: 2700 }, 2700],
  ]) {
    for (const delta of [-1, 0, 1]) {
      const c = fixture(opts);
      await c.run(3000, 3000, {
        respond(q) {
          assert.equal(q.forRequest.before, end);
          c.now(end + delta);
          return q;
        },
      });
      assert.equal(c.notices.length, Number(delta < 0));
    }
    const c = fixture(opts);
    c.now(end - 50);
    await c.run();
    assert.deepEqual([c.calls, c.notices], [[], []]);
  }
});

// Post-plan stress test. Equal frequency of every fee pair is a sensitivity
// assumption, not an estimate of what sellers or shoppers experience.
test("Across all 25 fee pairs a stale zone can lose viable outcomes without improving exact matches", async () => {
  const fees = [3000, 4000, 5000, 6000, 6001];
  for (const format of ["price", "html", "json"]) {
    let checks = 0,
      exact = 0,
      lower = 0,
      missed = 0,
      silent = 0;
    for (const advertised of fees) {
      for (const actual of fees) {
        const c = fixture({ format });
        await c.run(advertised, actual);
        checks += c.calls.flat().length;
        const best = first(ids, actual),
          [reported] = c.notices;
        assert(c.notices.length <= 1);
        if (!best) {
          assert.equal(reported, undefined);
          silent++;
          continue;
        }
        if (!reported) {
          missed++;
          continue;
        }
        assert.equal(reported.total, String(units[reported.item] + actual));
        assert(Number(reported.total) <= 101000);
        if (reported.item === best) exact++;
        else lower++;
      }
    }
    assert.deepEqual(
      { checks, exact, lower, missed, silent },
      format === "price"
        ? { checks: 50, exact: 10, lower: 10, missed: 0, silent: 5 }
        : { checks: 50, exact: 10, lower: 7, missed: 3, silent: 5 },
    );
  }
});

test("A two-item all grant cannot restore a pair or opt into outside-estimate queries implicitly", async () => {
  const registered = grant(["A4", "A2"]);
  const pair = fixture({ items: registered });
  const all = { items: registered, strategy: "all", allowOutsideEstimate: false };
  const strict = fixture(all);
  await pair.run(6000, 3000);
  await strict.run(6000, 3000);
  assert.deepEqual(pair.calls, [["A4", "A2"]]);
  assert.deepEqual(strict.calls, [["A2"]]);
  assert.equal(pair.notices[0].item, "A4");
  assert.equal(strict.notices[0].item, "A2");
  assert.throws(() => fixture(all, pair.saved[0]));
  assert.throws(() => fixture({ items: registered }, strict.saved[0]));
});
