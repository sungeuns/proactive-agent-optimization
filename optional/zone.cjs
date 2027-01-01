"use strict";
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { open, setup } = require("./fold.cjs");
const { until } = require("../tools/fold_demo.cjs");
const { publish } = require("../tools/zone.cjs");
const { scope, order, ways, serve, receive } = require("../tools/zone_demo.cjs");
const { gzipSync } = require("node:zlib");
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
    const pages = await Promise.all(Array.from({ length: 12 }, () => open(browser, errors)));
    send({ ready: browser.version() });
    for (;;) {
      const spec = await next();
      if (!spec) break;
      const { initial, live, at, end, registeredAt, paths } = spec;
      const docs = publish({ scope, initial, live, at, end, approved: true, step: 1 });
      assert.deepEqual(
        await pages[0].evaluate(
          (entries) =>
            entries.map(([name, html]) => {
              const doc = new DOMParser().parseFromString(html, "text/html");
              return [
                name,
                Array.from(doc.querySelector("pre").childNodes, (v) =>
                  v.nodeName === "BR" ? "\n" : v.textContent,
                ).join(""),
              ];
            }),
          Object.entries(docs).filter(([k]) => k !== "json"),
        ),
        Object.entries(docs)
          .filter(([k]) => k !== "json")
          .map(([k, v]) => [k, v.slice(5, -6).split("<br>").join("\n")]),
      );
      const reader = await serve(docs, at, end, true);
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
          paths.map(async ([postcode, id], i) => {
            const key = postcode + "-" + id,
              page = pages[i];
            const r = await receive({
              id,
              postcode,
              registeredAt,
              at,
              end,
              reader,
              read(items, dest, signal) {
                signal.throwIfAborted();
                assert(postcode === dest && !pending.has(key));
                const task = Promise.withResolvers();
                pending.set(key, task);
                send({ key, items, postcode });
                return task.promise;
              },
              async show(n, signal) {
                signal.throwIfAborted();
                await page.evaluate((row) => window.put([row]), [n.item, n.total]);
              },
            });
            return { ...r, screen: await page.evaluate(() => window.result) };
          }),
        );
        send({ done: true });
        await listen;
        assert.equal(pending.size, 0);
        assert.deepEqual(errors, []);
        const sizes = Object.fromEntries(
          Object.entries(docs).map(([id, v]) => [id, [v.length, gzipSync(v).length]]),
        );
        send({ screens, docs, sizes, paths: reader.paths });
      } finally {
        await reader.close();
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
