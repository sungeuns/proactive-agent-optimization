"use strict";

// Run the exact serialized Playwright function in new JS contexts. Browser
// layout and WooCommerce are checked separately by the measured runner.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { runPhase } = require("../optional/markup-live-agent.cjs");
const order = [
  "plain",
  "native",
  "rate",
  "text",
  "retry",
  "unit",
  "shipping",
  "terms",
  "lag",
];
const prices = {
  H: [97500, 4000, 0],
  L: [97500, 2500, 0],
  F: [97500, 2500, 2200],
  P: [96000, 4000, 0],
};
const sku = "LEAD-B";
const run = new vm.Script("(" + runPhase.toString() + ")(args)");
const copy = (x) => JSON.parse(JSON.stringify(x));

async function observe(path, step, live = null, options = {}) {
  const [unit, shipping, fee] = prices[path[step]];
  const total = unit + shipping + fee;
  const version = (key) =>
    "a" + { H: "1", L: "2", F: "3", P: "1" }[key].repeat(16);
  const labels = {
    shipping: "v" + (shipping === 4000 ? "1" : "2").repeat(16),
    terms: version(path[step]),
    lag: version(path[Math.max(0, step - 1)]),
    ...options.labels,
  };
  let now = 0,
    frames = 0;
  const cards = [],
    pages = [],
    requests = [],
    calls = {};
  const main = {
    get childElementCount() {
      return cards.length;
    },
    append(card) {
      cards.push(card);
    },
  };
  const document = {
    querySelector: (name) => name === "main" && main,
    visibilityState: "visible",
    createElement: () => ({
      style: {},
      get innerText() {
        return this.textContent;
      },
      checkVisibility: () => true,
      getBoundingClientRect() {
        const top = cards.indexOf(this) * 24;
        return {
          top,
          left: 0,
          right: 480,
          width: 480,
          height: 24,
          bottom: top + 24,
        };
      },
    }),
    elementFromPoint: (_, y) =>
      options.covered ? null : cards[Math.floor(y / 24)],
  };
  async function fetch(url, init) {
    assert.equal(url.origin, "http://127.0.0.1:10000");
    assert.equal(init.credentials, "omit");
    assert.equal(init.redirect, "error");
    assert.equal(init.cache, "no-store");
    assert(url.pathname.startsWith("/fixture/"));
    const route = url.pathname.slice("/fixture/".length);
    if (route.startsWith("page/")) {
      assert.equal(init.body, undefined);
      assert.equal(init.method, undefined);
      const id = route.slice(5);
      pages.push(id);
      return { ok: true, text: () => id };
    }
    assert.equal(init.method, "POST");
    assert.equal(init.headers["Content-Type"], "application/json");
    calls[route] = JSON.parse(init.body);
    requests.push(route);
    const reply = (value) => ({ ok: true, json: () => value });
    if (route === "cart") {
      now = options.afterCart ?? 1;
      return reply(
        Object.fromEntries(
          calls.cart.ids.map((id) => [
            id,
            { sku, unit, shipping, fee, total, ...options.invalidCart },
          ]),
        ),
      );
    }
    if (route === "inbox") {
      now = options.afterReceipt ?? 2;
      return reply({ accepted: options.accepted ?? true });
    }
    return reply({});
  }
  const args = {
    base: "/fixture/",
    step,
    order,
    revoked: !!options.revoked,
    limit: 100000,
    end: 3000000,
    ...options.args,
  };
  const outcome = await run.runInNewContext({
    args,
    URL,
    location: new URL("http://127.0.0.1:10000/"),
    localStorage: {
      getItem: (key) => (key === "live" ? live : null),
      setItem(key, v) {
        assert.equal(key, "live");
        live = v;
      },
    },
    window: {
      readListing(id, requested) {
        assert.equal(requested, sku);
        return {
          unit,
          shipping: ["rate", "text"].includes(id) ? shipping : null,
        };
      },
    },
    DOMParser: class {
      parseFromString(id) {
        return {
          querySelectorAll: (selector) => {
            if (selector === "[data-packing]")
              return options.packing && ["rate", "text"].includes(id)
                ? [
                    {
                      getAttribute: () => "KR",
                      textContent:
                        options.override ??
                        (fee ? "포장비 2,200원" : "포장비 0원"),
                    },
                  ]
                : [];
            return labels[id] ? [{ getAttribute: () => labels[id] }] : [];
          },
        };
      }
    },
    document,
    fetch,
    innerWidth: 480,
    innerHeight: 640,
    performance: { now: () => now },
    requestAnimationFrame: (fn) => {
      frames++;
      now += 16;
      fn();
    },
  });
  assert.deepEqual(requests, ["open", "cart", "inbox", "ack"]);
  const { state, seen } = copy(outcome);
  assert.deepEqual(state, JSON.parse(live));
  assert.deepEqual(Object.keys(seen), pages);
  const rows = calls.ack.rows;
  assert.equal(Object.keys(rows).length, cards.length);
  assert.equal(frames, cards.length ? 2 : 0);
  for (const [id, row] of Object.entries(rows)) {
    assert.deepEqual(row, { text: sku + " " + total, visible: true });
    assert(state[id].done);
  }
  return {
    live,
    state,
    pages,
    checks: calls.cart.ids,
    sent: Object.keys(calls.inbox.messages),
    shown: Object.keys(rows),
  };
}

