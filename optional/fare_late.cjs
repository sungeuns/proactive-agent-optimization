"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { open, setup } = require("./fold.cjs");
const { trial, offer } = require("../tools/fold_demo.cjs");
const { revise } = require("../tools/fare.cjs");
const { select } = require("../tools/rejoin.cjs");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const lines = createInterface({ input: process.stdin });
  const stream = lines[Symbol.asyncIterator]();
  const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
  async function next() {
    const line = await stream.next();
    assert(!line.done);
    return JSON.parse(line.value);
  }
  const browser = await chromium.launch(),
    errors = [];
  try {
    const page = await open(browser, errors);
    send({ ready: browser.version() });
    for (;;) {
      const spec = await next();
      if (!spec) return;
      const { initial, current, items, registeredAt, start, duration } = spec;
      await page.evaluate(setup, { items, start, duration });
      const display = [];
      let response, packet;
      const record = await trial({
        initial,
        current,
        items,
        start,
        registeredAt,
        duration,
        approved: true,
        fold: true,
        publication: "json",
        shipping: true,
        maxShipping: "6000",
        async reviseBefore(snapshot) {
          send({ waiting: Date.now() });
          const { terms } = await next();
          const result = revise(snapshot, terms);
          packet = select(null, offer(initial, result, start, duration, registeredAt));
          return result;
        },
        async read(skus, signal) {
          signal.throwIfAborted();
          assert(!response);
          send({ skus });
          response = next();
          return (await response).rows;
        },
        async deliver(tasks, signal) {
          signal.throwIfAborted();
          display.push(
            ...tasks.map((t) => [t.item, t.price, t.total, t.publishedTotal, t.shipping]),
          );
          await page.evaluate(
            (rows) => window.put(rows),
            tasks.map((t) => [t.item, t.total]),
          );
        },
      });
      await response;
      const screen = await page.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send({ record, screen, display, packet });
    }
  } finally {
    lines.close();
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
