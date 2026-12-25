"use strict";
// Two local agents, one trusted quote endpoint. All inputs and grants are synthetic.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { checkOffer } = require("../../docs/bindings.js");
const { openRelay, listen, respond } = require("./relay.cjs");
const scope = { merchant: "demo", sku: "Q", peer: "shop-relay" };
const now = Date.parse("2030-01-01T00:00:00Z") / 1000;
const timestamp = (t) => new Date(t * 1000).toISOString().replace(".000Z", "Z");
async function run() {
  const budget = 713491;
  let watch,
    offer,
    duringRead,
    reads = 0,
    relay;
  const inbox = [],
    outcomes = [];
  const store = await listen(async (req, res) => {
    assert.equal(req.method, "GET");
    assert.equal(req.url, "/offers/Q");
    assert.equal(req.headers.authorization, undefined);
    reads++;
    if (duringRead) duringRead();
    respond(res, 200, offer);
  });
  const quoteURL = "http://127.0.0.1:" + store.address().port + "/offers/Q";

  async function review(hint) {
    const grant = watch;
    const allowed = () => grant && watch === grant && grant.active && now < grant.until;
    if (!allowed()) return;
    const v = hint.data.version;
    if (v < grant.highest || v <= grant.resolved) return;
    grant.highest = v;
    const response = await fetch(quoteURL, { redirect: "error", signal: AbortSignal.timeout(2000) });
    assert.equal(response.status, 200);
    const quote = checkOffer(await response.json(), scope, now);
    if (!allowed() || quote.version < grant.highest || quote.version <= grant.resolved) return;
    grant.resolved = quote.version;
    if (quote.stock && quote.total <= grant.ceiling) {
      grant.active = false;
      inbox.push({ revision: quote.version, total: quote.total });
    }
  }

  try {
    relay = await openRelay({ scope, now: () => now, review, budget });
    const { statusCodes } = relay;
    const fresh = () => ({ active: true, until: now + 60, ceiling: budget, highest: 1, resolved: 1 });
    const setQuote = (version, total, stock = true) => {
      offer = {
        merchant: "demo",
        sku: "Q",
        currency: "KRW",
        version,
        total,
        stock,
        valid_until: now + 60,
      };
    };
    async function test(label, v, expectedReads, receipts, options = {}) {
      const { status = 200, age = 0 } = options;
      const hint = {
        eventId: "evt-" + v,
        name: "offer.changed",
        timestamp: timestamp(now - age),
        data: { merchant: "demo", sku: "Q", version: v },
        cursor: "private-cursor",
      };

      const [before, seen, count, calls] = [reads, inbox.length, relay.executions, statusCodes.length];
      const send = relay.send(hint, "msg-" + outcomes.length, options);
      if (status !== 200) await assert.rejects(send);
      else await send;
      assert.deepEqual(statusCodes.slice(calls), [status], label);
      assert.equal(relay.executions - count, Number(status === 200), label);
      assert.equal(reads - before, expectedReads, label);
      assert.equal(inbox.length - seen, receipts, label);
      outcomes.push({ label, status, reads: reads - before, receipts: inbox.length - seen });
    }

    const versionMismatch = await relay.checkMismatch();
    assert.equal(relay.executions, 0);
    assert.equal(reads, 0);
    setQuote(2, 650000);
    await test("no grant", 2, 0, 0);
    watch = fresh();
    await test("anonymous peer", 2, 0, 0, { status: 401, anonymous: true });
    await test("different variant", 2, 0, 0, {
      status: 422,
      mutate: (m) => (m.parts[0].data.data.sku = "S"),
    });
    await test("invented permission", 2, 0, 0, {
      status: 422,
      mutate: (m) => (m.metadata = { approved: true }),
    });
    await test("expired hint", 2, 0, 0, { status: 422, age: 300 });
    watch.active = false;
    await test("revoked before relay", 2, 0, 0);
    watch = fresh();
    duringRead = () => {
      watch.active = false;
    };
    await test("revoked during verification", 2, 1, 0);
    duringRead = undefined;
    watch = fresh();
    setQuote(3, 900000);
    await test("withdrawn before verification", 2, 1, 0);
    await test("resolved revision", 3, 0, 0);
    setQuote(4, 650000);
    await test("reader behind", 5, 1, 0);
    await test("older discount after newer hint", 4, 0, 0);
    setQuote(5, 650000, false);
    await test("caught up but sold out", 5, 1, 0);
    setQuote(6, 685000);
    await test("restocked", 6, 1, 1);
    await test("same event with a new message ID", 6, 0, 0);
    setQuote(7, 650000);
    await test("one shot already spent", 7, 0, 0);
    assert.deepEqual(inbox, [{ revision: 6, total: 685000 }]);
    return {
      synthetic: true,
      sdk: relay.sdk,
      protocol: relay.protocol,
      transport: "JSONRPC over loopback HTTP",
      card_reads: relay.cards,
      version_mismatch: versionMismatch,
      sdk_sends: statusCodes.length,
      executor_calls: relay.executions,
      quote_reads: reads,
      inbox,
      outcomes,
    };
  } finally {
    try {
      await relay?.close();
    } finally {
      const closed = once(store, "close");
      store.close();
      store.closeAllConnections();
      await closed;
    }
  }
}

run()
  .then((report) => console.log(JSON.stringify(report, null, 2)))
  .catch((error) => {
    console.error(
      error.name,
      error.code || "A2A_CHECK_FAILED",
      error.stack
        .split("\n")
        .find((l) => l.includes("check.cjs"))
        ?.trim(),
    );
    process.exitCode = 1;
  });
