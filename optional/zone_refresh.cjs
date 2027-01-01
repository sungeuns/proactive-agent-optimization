"use strict";
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { open, setup } = require("./fold.cjs");
const { until } = require("../tools/fold_demo.cjs");
const { order, serve, receive } = require("../tools/zone_demo.cjs");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin }),
    stream = input[Symbol.asyncIterator]();
  const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
  const next = async () => {
    const line = await stream.next();
    assert(!line.done);
    return JSON.parse(line.value);
  };
  const browser = await chromium.launch(),
    errors = [];
  try {
    const pages = await Promise.all(Array.from({ length: 4 }, () => open(browser, errors)));
    send({ ready: browser.version() });
    for (;;) {
      const spec = await next();
      if (!spec) break;
      const { publications, at, end, registeredAt, paths } = spec;
      const readers = {};
      for (const [k, v] of Object.entries(publications))
        readers[k] = await serve(v.docs, at, end, true);
      const pending = new Map();
      try {
        await Promise.all(
          pages.map((p) => p.evaluate(setup, { items: order, start: at, duration: end - at })),
        );
        assert(Date.now() + 100 < at);
        const listen = (async () => {
          for (;;) {
            const m = await next();
            if (m.end) break;
            const deferred = pending.get(m.key);
            assert(deferred);
            pending.delete(m.key);
            deferred.resolve(m.rows);
          }
        })();
        listen.catch(() => {});
        await until(at);
        const screens = await Promise.all(
          paths.map(async ([when, id], i) => {
            const key = when + "-" + id,
              page = pages[i];
            const r = await receive({
              id,
              postcode: "63122",
              registeredAt,
              at,
              end,
              reader: readers[when],
              read(items, dest, signal) {
                signal.throwIfAborted();
                assert(dest === "63122" && !pending.has(key));
                const task = Promise.withResolvers();
                pending.set(key, task);
                send({ key, items });
                return task.promise;
              },
              async show(n, signal) {
                signal.throwIfAborted();
                await page.evaluate((row) => window.put([row]), [n.item, n.total]);
              },
            });
            return { ...r, when, screen: await page.evaluate(() => window.result) };
          }),
        );
        send({ done: true });
        await listen;
        assert.equal(pending.size, 0);
        assert.deepEqual(errors, []);
        for (const s of Object.values(readers))
          assert.deepEqual(s.paths.sort(), ["/html", "/json"]);
        send({ screens });
      } finally {
        for (const s of Object.values(readers)) await s.close();
      }
    }
  } finally {
    input.close();
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
