"use strict";

// No Woo install or Playwright. Exercise the real controller and an ephemeral
// loopback endpoint. The shop stub gives each checkout a distinguishable row.
const assert = require("node:assert/strict");
const { mock } = require("node:test");
const {
  gate,
  gateway,
  pagesFor,
} = require("../optional/markup-live-browser.cjs");

const fixture = {
  pages: {
    A: "<head><title>실험</title></head><main>LEAD-B</main>",
    B: "native",
    C: "rate",
    D: "text",
  },
  version: "v0123456789abcdef",
  allVersion: "a1010101010101010",
};
const prior = "aabababababababab";
const pages = pagesFor(fixture, prior);
const message = { sku: "LEAD-B", total: 100000 };
const row = { text: "LEAD-B 100000", visible: true };

function injection() {
  const { A, B, C, D } = fixture.pages;
  const tagged = (label) =>
    '<head><title>실험</title><meta name="offerwatch-cost-version" content="' +
    label +
    '"></head><main>LEAD-B</main>';
  assert.deepEqual(pages, {
    plain: A,
    native: B,
    rate: C,
    text: D,
    retry: A,
    unit: A,
    shipping: tagged(fixture.version),
    terms: tagged(fixture.allVersion),
    lag: tagged(prior),
  });
  assert.equal(pagesFor(fixture).lag, pages.terms);
  const product = {
    ...fixture,
    pages: {
      A,
      B,
      C: '<main class="price">rate</main>',
      D: "<main>text</main>",
    },
  };
  for (const fee of [0, 2200]) {
    const line =
      '<p data-packing="KR">포장비 ' + (fee ? "2,200" : "0") + "원</p>";
    const modified = pagesFor(product, prior, fee);
    for (const key of ["rate", "text"]) {
      assert(modified[key].includes(line));
      modified[key] = modified[key].replace(line, "");
    }
    assert.deepEqual(modified, pagesFor(product, prior));
  }
  assert.throws(() => pagesFor(product, prior, -1), assert.AssertionError);
  for (const invalid of [A + A, pages.shipping, "<main></main>"]) {
    assert.throws(
      () => pagesFor({ ...fixture, pages: { ...fixture.pages, A: invalid } }),
      assert.AssertionError,
    );
  }
  assert.throws(() => pagesFor(fixture, "invalid"), assert.AssertionError);
}

function scenario({
  ask = async () => assert.fail("Unexpected cart"),
  revoked = false,
  hold = false,
} = {}) {
  const out = { requested: {}, order: ["terms", "plain"], first: 20, revoked };
  return { out, handle: gate({ out, pages, step: 2, ask, hold }) };
}

async function sequence() {
  const { handle } = scenario();
  await assert.rejects(handle("page/plain"), assert.AssertionError);
  await assert.rejects(
    handle("inbox", { messages: {} }),
    assert.AssertionError,
  );
  await handle("open", {});
  await assert.rejects(handle("open", {}), assert.AssertionError);
  await assert.rejects(handle("page/unknown"), assert.AssertionError);
  await handle("page/plain");
  await assert.rejects(handle("page/plain"), assert.AssertionError);
  for (const ids of [
    ["plain", "plain"],
    ["terms", "plain"],
    ["plain", "terms"],
  ]) {
    let called = false;
    const test = scenario({
      ask: async () => {
        called = true;
      },
    });
    await test.handle("open", {});
    await test.handle("page/plain");
    // Omit one of the requested reads, or issue them in the wrong cart order.
    if (ids[1] === "terms") await test.handle("page/terms");
    await assert.rejects(test.handle("cart", { ids }), assert.AssertionError);
    assert.equal(called, false);
  }
  for (const batch of [
    { first: 20, carts: [message] },
    { first: 21, carts: [] },
  ]) {
    const test = scenario({ ask: async () => batch });
    await test.handle("open", {});
    await test.handle("page/plain");
    await assert.rejects(
      test.handle("cart", { ids: ["plain"] }),
      assert.AssertionError,
    );
  }
}

