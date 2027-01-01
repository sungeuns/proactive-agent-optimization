"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHmac } = require("node:crypto");
const { mkdtempSync, rmSync, statSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { bridge } = require("../server.cjs");
const { feed, now, openState } = require("../state.cjs");
const { watch } = require("../watch.cjs");
const { local, publicConfig } = require("../agent.cjs");

function fixture(t) {
  let clock = 1800000000;
  t.mock.method(Date, "now", () => clock * 1000);
  const dir = mkdtempSync(join(tmpdir(), "offerwatch-state-"));
  const env = {
    OW_STATE_DIR: dir,
    OW_SOURCE: "woocommerce",
    OW_MERCHANT: "demo",
    OW_SKU: "Q",
    OW_DELIVERY_KRW: "3000",
    OW_WATCH_ID: "private-grant",
    OW_CEILING: "700000",
    OW_EXPIRES: String(clock + 120),
    OW_WOO_PRODUCT_ID: "123",
    OW_WOO_QUOTE_URL: "https://shop.invalid/wp-json/offerwatch/v1/quote",
    OW_WOO_SECRET: "a".repeat(32),
    OW_WOO_READ_TOKEN: "b".repeat(32),
  };
  const quote = {
    product_id: "123",
    currency: "KRW",
    stock: true,
    price: 800000,
  };
  const requests = [];
  async function fetchQuote(url, options) {
    requests.push({ url, options });
    return Response.json(quote);
  }
  function signed(id, fields = {}) {
    const raw = Buffer.from(
      JSON.stringify({
        event_id: id,
        product_id: "123",
        timestamp: now(),
        ...fields,
      }),
    );
    const mac = createHmac("sha256", env.OW_WOO_SECRET)
      .update(raw)
      .digest("hex");
    return [{ "x-offerwatch-signature": mac }, raw];
  }
  // Use separate connections as the stdio bridge and agent do.
  let agent, server;
  function close() {
    agent?.close();
    server?.close();
    agent = server = undefined;
  }
  t.after(() => {
    close();
    rmSync(dir, { recursive: true, force: true });
  });
  function open() {
    close();
    agent = openState(dir);
    server = openState(dir);
    const store = bridge(publicConfig(env), server, fetchQuote);
    const grant = watch(agent, env);
    return { store, grant, current: () => feed(agent) };
  }
  return {
    env,
    quote,
    requests,
    open,
    signed,
    advance: (seconds) => {
      clock += seconds;
    },
  };
}

async function active(t) {
  const f = fixture(t);
  const session = f.open();
  const { store, grant } = session;
  assert.equal(grant.enroll(), "pending");
  assert.deepEqual(grant.commit(await store.read()), {
    decision: "baseline",
    reason: "active",
    version: 1,
  });
  f.quote.price = 697000; // At the ceiling including delivery.
  assert.equal(grant.note(store.accept(...f.signed("sale"))), true);
  return { ...f, ...session };
}

test("an invalidation during the store read discards the in-flight price", async (t) => {
  const { store, grant, current, signed, quote } = await active(t);
  const pending = store.read();
  quote.price = 850000;
  const withdrawal = store.accept(...signed("withdrawal"));
  await assert.rejects(pending, /Invalid configuration or observation/);
  assert.equal(current().rev, 3);
  assert.equal(current().priced, 1);
  assert.equal(grant.note(withdrawal), true);
  const high = await store.read();
  assert.deepEqual(grant.commit(high), {
    decision: "silent",
    reason: "over-budget",
    version: 3,
  });
  assert.equal(grant.note(withdrawal), false);
  assert.equal(grant.commit(high).reason, "duplicate");
  assert.equal(grant.receipt(), undefined);
});

test("a withdrawal after the read blocks commit before its MCP hint arrives", async (t) => {
  const { store, grant, signed, quote } = await active(t);
  const sale = await store.read();
  quote.stock = false;
  const withdrawal = store.accept(...signed("unavailable"));
  assert.equal(grant.get().announced, 2);
  assert.deepEqual(grant.commit(sale), { decision: "retry", reason: "behind" });
  assert.equal(grant.get().seen, 1);
  assert.equal(grant.note(withdrawal), true);
  assert.equal(grant.commit(await store.read()).reason, "sold-out");
  assert.equal(grant.receipt(), undefined);
});

test("restart preserves an unpriced revision and recovers it exactly once", async (t) => {
  const f = await active(t);
  const old = await f.store.read();
  const next = f.signed("changed");
  const hint = f.store.accept(...next);
  assert.equal(f.grant.note(hint), true);
  f.quote.price = 680000;
  const { store, grant, current } = f.open();
  assert.equal(grant.enroll(), "active");
  assert.equal(current().rev, 3);
  assert.equal(current().priced, 2);
  assert.equal(grant.get().announced, 3);
  assert.equal(grant.get().seen, 1);
  assert.equal(store.accept(...next), null);
  assert.equal(grant.note(hint), false);
  assert.equal(grant.commit(old).decision, "retry");
  assert.equal(grant.receipt(), undefined);
  const fresh = await store.read();
  assert.deepEqual(grant.commit(fresh).alert, {
    merchant: "demo",
    sku: "Q",
    total: 683000,
    version: 3,
    currency: "KRW",
  });
  assert.equal(grant.commit(fresh).decision, "stop");
  const reopened = f.open().grant;
  assert.equal(reopened.enroll(), "completed");
  assert.equal(reopened.eligibleToRead(), false);
  assert.equal(reopened.receipt().version, 3);
  assert.equal(reopened.receipt().total, 683000);
});

test("local revocation from another connection wins over an eligible read", async (t) => {
  const { store, grant, env } = await active(t);
  const sale = await store.read();
  assert.deepEqual(local("revoke", env), { revoked: true });
  assert.equal(grant.commit(sale).decision, "stop");
  assert.equal(grant.enroll(), "revoked");
  assert.equal(grant.receipt(), undefined);
});

test("both quote and grant deadlines are exclusive at commit", async (t) => {
  const { store, grant, advance } = await active(t);
  const expired = await store.read();
  advance(30);
  assert.equal(grant.commit(expired).decision, "retry");
  assert.equal(grant.get().seen, 1);
  advance(89);
  const fresh = await store.read();
  advance(1);
  assert.equal(grant.commit(fresh).decision, "stop");
  assert.equal(grant.eligibleToRead(), false);
  assert.equal(grant.receipt(), undefined);
});

test("a satisfied baseline never becomes a new alert", async (t) => {
  const f = fixture(t);
  f.quote.price = 697000;
  const { grant, store } = f.open();
  grant.enroll();
  assert.equal(grant.commit(await store.read()).reason, "satisfied");
  assert.equal(grant.eligibleToRead(), false);
  assert.equal(grant.receipt(), undefined);
});

test("Woo authenticates exact bytes and rejects stale or conflicting deliveries", (t) => {
  const { open, signed, requests } = fixture(t);
  const { store, current } = open();
  const [headers, raw] = signed("first");
  assert.throws(() => store.accept({}, raw));
  assert.throws(() =>
    store.accept(headers, Buffer.concat([raw, Buffer.from(" ")])),
  );
  assert.throws(() =>
    store.accept(...signed("first", { timestamp: now() - 300 })),
  );
  assert.throws(() =>
    store.accept(...signed("first", { timestamp: now() + 1 })),
  );
  assert.throws(() => store.accept(...signed("first", { price: 100 })));
  assert.equal(store.accept(...signed("first", { product_id: "999" })), null);
  assert.equal(current().rev, 1);
  const hint = store.accept(headers, raw);
  assert.deepEqual(hint.data, { merchant: "demo", sku: "Q", version: 2 });
  assert.equal(store.accept(headers, raw), null);
  assert.throws(() =>
    store.accept(...signed("first", { timestamp: now() - 1 })),
  );
  assert.equal(current().rev, 2);
  assert.equal(requests.length, 0);
});

test("invalid Woo responses leave the pending revision available for recovery", async (t) => {
  const { store, grant, quote, current } = await active(t);
  const valid = { ...quote };
  for (const invalid of [
    { product_id: "456" },
    { currency: "USD" },
    { stock: "false" },
    { price: 697000.5 },
    { price: null },
  ]) {
    Object.assign(quote, invalid);
    await assert.rejects(store.read(), /Invalid configuration or observation/);
    assert.equal(current().priced, 1);
    assert.equal(grant.get().announced, 2);
    assert.equal(grant.receipt(), undefined);
    Object.assign(quote, valid);
  }
  assert.equal(grant.commit(await store.read()).alert.version, 2);
});

test("private grant data stays out of server configuration and Woo reads", async (t) => {
  const { env, requests, grant, store } = await active(t);
  const config = publicConfig(env);
  for (const key of ["OW_CEILING", "OW_WATCH_ID", "OW_EXPIRES"]) {
    assert.equal(Object.hasOwn(config, key), false);
  }
  assert.equal(statSync(env.OW_STATE_DIR).mode & 0o077, 0);
  assert.equal(
    statSync(join(env.OW_STATE_DIR, "watch.sqlite")).mode & 0o077,
    0,
  );
  const sale = await store.read();
  assert.equal(grant.commit(sale).alert.total, 700000);
  assert.equal(requests.length, 2);
  for (const { url, options } of requests) {
    assert.equal(url, env.OW_WOO_QUOTE_URL);
    assert.equal(options.redirect, "error");
    assert.equal(options.body, undefined);
    assert.deepEqual(options.headers, {
      "X-OfferWatch-Token": env.OW_WOO_READ_TOKEN,
      "Cache-Control": "no-cache",
    });
  }
});
