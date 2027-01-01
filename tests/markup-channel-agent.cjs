"use strict";

// Run the exact serialized Playwright function in new JS contexts. Browser
// layout and WooCommerce are checked separately by the measured runner.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { runPhase } = require("../optional/markup-channel-agent.cjs");
const order = ["css", "line", "markdown", "text"].flatMap((reader) =>
  ["A", "B", "C"].map((arm) => reader + arm),
);
const prices = {
  H: [97500, 4000, 0],
  L: [97500, 2500, 0],
  F: [97500, 2500, 2200],
};
const sku = "LEAD-B";
const run = new vm.Script("(" + runPhase.toString() + ")(args)");
const copy = (x) => JSON.parse(JSON.stringify(x));

async function observe(path, step, live = null, options = {}) {
  const [unit, shipping, fee] = prices[path[step]];
  const total = unit + shipping + fee;
  const sentence =
    sku +
    " 국내 비회원 단품 가격 " +
    unit.toLocaleString("en-US") +
    "원 배송비 " +
    shipping.toLocaleString("en-US") +
    "원";
  const paragraphs = options.rows ?? [sentence];
  const raw = (id) => id.startsWith("css") || id.startsWith("line");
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
      const extraction =
        options.extract ??
        [
          "LEAD-X 국내 비회원 단품 가격 2원 배송비 0원",
          "LEAD-B \u00a0 97,500₩",
          id.startsWith("markdown") ? "- **" + sentence + "**" : sentence,
        ].join("\r\n");
      return { ok: true, text: () => (raw(id) ? id : extraction) };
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
      getItem: (key) => (key === "channel" ? live : null),
      setItem(key, v) {
        assert.equal(key, "channel");
        live = v;
      },
    },
    window: {
      readListing(id, requested) {
        assert.equal(requested, sku);
        assert(raw(id));
        return {
          unit,
          shipping: id.endsWith(options.rateArm ?? "C")
            ? (options.rate ?? shipping)
            : null,
        };
      },
    },
    DOMParser: class {
      parseFromString(id, type) {
        assert.equal(type, "text/html");
        assert(raw(id));
        return {
          querySelectorAll: (selector) => {
            if (selector === "main p.ow-quote" && options.renamed) return [];
            assert(["main p.ow-quote", "main p"].includes(selector));
            return paragraphs.map((textContent) => ({ textContent }));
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
    seen,
    live,
    state,
    pages,
    checks: calls.cart.ids,
    sent: Object.keys(calls.inbox.messages),
    shown: Object.keys(rows),
  };
}

async function main() {
  const h = sku + " 국내 비회원 단품 가격 97,500원 배송비 4,000원";
  const unknown = { source: "unknown", unit: null, shipping: null };
  const conflict = { ...unknown, source: "conflict" };
  for (const renamed of [false, true]) {
    const launch = await observe("HHL", 0, null, { renamed });
    assert.deepEqual(launch.checks, order);
    assert.deepEqual(launch.sent, []);
    for (const id of order) {
      assert.deepEqual(launch.state[id], {
        spent: 0,
        done: false,
        revoked: false,
      });
      let source = id.startsWith("css") ? "css" : "line";
      if (renamed && source === "css")
        source = id === "cssC" ? "ld" : "unknown";
      assert.deepEqual(
        launch.seen[id],
        source === "unknown"
          ? unknown
          : { source, unit: 97500, shipping: 4000 },
      );
    }
    const first = await observe("HHL", 1, launch.live, { renamed });
    assert.deepEqual(first.checks, renamed ? ["cssA", "cssB"] : []);
    assert.deepEqual(first.sent, []);
    const reverse = [...order].reverse();
    const late = await observe("HHL", 2, first.live, {
      renamed,
      args: { order: reverse },
    });
    assert.deepEqual(late.pages, reverse);
    const eligible = reverse.filter((id) => !first.checks.includes(id));
    assert.deepEqual(late.checks, eligible);
    assert.deepEqual(late.sent, eligible);
    assert.deepEqual(late.shown, eligible);
    const brief = await observe("HLH", 1, launch.live, { renamed });
    assert.deepEqual(brief.shown, order);
    const terminal = await observe("HLH", 2, brief.live, { renamed });
    assert.deepEqual(terminal.pages, order);
    assert.deepEqual(terminal.checks, []);
    assert.deepEqual(terminal.sent, []);
    assert.deepEqual(terminal.state, brief.state);
    const stopped = await observe("HHL", 2, first.live, {
      renamed,
      revoked: true,
    });
    assert.deepEqual(
      [stopped.pages, stopped.checks, stopped.sent, stopped.shown],
      [[], [], [], []],
    );
    for (const id of order)
      assert.deepEqual(stopped.state[id], {
        ...first.state[id],
        revoked: true,
      });
    const stale = await observe("HHL", 2, first.live, { renamed, rate: 4000 });
    assert.deepEqual(
      stale.seen.cssC,
      renamed ? { source: "ld", unit: 97500, shipping: 4000 } : conflict,
    );
    assert.deepEqual(stale.seen.lineC, conflict);
    assert.equal(stale.shown.includes("cssC"), !renamed);
    assert(stale.shown.includes("lineC"));
    assert.deepEqual(
      (await observe("HHH", 2, first.live, { renamed })).sent,
      [],
    );
  }
  // The client must follow the bytes even if the experiment's labels are permuted.
  const moved = await observe("H", 0, null, { renamed: true, rateArm: "A" });
  assert.equal(moved.seen.cssA.source, "ld");
  assert.deepEqual(moved.seen.cssC, unknown);
  const missing = await observe("H", 0, null, {
    extract: '97,500₩\n{"shippingRate":4000}\n' + h.replace(sku, "LEAD-X"),
  });
  const blind = order.slice(6);
  for (const id of blind) assert.deepEqual(missing.seen[id], unknown);
  const attempt = await observe("HHL", 1, missing.live, { extract: "" });
  assert.deepEqual(attempt.checks, blind);
  const exhausted = await observe("HHL", 2, attempt.live);
  assert.deepEqual(exhausted.shown, order.slice(0, 6));
  for (const rows of [
    [h, h],
    [h.replace("4,000", "4,00")],
    [h.replace("97,500", "097,500")],
    [h + " / 1,000원"],
  ]) {
    const bad = await observe("H", 0, null, { rows, extract: rows.join("\n") });
    for (const id of order) assert.deepEqual(bad.seen[id], conflict);
  }
  const extra = await observe("H", 0, null, {
    rows: [h.replace("97,500", "95,000")],
    extract: "_ " + h.replace("가격 ", "가격 \u00a0 ") + " _",
  });
  assert.deepEqual(extra.seen.lineA, conflict);
  assert.deepEqual(extra.seen.textA, {
    source: "line",
    unit: 97500,
    shipping: 4000,
  });
  const { live } = await observe("HL", 0);
  const fee = await observe("HF", 1, live);
  assert.deepEqual(fee.checks, order);
  assert.deepEqual(fee.shown, []);
  for (const scenario of [
    { afterCart: 3000 },
    { afterReceipt: 3000 },
    { accepted: false },
  ]) {
    const expired = await observe("HL", 1, live, scenario);
    assert.deepEqual(expired.sent, scenario.afterCart ? [] : order);
    assert.deepEqual(expired.shown, []);
    assert.deepEqual(expired.state.cssA, {
      spent: 1,
      done: false,
      revoked: false,
    });
  }
  await assert.rejects(observe("HL", 1), /Missing enrollment/);
  for (const override of [
    { done: true },
    { spent: 1 },
    { revoked: true },
    { spent: 0, hidden: 1 },
  ]) {
    const corrupted = JSON.parse(live);
    Object.assign(corrupted.lineA, override);
    await assert.rejects(
      observe("HL", 1, JSON.stringify(corrupted)),
      /Invalid saved watch/,
    );
  }
  await assert.rejects(
    observe("HL", 1, live, { args: { order: [...order.slice(1), order[1]] } }),
    /Invalid phase/,
  );
  await assert.rejects(
    observe("HL", 1, live, { args: { base: "http://127.0.0.1:9999/" } }),
    /Unexpected origin/,
  );
  await assert.rejects(
    observe("HL", 1, live, { covered: true }),
    /Display verification/,
  );
  for (const invalidCart of [
    { sku: "LEAD-X" },
    { unit: 1, total: 2501 },
    { total: 100 },
    { shipping: -2 },
  ]) {
    await assert.rejects(
      observe("HL", 1, live, { invalidCart }),
      /Invalid cart/,
    );
  }
  console.log(
    "Verified 12 browser lanes across restarts, extraction loss, conflicts, one confirmation, revocation, expiry and visible delivery.",
  );
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
