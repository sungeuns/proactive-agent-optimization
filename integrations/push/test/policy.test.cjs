"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createHmac } = require("node:crypto");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { binding } = require("../binding.cjs");
const { publicConfig, local } = require("../agent.cjs");
const { bridge } = require("../server.cjs");
const { openState, feed, now } = require("../state.cjs");
const { watch } = require("../watch.cjs");

// Only the upstream GET is simulated. Webhook authentication, SQLite and
// policy decisions run through the same modules as the two stdio processes.
function fixture(t, rule = "state") {
  const resource = rule === "state";
  const dir = mkdtempSync(join(tmpdir(), "push-policy-"));
  const secret = "a".repeat(32);
  const env = {
    OW_RULE: rule,
    OW_WATCH_ID: "private-01",
    OW_EXPIRES: String(now() + 600),
    OW_STATE_DIR: dir,
    ...(resource
      ? {
          OW_SOURCE: "resource",
          OW_SUBJECT: "job-42",
          OW_TARGET: "succeeded",
          OW_RESOURCE_URL: "https://jobs.invalid/jobs/42",
          OW_RESOURCE_SECRET: secret,
          OW_RESOURCE_READ_TOKEN: "b".repeat(32),
        }
      : {
          OW_SOURCE: "woocommerce",
          OW_SKU: "Q",
          OW_MERCHANT: "demo",
          OW_DELIVERY_KRW: "3000",
          OW_WOO_QUOTE_URL: "https://shop.invalid/wp-json/offerwatch/v1/quote",
          OW_WOO_PRODUCT_ID: "123",
          OW_WOO_SECRET: secret,
          OW_WOO_READ_TOKEN: "b".repeat(32),
        }),
  };
  const current = resource
    ? { subject: env.OW_SUBJECT, revision: 42, status: "queued" }
    : { product_id: "123", currency: "KRW", price: 800000, stock: false };
  const requests = [];
  async function read(url, init) {
    requests.push({ url, init });
    return Response.json(current);
  }
  let db, server;
  function close() {
    db?.close();
    server?.close();
    db = server = undefined;
  }
  t.after(() => {
    close();
    rmSync(dir, { recursive: true, force: true });
  });
  function open() {
    close();
    db = openState(dir);
    server = openState(dir);
    const store = bridge(publicConfig(env), server, read);
    const grant = watch(db, env);
    function notify(revision) {
      const message = resource
        ? { subject: env.OW_SUBJECT, revision }
        : { product_id: "123", event_id: "update-" + revision };
      const raw = Buffer.from(JSON.stringify({ ...message, timestamp: now() }));
      const header = resource ? "x-agent-signature" : "x-offerwatch-signature";
      const mac = createHmac("sha256", secret).update(raw).digest("hex");
      return store.accept({ [header]: mac }, raw);
    }
    async function baseline(expected = "active") {
      assert.equal(grant.enroll(), "pending");
      assert.deepEqual(grant.commit(await store.read()), {
        decision: "baseline",
        reason: expected,
        version: 1,
      });
    }
    return { store, grant, notify, baseline, state: () => feed(db) };
  }
  const enroll = (changes) => watch(db, { ...env, ...changes }).enroll();
  return { env, current, open, enroll, requests };
}

test("upstream revision floor survives restart independently of the MCP version", async (t) => {
  const f = fixture(t);
  const first = f.open();
  await first.baseline();
  assert.equal(first.state().minimum, 42);
  assert.equal(first.notify(42), null);
  const hint = first.notify(80);
  assert.deepEqual(hint.data, { subject: "job-42", version: 2 });
  assert.equal(first.grant.note(hint), true);
  assert.equal(first.notify(70), null);
  assert.equal(first.notify(80), null);
  assert.equal(first.state().rev, 2);
  assert.equal(first.state().minimum, 80);
  const { store, grant, notify, state } = f.open();
  assert.equal(grant.enroll(), "active");
  assert.equal(grant.get().announced, 2);
  assert.equal(notify(79), null);
  assert.equal(notify(80), null);
  Object.assign(f.current, { revision: 79, status: "succeeded" });
  await assert.rejects(store.read());
  assert.equal(state().upstream, 42);
  assert.equal(state().priced, 1);
  Object.assign(f.current, { revision: 90, status: "running" });
  assert.deepEqual(grant.commit(await store.read(), hint), {
    decision: "silent",
    reason: "other-state",
    version: 2,
  });
  assert.equal(state().minimum, 90);
  assert.equal(notify(89), null);
  assert.equal(grant.note(hint), false);
  f.current.status = "succeeded"; // A revision cannot change meaning.
  await assert.rejects(store.read());
  assert.equal(state().status, "running");
  assert.equal(grant.receipt(), undefined);
});