async function revokedControls() {
  const { handle, out } = scenario({ revoked: true });
  await handle("open", {});
  await assert.rejects(handle("page/plain"), assert.AssertionError);
  assert.deepEqual(out.requested, {});
  await handle("cart", { ids: [] });
  await assert.rejects(
    handle("inbox", { messages: { plain: message } }),
    assert.AssertionError,
  );
  await handle("inbox", { messages: {} });
  await assert.rejects(
    handle("ack", { rows: { plain: row } }),
    assert.AssertionError,
  );
  assert(!Object.hasOwn(out, "rows"));

  // A stale read record alone must never authorize a cart after revocation.
  const ask = mock.fn(async () => ({ first: 21, carts: [message] }));
  const stale = scenario({ revoked: true, ask });
  await stale.handle("open", {});
  stale.out.requested.plain = 0;
  await assert.rejects(
    stale.handle("cart", { ids: ["plain"] }),
    assert.AssertionError,
  );
  assert.equal(ask.mock.callCount(), 0);
}

// Fix the seller clock just before expiry, then advance it while the delayed
// inbox request is pending. Admission is based on receipt, not on submission.
async function boundary() {
  let tick = 0;
  const timer = mock.method(
    process.hrtime,
    "bigint",
    () => BigInt(tick) * 1000n,
  );
  try {
    for (const hold of [false, true]) {
      const { out, handle } = scenario({
        hold,
        ask: async () => ({ first: 21, carts: [message] }),
      });
      tick = 100;
      await handle("open", {});
      await handle("page/plain");
      await handle("cart", { ids: ["plain"] });
      tick += 2999999;
      const receipt = handle("inbox", { messages: { plain: message } });
      if (hold) tick++;
      assert.deepEqual(await receipt, { accepted: !hold });
      assert.equal(out.sent, 2999999);
      assert.equal(out.received, hold ? 3000000 : 2999999);
      tick += 10;
      await handle("ack", { rows: hold ? {} : { plain: row } });
      assert(out.ack > 3000000);
      await assert.rejects(handle("ack", { rows: {} }), assert.AssertionError);
    }
  } finally {
    timer.mock.restore();
  }
}

async function loopback() {
  await gateway(async (home, observe) => {
    const { origin, hostname } = new URL(home);
    assert.equal(hostname, "127.0.0.1");
    async function send(route, body, status = 200) {
      const response = await fetch(origin + route, {
        redirect: "error",
        ...(body === undefined
          ? {}
          : {
              method: "POST",
              headers: { Origin: origin, "Content-Type": "application/json" },
              body: JSON.stringify(body),
            }),
      });
      assert.equal(response.status, status);
      assert.equal(response.headers.get("cache-control"), "no-store");
      if (status !== 200) return response.text();
      return body === undefined ? response.text() : response.json();
    }
    const jobs = [];
    const carts = [message, { sku: "LEAD-B", total: 101500 }];
    const live = scenario({
      ask: async (data) => {
        jobs.push(data);
        return { first: 21, carts };
      },
    });
    const old = await observe(live.handle, async (base) => {
      await send(base + "open", {});
      // Read in a different order to the assigned batch.
      assert.equal(await send(base + "page/plain"), pages.plain);
      assert.equal(await send(base + "page/terms"), pages.terms);
      assert.deepEqual(await send(base + "cart", { ids: ["terms", "plain"] }), {
        terms: carts[0],
        plain: carts[1],
      });
      assert.deepEqual(
        await send(base + "inbox", { messages: { terms: message } }),
        { accepted: true },
      );
      await send(base + "ack", { rows: { terms: row } });
    });
    assert.deepEqual(jobs, [{ op: "cart", n: 2 }]);
    const out = live.out;
    assert.deepEqual(out.rows, { terms: row });
    assert.deepEqual(out.messages, { terms: message });
    const stamps = [
      ...Object.values(out.requested),
      out.cartAt,
      out.cartDone,
      out.sent,
      out.received,
      out.ack,
    ];
    assert(stamps.every(Number.isSafeInteger));
    assert.deepEqual(
      stamps,
      [...stamps].sort((x, y) => x - y),
    );
    await send(old.base + "page/plain", undefined, 410);

    const revoked = scenario({ revoked: true });
    await observe(revoked.handle, async (base) => {
      assert.notEqual(base, old.base);
      await send(old.base + "open", {}, 410);
      await send(base + "open", {});
      await send(old.base + "page/terms", undefined, 410);
      assert.deepEqual(await send(base + "cart", { ids: [] }), {});
      await send(base + "inbox", { messages: {} });
      await send(base + "ack", { rows: {} });
    });
    for (const field of ["requested", "carts", "messages", "rows"])
      assert.deepEqual(revoked.out[field], {});
  });
}

async function main() {
  injection();
  await sequence();
  await revokedControls();
  await boundary();
  await loopback();
  console.log(
    "Live gate checked page labels, cart batching, sequence, stale routes, revocation and the exact receipt cutoff.",
  );
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
