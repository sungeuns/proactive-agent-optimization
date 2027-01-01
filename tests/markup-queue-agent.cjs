"use strict";
// No network, browser, store or wall-clock races. Each asynchronous boundary
// is driven explicitly before the next assertion.
const assert = require("node:assert/strict");
const { setImmediate: flush } = require("node:timers/promises");
const queue = require("../optional/markup-queue-browser.cjs");
const inbox = require("../optional/markup-receipt-browser.cjs");
const { wake } = require("../optional/markup-flight-agent.cjs");
const { enrollment } = require("../optional/markup-flight-browser.cjs");
const end = 3000000;
const ids = Array.from({ length: 24 }, (_, i) => 23 - i);
const four = ids.slice(0, 4);
const cart = {
  sku: "LEAD-B",
  unit: 97500,
  shipping: 2500,
  fee: 0,
  total: 100000,
};
const carts = Array(4).fill(cart);
const key = ({ kind, mode }) => kind + "/" + mode;

function deferred() {
  let resolve, reject;
  const promise = new Promise((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  return { promise, resolve, reject };
}

for (const [lab, n, controls] of [
  [queue, 16, ["reprice", "revoke"]],
  [inbox, 12, ["revoke"]],
]) {
  const first = lab.schedule("first"),
    repeat = lab.schedule("repeat");
  assert.equal(first.length, n + controls.length);
  assert.equal(new Set(first.map(key)).size, first.length);
  assert.deepEqual(
    first.slice(0, n).map(key).reverse(),
    repeat.slice(0, n).map(key),
  );
  for (const list of [first, repeat]) {
    assert.deepEqual(
      list.slice(n).map((r) => r.kind),
      controls,
    );
    list.forEach((r, i) => {
      assert.equal(r.trial, i);
      if (lab === queue)
        assert.equal(
          r.delay,
          r.kind === "revoke" || r.kind.startsWith("slow") ? 250 : 0,
        );
    });
  }
  assert.throws(() => lab.schedule("unknown"));
}
for (let i = 0; i < 24; i++) {
  assert.equal(inbox.latency("first", i), i === 0 ? 3200 : 50);
  assert.equal(inbox.latency("last", i), i === 23 ? 3200 : 50);
  assert.equal(inbox.latency("fast", i), 50);
  for (const kind of ["uniform", "revoke"])
    assert.equal(inbox.latency(kind, i), 500);
}

// Use the actual price and consent decisions. Replace only the page surface.
function page() {
  let state = JSON.stringify(enrollment("rush"));
  global.localStorage = {
    getItem: () => state,
    setItem: (_, v) => {
      state = v;
    },
  };
  global.document = { querySelector: () => ({ replaceChildren() {} }) };
  global.window = {};
  wake("trial");
  assert.equal(window.watch.choose(Array(24).fill(cart)).length, 24);
  window.watch.show = (items) =>
    items
      .filter((m) => JSON.parse(state)[m.id].allowed)
      .map(({ id, sku, total }) => ({
        id,
        text: sku + " " + total,
        visible: true,
      }));
  return { evaluate: async (fn, input) => fn(input) };
}
function clock(...values) {
  return () => {
    assert(values.length > 0);
    return values.shift();
  };
}
async function gates() {
  for (const [stamps, stop] of [
    [[end], "send"],
    [[1, 1, end], "insert"],
    [[1, 1, 2, end], "ack"],
    [[1, 1, 2, 3, end], null],
  ]) {
    const group = { checks: four };
    await queue.deliver(
      page(),
      { kind: "price", delay: 0 },
      group,
      carts,
      clock(...stamps),
    );
    if (stop) {
      assert.equal(group[stop], null);
      assert.deepEqual(group.screens, []);
    } else {
      assert.equal(group.ack, end);
      assert.equal(group.screens.length, 4);
    }
  }
  const stale = { checks: four };
  await queue.deliver(
    page(),
    { kind: "reprice", delay: 0 },
    stale,
    carts.map((c) => ({ ...c, shipping: 4000, total: 101500 })),
    clock(10),
  );
  assert.equal(stale.send, null);
  const group = { checks: four };
  let us = 50;
  await queue.deliver(
    page(),
    { kind: "revoke", delay: 250 },
    group,
    carts,
    () => us,
    async (ms) => {
      us += ms * 1000;
    },
  );
  assert.equal(group.revokedAt, 50);
  assert.equal(group.receipt, 250050);
  assert.deepEqual(
    group.screens.map((r) => r.id),
    four.slice(1),
  );
}

async function pipeline(mode, fail) {
  const row = { mode, checks: ids };
  const blocked = deferred();
  let loads = 0,
    active = 0,
    showing = 0,
    finished = false,
    now = 0;
  const shown = [];
  const task = queue
    .pipeline(
      row,
      () => ++now,
      async (command) => {
        assert.deepEqual(command, {
          op: mode.startsWith("shared") ? "shared" : "cart",
          n: 4,
        });
        assert.equal(++active, 1);
        loads++;
        await Promise.resolve();
        active--;
        if (fail === "load" && loads === 2) throw Error("load");
        return { carts };
      },
      async (g) => {
        assert.equal(++showing, 1);
        shown.push(...g.checks);
        await blocked.promise;
        showing--;
        if (fail === "publish") throw Error("publish");
      },
    )
    .finally(() => {
      finished = true;
    });
  // The first display stays pending long enough for every possible load.
  await flush();
  assert.equal(loads, fail === "load" ? 2 : mode.endsWith("Overlap") ? 6 : 1);
  assert.deepEqual(shown, four);
  assert.equal(finished, false);
  blocked.resolve();
  if (fail) {
    await assert.rejects(task, new RegExp(fail));
    assert.deepEqual(shown, four);
    assert.equal(row.done, undefined);
  } else {
    await task;
    assert.deepEqual(shown, ids);
    assert.equal(row.carts.length, 24);
    assert(row.done > row.groups.at(-1).finish);
  }
  assert.equal(active + showing, 0);
}

async function routes(mode, fail) {
  const replies = four.map(() => deferred()),
    seen = [];
  let done = false;
  const task = inbox
    .routeGroup(
      mode,
      four,
      (_, i) => replies[i].promise,
      async (people, messages) => {
        assert.deepEqual(people, messages);
        seen.push(people);
      },
    )
    .finally(() => {
      done = true;
    });
  const checked = fail ? assert.rejects(task, /inbox error/) : task;
  if (fail) replies[1].reject(Error("inbox error"));
  else replies[1].resolve(four[1]);
  await flush();
  assert.equal(done, false);
  assert.deepEqual(seen, !fail && mode === "each" ? [[four[1]]] : []);
  for (const i of [2, 3, 0]) replies[i].resolve(four[i]);
  await checked;
  assert.deepEqual(
    seen,
    mode === "each"
      ? (fail ? [2, 3, 0] : [1, 2, 3, 0]).map((i) => [four[i]])
      : fail
        ? []
        : [four],
  );
}

async function display() {
  const people = () =>
    four.map((id) => ({
      id,
      receipt: 10,
      insert: null,
      ack: null,
      revokedAt: null,
      screen: null,
    }));
  const batch = people(),
    p = page();
  const messages = four.map((id) => ({ id, sku: cart.sku, total: cart.total }));
  batch[0].receipt = end;
  await inbox.display(p, batch, messages, clock());
  assert(batch.every((r) => r.insert === null));
  batch[0].receipt = 10;
  await inbox.display(p, batch, messages, clock(end));
  assert(batch.every((r) => r.insert === end && r.ack === null));
  const live = people();
  live[0].revokedAt = 5;
  window.watch.withdraw([live[0].id]);
  await inbox.display(p, live, messages, clock(end - 1, end));
  assert(live.every((r) => r.ack === end));
  assert.equal(live[0].screen, null);
  assert.deepEqual(
    live.slice(1).map((r) => r.screen.id),
    four.slice(1),
  );
}

(async () => {
  await gates();
  for (const mode of ["file", "fileOverlap", "shared", "sharedOverlap"])
    await pipeline(mode);
  for (const failure of ["load", "publish"])
    await pipeline("sharedOverlap", failure);
  for (const mode of ["wait", "groups", "each"]) {
    await routes(mode, false);
    await routes(mode, true);
  }
  await display();
  console.log(
    "Verified four-cart limits, serial displays, receipt isolation, failure draining and exact deadlines.",
  );
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