async function main() {
  for (const path of ["FFL", "HFL"]) {
    const args = { packing: true };
    const enrollment = await observe(path, 0, null, args);
    const first = await observe(path, 1, enrollment.live, args);
    const last = await observe(path, 2, first.live, args);
    for (const id of ["rate", "text"]) {
      assert(!first.checks.includes(id));
      assert(last.shown.includes(id));
    }
  }
  await assert.rejects(
    observe("HFL", 0, null, { packing: true, override: "포장비 2,20원" }),
    /Invalid packing/,
  );
  for (const [path, expected] of [
    ["HHL", ["rate", "text", "retry", "shipping", "terms"]],
    ["HLL", ["lag"]],
    ["HFL", ["retry", "terms", "lag"]],
    ["FFL", ["retry", "terms"]],
    ["HHP", ["rate", "text", "retry", "unit", "shipping", "terms", "lag"]],
    ["HHH", []],
  ]) {
    const registration = await observe(path, 0);
    assert.deepEqual(registration.checks, order);
    assert.deepEqual(registration.sent, []);
    const first = await observe(path, 1, registration.live);
    const next = await observe(path, 2, first.live);
    assert.deepEqual(next.shown, expected, path);
    assert.deepEqual(next.sent, expected);
    assert.deepEqual(
      next.pages,
      order.filter((id) => !first.shown.includes(id)),
    );
    if (path === "HHL") {
      assert.deepEqual(first.checks, ["plain", "native", "retry", "unit"]);
      assert.deepEqual(next.state.unit.failed, [97500, null]);
      assert.equal(next.state.retry.spent, 2);
      const stop = await observe(path, 2, first.live, { revoked: true });
      assert.deepEqual(
        [stop.pages, stop.checks, stop.sent, stop.shown],
        [[], [], [], []],
      );
      for (const id of order)
        assert.deepEqual(stop.state[id], { ...first.state[id], revoked: true });
    }
  }
  const { live } = await observe("HL", 0);
  for (const scenario of [
    { afterCart: 3000 },
    { afterReceipt: 3000 },
    { accepted: false },
  ]) {
    const expired = await observe("HL", 1, live, scenario);
    assert.equal(expired.sent.length, scenario.afterCart ? 0 : 8);
    assert.deepEqual(expired.shown, []);
    assert.equal(expired.state.plain.done, false);
  }
  const close = await observe("HLL", 1, live, { afterReceipt: 2999 });
  assert.equal(close.shown.length, 8);
  assert.deepEqual((await observe("HLL", 2, close.live)).pages, ["lag"]);
  await assert.rejects(observe("HL", 1), /Missing enrollment/);
  await assert.rejects(
    observe("HL", 1, live, { args: { base: "http://127.0.0.1:9999/" } }),
    /Unexpected origin/,
  );
  await assert.rejects(
    observe("HL", 1, live, { labels: { shipping: undefined } }),
    /Invalid listing/,
  );
  await assert.rejects(
    observe("HL", 1, live, { covered: true }),
    /Display verification/,
  );
  for (const invalidCart of [
    { sku: "LEAD-X" },
    { unit: 1 },
    { total: 100 },
    { shipping: -2 },
  ]) {
    await assert.rejects(
      observe("HL", 1, live, { invalidCart }),
      /Invalid cart/,
    );
  }
  console.log(
    "Live browser agent checked across restart, fees, stale labels, revoked consent, expiry and invalid replies.",
  );
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
