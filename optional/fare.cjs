"use strict";
// Four isolated agent subscriptions, same publication instant and cart policy.
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const { open, setup } = require("./fold.cjs");
const { trial, offer, until } = require("../tools/fold_demo.cjs");
const { revise } = require("../tools/fare.cjs");
const { select } = require("../tools/rejoin.cjs");
const { encode } = require("../tools/fold.cjs");

async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin });
  const messages = input[Symbol.asyncIterator]();
  const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
  async function get() {
    const n = await messages.next();
    assert(!n.done);
    return JSON.parse(n.value);
  }
  const browser = await chromium.launch(),
    errors = [];
  try {
    const pages = await Promise.all([0, 1, 2, 3].map(() => open(browser, errors)));
    send({ ready: browser.version() });
    while (true) {
      const spec = await get();
      if (spec === null) return;
      const { initial, current, terms, full, items, start, registeredAt, paths, publication } =
        spec;
      const duration = 2000;
      const recent = revise(current, terms);
      assert.deepEqual(recent, full);
      const packets = [current, recent].map((x) => {
        const raw = select(null, offer(initial, x, start, duration, registeredAt));
        return publication === "json" ? raw : encode(raw, publication);
      });
      await Promise.all(pages.map((p) => p.evaluate(setup, { items, start, duration })));
      assert(start - Date.now() > 180);
      const pending = new Map();
      const receive = (async () => {
        while (true) {
          const msg = await get();
          if (msg.end) break;
          const request = pending.get(msg.id);
          assert(request);
          request.resolve(msg.rows);
          pending.delete(msg.id);
        }
      })();
      receive.catch(() => {});
      const results = await Promise.all(
        paths.map(async (id, i) => {
          const seller = id === "seller" || id === "both",
            device = id === "device" || id === "both";
          const page = pages[i],
            display = [];
          const row = await trial({
            approved: true,
            initial,
            current: seller ? recent : current,
            items,
            start,
            duration,
            registeredAt,
            publication,
            fold: true,
            shipping: true,
            maxShipping: device ? "6000" : undefined,
            async read(skus, signal) {
              signal.throwIfAborted();
              const request = Promise.withResolvers();
              assert(!pending.has(id));
              pending.set(id, request);
              send({ id, skus });
              return request.promise;
            },
            async deliver(tasks, signal) {
              signal.throwIfAborted();
              assert(Object.isFrozen(tasks));
              for (const task of tasks) {
                assert(Object.isFrozen(task) && task.before === start + duration);
                if (device)
                  assert(
                    typeof task.publishedTotal === "string" && typeof task.shipping === "string",
                  );
                display.push([
                  task.item,
                  task.price,
                  task.total,
                  task.publishedTotal ?? null,
                  task.shipping ?? null,
                ]);
              }
              await page.evaluate(
                (rows) => window.put(rows),
                tasks.map((t) => [t.item, t.total]),
              );
            },
          });
          const screen = await page.evaluate(() => window.result);
          assert.equal(row.bytes, packets[Number(seller)].length);
          return { id, ...row, display, screen };
        }),
      );
      await until(start + duration);
      send({ done: true });
      await receive;
      assert.equal(pending.size, 0);
      assert.deepEqual(errors, []);
      send({ record: { packets, results } });
    }
  } finally {
    input.close();
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
