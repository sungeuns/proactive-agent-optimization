"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const { spawnSync } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const { enroll, receive, revoke } = require("../tools/booth.cjs");

const grant = {
  id: "a",
  scope: "A.63122",
  sku: "X03",
  budget: 10000,
  from: 10,
  until: 50000,
  approved: true,
};
const notice = {
  id: "a",
  scope: "A.63122",
  sku: "X03",
  rev: 1,
  at: 100,
  until: 9000,
  unit: 9703,
  ship: 241,
  fee: 0,
  total: 9944,
};
const ok = { stop: true };
const open = { stop: false };
const status = (db, id = "a") => {
  const row = db.prepare("SELECT seen,spent,displayed,revoked FROM booth WHERE id=?").get(id);
  return [row.seen, row.spent, row.displayed, row.revoked];
};

function watch(t, change = {}) {
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  enroll(db, { ...grant, ...change });
  return db;
}

function store(t) {
  const root = mkdtempSync(join(tmpdir(), "booth-test-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  return join(root, "receiver.sqlite");
}

function host(at = 100) {
  const calls = { ms: at, quotes: [], displays: [] };
  return {
    calls,
    now: () => calls.ms,
    quote: async (input) => {
      calls.quotes.push(input);
      return [241, 0, 9944];
    },
    present: async (input, live) => {
      assert.equal(live(), true);
      calls.displays.push(input);
      calls.ms += 500;
      return live();
    },
  };
}

test("a lost incoming packet can skip revisions, a lost outbound acknowledgment needs no second cart", async (t) => {
  const db = watch(t, { budget: 9944 });
  const h = host();
  const request = { ...notice, rev: 2 };
  assert.deepEqual(await receive(db, request, h), ok);
  assert.deepEqual(status(db), [2, 1, 2, 0]);
  h.calls.ms = 60000;
  for (const rev of [2, 1, 3]) assert.deepEqual(await receive(db, { ...notice, rev }, h), ok);
  assert.deepEqual(h.calls.quotes, [{ scope: "A.63122", sku: "X03" }]);
  assert.deepEqual(h.calls.displays, [{ sku: "X03", total: 9944, end: 9000 }]);
  await assert.rejects(receive(db, { ...request, sku: "X04" }, h));
  await assert.rejects(receive(db, { ...request, privateBudget: 0 }, h));
  assert.throws(() => enroll(db, grant));
});

test("approval, scope and literal money fields fail closed before a reservation", async (t) => {
  const db = watch(t);
  const h = host();
  const badIds = ["", "a/b", "_tag", "a".repeat(65), "A\n", null, true, 1];
  const badMoney = [NaN, Infinity, -1, -0, 0.5, 1e12 + 1, "100", null, true];
  for (const patch of [
    ...badIds.flatMap((id) => [{ id }, { sku: id }, { scope: id }]),
    ...badMoney.map((budget) => ({ budget })),
    { approved: false },
    { approved: 1 },
    { from: 50000 },
    { from: -1 },
    { until: 2 ** 53 },
    { extra: 1 },
  ])
    assert.throws(() => enroll(db, { ...grant, id: "new", ...patch }));
  assert.throws(() => enroll(db, { ...grant, budget: 0 }));
  assert.throws(() => revoke(db, "other"));
  for (const bad of [
    null,
    {},
    [],
    { ...notice, budget: 0 },
    { ...notice, approved: true },
    ...Object.keys(notice).map((key) => {
      const v = { ...notice };
      delete v[key];
      return v;
    }),
    ...[
      { id: "unknown" },
      { scope: "A.63123" },
      { sku: "X04" },
      { total: 9945 },
      { until: 100 },
      { at: -1 },
      ...[0, -1, 1.5, "1", true, NaN, Infinity, 2 ** 53].map((rev) => ({ rev })),
      ...badIds.flatMap((id) => [{ id }, { scope: id }, { sku: id }]),
      ...badMoney.flatMap((v) => ["total", "fee", "unit", "ship"].map((k) => ({ [k]: v }))),
    ].map((patch) => ({ ...notice, ...patch })),
  ])
    await assert.rejects(receive(db, bad, h));
  assert.deepEqual(status(db), [0, 0, 0, 0]);
  assert.equal(h.calls.quotes.length, 0);
  assert.deepEqual(await receive(db, notice, h), ok);
});

test("early, late, over-budget and too-short offers leave the one authorized cart available", async (t) => {
  const db = watch(t, { until: 2200 });
  const h = host(99);
  assert.deepEqual(await receive(db, notice, h), open);
  h.calls.ms = 100;
  assert.deepEqual(await receive(db, { ...notice, at: 9 }, h), open);
  assert.deepEqual(await receive(db, { ...notice, at: 10, until: 100 }, h), open);
  assert.deepEqual(await receive(db, { ...notice, unit: 9760, total: 10001 }, h), open);
  assert.deepEqual(await receive(db, notice, h), open);
  assert.deepEqual(await receive(db, { ...notice, rev: 2, until: 600 }, h), open);
  assert.deepEqual(status(db), [2, 0, 0, 0]);
  assert.equal(h.calls.quotes.length, 0);
  assert.deepEqual(await receive(db, { ...notice, rev: 3 }, h), ok);
  assert.deepEqual(h.calls.displays, [{ sku: "X03", total: 9944, end: 2200 }]);
  const ended = watch(t, { until: 600 });
  assert.deepEqual(await receive(ended, notice, h), open);
  assert.equal(h.calls.quotes.length, 1);
});

test("a mismatch, malformed quote, and changed breakdown all exhaust the grant", async (t) => {
  for (const actual of [
    null,
    [],
    [241, 0],
    [241, 0, 9944, 1],
    [241, 0, "9944"],
    [241, -0, 9944],
    [240, 1, 9944],
    [241, 0, 9943],
    [241, 0, 10001],
  ]) {
    const db = watch(t);
    const h = host();
    const request = async () => actual;
    assert.deepEqual(await receive(db, notice, { ...h, quote: request }), open);
    assert.deepEqual(await receive(db, { ...notice, rev: 2 }, h), open);
    assert.deepEqual(status(db), [1, 1, 0, 0]);
    assert.equal(h.calls.quotes.length, 0);
    assert.equal(h.calls.displays.length, 0);
    revoke(db, "a");
    assert.deepEqual(await receive(db, notice, h), ok);
    assert.deepEqual(status(db), [1, 1, 0, 1]);
  }
});

test("only literal confirmation and 500ms after a successful quote qualify before both deadlines", async (t) => {
  for (const [delay, visible, confirmed, stop] of [
    [1000, 499, true, false],
    [1000, 500, true, true],
    [1000, 500, false, false],
    [1000, 500, "true", false],
    [8399, 500, true, true],
    [8399, 501, true, false],
    [8400, 500, true, false],
  ]) {
    const db = watch(t);
    const h = host();
    let calls = 0;
    const quote = async () => {
      h.calls.ms += delay;
      return [241, 0, 9944];
    };
    const present = async (_, live) => {
      calls++;
      assert.ok(live());
      h.calls.ms += visible;
      assert.equal(live(), h.calls.ms < 9000);
      return confirmed;
    };
    assert.deepEqual(await receive(db, notice, { ...h, quote, present }), { stop });
    assert.equal(calls, Number(delay < 8400));
    assert.deepEqual(status(db), [1, 1, Number(stop), 0]);
  }
});

test("while a quote is pending, duplicate callbacks on a second SQLite connection see the persisted claim", async (t) => {
  const path = store(t);
  const db = new DatabaseSync(path),
    peer = new DatabaseSync(path);
  t.after(() => {
    db.close();
    peer.close();
  });
  enroll(db, grant);
  const h = host(),
    gate = Promise.withResolvers();
  const offer = { ...notice };
  const pending = receive(db, offer, {
    ...h,
    quote: async (data) => {
      assert.ok(Object.isFrozen(data));
      return gate.promise;
    },
  });
  assert.deepEqual(status(peer), [1, 1, 0, 0]);
  const duplicates = await Promise.all(
    [1, 2, 3].map((rev) => receive(peer, { ...notice, rev }, h)),
  );
  assert.deepEqual(duplicates, [open, open, open]);
  assert.equal(h.calls.quotes.length, 0);
  Object.assign(offer, { id: "other", sku: "X99", total: 99, until: 101, rev: 99 });
  gate.resolve([241, 0, 9944]);
  assert.deepEqual(await pending, ok);
  assert.deepEqual(h.calls.displays, [{ sku: "X03", total: 9944, end: 9000 }]);
  assert.ok(Object.isFrozen(h.calls.displays[0]));
  assert.deepEqual(status(peer), [1, 1, 1, 0]);
  assert.deepEqual(await receive(peer, notice, h), ok);
});

test("revocation before work, during a quote or during display cancels success and acknowledges termination", async (t) => {
  for (const phase of ["before", "quote", "display"]) {
    const db = watch(t);
    const h = host(),
      entered = Promise.withResolvers(),
      resume = Promise.withResolvers();
    if (phase === "before") revoke(db, "a");
    const pending = receive(db, notice, {
      ...h,
      quote: async (input) => {
        if (phase === "quote") {
          entered.resolve();
          await resume.promise;
        }
        return h.quote(input);
      },
      present: async (_, live) => {
        assert.equal(live(), true);
        entered.resolve();
        await resume.promise;
        assert.equal(live(), false);
        h.calls.ms += 500;
        return true;
      },
    });
    if (phase !== "before") {
      await entered.promise;
      revoke(db, "a");
      resume.resolve();
    }
    assert.deepEqual(await pending, ok);
    assert.deepEqual(await receive(db, { ...notice, rev: 2 }, h), ok);
    assert.equal(h.calls.quotes.length, Number(phase !== "before"));
    assert.deepEqual(status(db), phase === "before" ? [0, 0, 0, 1] : [1, 1, 0, 1]);
  }
});

test("reopening the file preserves completed, revoked, and failed authorizations", async (t) => {
  const path = store(t);
  let db = new DatabaseSync(path);
  const h = host();
  const failure = async () => {
    throw Error("interrupted");
  };
  for (const id of ["ok", "cancel", "quote", "present"]) {
    enroll(db, { ...grant, id });
    if (id === "cancel") revoke(db, id);
    else if (id === "ok") assert.deepEqual(await receive(db, { ...notice, id }, h), ok);
    else
      await assert.rejects(receive(db, { ...notice, id }, { ...h, [id]: failure }), /interrupted/);
  }
  db.close();
  db = new DatabaseSync(path);
  t.after(() => db.close());
  const retry = host();
  for (const id of ["ok", "cancel", "quote", "present"]) {
    const stop = id === "ok" || id === "cancel";
    assert.deepEqual(await receive(db, { ...notice, id, rev: 2 }, retry), { stop });
    assert.throws(() => enroll(db, { ...grant, id }));
  }
  assert.equal(retry.calls.quotes.length, 0);
  assert.equal(retry.calls.displays.length, 0);
});

test("invalid or regressing clocks before and after reservation", async (t) => {
  const db = watch(t);
  for (const n of [-1, NaN, Infinity, 1.5, 2 ** 53])
    await assert.rejects(receive(db, notice, host(n)));
  assert.deepEqual(status(db), [0, 0, 0, 0]);
  const h = host();
  await assert.rejects(
    receive(db, notice, {
      ...h,
      quote: async () => {
        h.calls.ms--;
        return [241, 0, 9944];
      },
    }),
  );
  assert.deepEqual(status(db), [1, 1, 0, 0]);
  assert.deepEqual(await receive(db, { ...notice, rev: 2 }, h), open);
});

test("caller transactions cannot roll back a claimed grant or provisional display acknowledgment", async (t) => {
  const db = watch(t);
  const h = host();
  db.exec("BEGIN");
  assert.throws(() => enroll(db, { ...grant, id: "b" }));
  assert.throws(() => revoke(db, "a"));
  await assert.rejects(receive(db, notice, h));
  db.exec("ROLLBACK");
  assert.equal(h.calls.quotes.length, 0);
  assert.deepEqual(status(db), [0, 0, 0, 0]);
  await assert.rejects(
    receive(db, notice, {
      ...h,
      present: async () => {
        db.exec("BEGIN");
        h.calls.ms += 500;
        return true;
      },
    }),
  );
  db.exec("ROLLBACK");
  assert.deepEqual(status(db), [1, 1, 0, 0]);
  assert.deepEqual(await receive(db, { ...notice, rev: 2 }, h), open);
  assert.equal(h.calls.quotes.length, 1);
});

test("process exit during the cart leaves a durable claim without a display receipt", async (t) => {
  const path = store(t);
  const setup = new DatabaseSync(path);
  enroll(setup, grant);
  setup.close();
  const child = spawnSync(
    process.execPath,
    [
      "-e",
      `
    const { DatabaseSync } = require("node:sqlite");
    const { receive } = require(process.argv[1]);
    const db = new DatabaseSync(process.argv[2]);
    receive(db, JSON.parse(process.argv[3]), {
      now: () => 100,
      quote: async () => process.exit(23),
      present: async () => process.exit(24),
    });
  `,
      require.resolve("../tools/booth.cjs"),
      path,
      JSON.stringify(notice),
    ],
    { encoding: "utf8", timeout: 5000 },
  );
  assert.equal(child.status, 23, child.stderr);
  const db = new DatabaseSync(path);
  t.after(() => db.close());
  const h = host();
  assert.deepEqual(status(db), [1, 1, 0, 0]);
  assert.deepEqual(await receive(db, { ...notice, rev: 2 }, h), open);
  assert.equal(h.calls.quotes.length, 0);
  assert.equal(h.calls.displays.length, 0);
});

test("zero and maximum allowed amounts, largest revision, and exact identifier lengths", async (t) => {
  for (const total of [0, 1e12]) {
    const id = "a".repeat(64);
    const db = watch(t, { id, budget: total });
    const h = host();
    const rev = Number.MAX_SAFE_INTEGER;
    assert.deepEqual(
      await receive(
        db,
        { ...notice, id, unit: total, fee: 0, ship: 0, total, rev },
        { ...h, quote: async () => [0, 0, total] },
      ),
      ok,
    );
    assert.deepEqual(status(db, id), [rev, 1, rev, 0]);
  }
});