test("a withdrawn match cannot commit during or immediately after a status read", async (t) => {
  const f = fixture(t);
  const { grant, store, notify, baseline } = f.open();
  await baseline();
  Object.assign(f.current, { revision: 43, status: "succeeded" });
  assert.equal(grant.note(notify(43)), true);
  const pending = store.read();
  Object.assign(f.current, { revision: 44, status: "running" });
  const newer = notify(44);
  await assert.rejects(pending);
  assert.equal(grant.note(newer), true);
  assert.equal(grant.commit(await store.read(), newer).reason, "other-state");
  Object.assign(f.current, { revision: 45, status: "succeeded" });
  const match = notify(45);
  assert.equal(grant.note(match), true);
  const stale = await store.read();
  Object.assign(f.current, { revision: 46, status: "cancelled" });
  const withdrawn = notify(46);
  assert.equal(grant.commit(stale, match).decision, "retry");
  assert.equal(grant.note(withdrawn), true);
  assert.equal(
    grant.commit(await store.read(), withdrawn).reason,
    "other-state",
  );
  assert.equal(grant.receipt(), undefined);
});

for (const rule of ["state", "restock"]) {
  const match =
    rule === "state" ? { revision: 95, status: "succeeded" } : { stock: true };
  test(
    rule + " recovers a missed transition once for an active watch",
    async (t) => {
      const f = fixture(t, rule);
      await f.open().baseline();
      Object.assign(f.current, match); // No notification reached the bridge.
      const { grant, store } = f.open();
      assert.equal(grant.enroll(), "active");
      const outcome = grant.commit(await store.read());
      assert.equal(outcome.decision, "candidate");
      assert.equal(outcome.alert.kind, rule);
      assert.equal(outcome.alert.version, 2);
      assert.equal(f.open().grant.enroll(), "completed");
      const inbox = local("inbox", f.env);
      assert.equal(inbox.status, "completed");
      assert.deepEqual(inbox.receipt, {
        ...outcome.alert,
        checked: inbox.receipt.checked,
      });
    },
  );

  test(
    rule + " already matching at enrollment never arms, even after restart",
    async (t) => {
      const f = fixture(t, rule);
      Object.assign(f.current, match);
      await f.open().baseline("satisfied");
      const { grant } = f.open();
      assert.equal(grant.enroll(), "satisfied");
      assert.equal(grant.eligibleToRead(), false);
      assert.equal(grant.receipt(), undefined);
    },
  );
}

test("resource target stays off the server, subscription, notifications and read requests", async (t) => {
  const f = fixture(t);
  const { grant, store, notify, baseline } = f.open();
  await baseline();
  const config = publicConfig(f.env);
  for (const key of ["OW_TARGET", "OW_RULE", "OW_WATCH_ID", "OW_EXPIRES"]) {
    assert.equal(Object.hasOwn(config, key), false);
  }
  const subscription = binding(f.env);
  assert.equal(subscription.event, "resource.changed");
  assert.equal(subscription.tool, "get_state");
  assert.deepEqual(subscription.args, { subject: "job-42" });
  Object.assign(f.current, { revision: 84, status: "succeeded" });
  const hint = notify(84);
  assert.equal(grant.note(hint), true);
  assert.deepEqual(grant.commit(await store.read(), hint).alert, {
    kind: "state",
    subject: "job-42",
    status: "succeeded",
    version: 2,
  });
  assert.equal(f.requests.length, 2);
  assert.doesNotMatch(
    JSON.stringify([config, subscription, hint, f.requests]),
    /succeeded|private-01/,
  );
});

test("restock ignores price changes until stock returns, even at a higher price", async (t) => {
  const f = fixture(t, "restock");
  const { grant, store, notify, baseline } = f.open();
  await baseline();
  assert.equal(grant.get().ceiling, null);
  f.current.price = 600000;
  const sale = notify(1);
  assert.equal(grant.note(sale), true);
  assert.equal(grant.commit(await store.read(), sale).reason, "sold-out");
  assert.equal(grant.receipt(), undefined);
  Object.assign(f.current, { stock: true, price: 900000 });
  const restocked = notify(2);
  assert.equal(grant.note(restocked), true);
  assert.deepEqual(grant.commit(await store.read(), restocked).alert, {
    kind: "restock",
    merchant: "demo",
    sku: "Q",
    total: 903000,
    version: 3,
    currency: "KRW",
  });
});

test("grant IDs cannot be reused with another target, subject or policy", async (t) => {
  const job = fixture(t);
  await job.open().baseline();
  for (const changes of [
    { OW_TARGET: "failed" },
    { OW_SUBJECT: "job-99" },
    { OW_EXPIRES: String(now() + 3600) },
  ])
    assert.throws(() => job.enroll(changes));
  const stock = fixture(t, "restock");
  await stock.open().baseline();
  assert.throws(() => stock.enroll({ OW_RULE: "price", OW_CEILING: "700000" }));
  assert.equal(job.enroll({}), "active");
  assert.equal(stock.enroll({}), "active");
});

test("unsupported rule combinations and malformed targets fail before enrollment", (t) => {
  const job = fixture(t);
  const stock = fixture(t, "restock");
  const jobGrant = job.open().grant;
  const stockGrant = stock.open().grant;
  for (const changes of [
    { OW_RULE: "price" },
    { OW_RULE: "restock" },
    { OW_CEILING: "700000" },
    ...[true, 1, null, undefined, "", "..", "run action"].map((OW_TARGET) => ({
      OW_TARGET,
    })),
  ])
    assert.throws(() => job.enroll(changes));
  for (const changes of [
    { OW_RULE: "state" },
    { OW_RULE: "price" },
    { OW_RULE: "unknown" },
    { OW_CEILING: "700000" },
    { OW_TARGET: "in-stock" },
  ])
    assert.throws(() => stock.enroll(changes));
  assert.equal(jobGrant.get(), undefined);
  assert.equal(stockGrant.get(), undefined);
});

test("malformed MCP hints and mismatched state cannot advance a grant", async (t) => {
  const f = fixture(t);
  const { grant, store, notify, baseline } = f.open();
  await baseline();
  Object.assign(f.current, { revision: 73, status: "running" });
  const hint = notify(73);
  for (const changes of [
    { name: "offer.changed" },
    { eventId: "resource-73" },
    { timestamp: new Date((now() - 301) * 1000).toISOString() },
    { data: { ...hint.data, subject: "job-99" } },
    { data: { ...hint.data, status: "succeeded" } },
    { data: { ...hint.data, version: "2" } },
  ])
    assert.throws(() => grant.note({ ...hint, ...changes }));
  assert.equal(grant.get().announced, 1);
  assert.equal(grant.note(hint), true);
  const quote = JSON.parse(await store.read());
  const commit = (changes) =>
    grant.commit(JSON.stringify({ ...quote, ...changes }), hint);
  assert.throws(() => commit({ subject: "job-99" }));
  assert.throws(() => commit({ valid_until: String(quote.valid_until) }));
  assert.equal(commit({ revision: 74 }).decision, "retry");
  assert.equal(commit({ status: "succeeded" }).decision, "retry");
  assert.equal(grant.get().seen, 1);
  assert.equal(grant.receipt(), undefined);
});
