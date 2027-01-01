"use strict";
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const { open, setup } = require("./fold.cjs");
const { until } = require("../tools/fold_demo.cjs");
const { scope, order, config, serve } = require("../tools/zone_demo.cjs");
const { publish } = require("../tools/zone.cjs");
const { agent } = require("../tools/zone_agent.cjs");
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
    const pages = await Promise.all(Array.from({ length: 5 }, () => open(browser, errors)));
    send({ ready: browser.version() });
    for (;;) {
      const spec = await next();
      if (!spec) break;
      const { initial, live, at, end, registeredAt, paths } = spec;
      const docs = publish({ scope, initial, live, at, end, approved: true, step: 1 });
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
          paths.map(async (id, i) => {
            const page = pages[i],
              postcode = "63122";
            const base = config(
              id === "all" ? "all" : id.startsWith("area") ? "json" : "prefer",
              postcode,
              registeredAt,
              end,
            );
            if (id === "areaTwo" || id === "priceTwo")
              Object.assign(base, { strategy: "pair", allowOutsideEstimate: true, maxChecks: 2 });
            const text = await reader.get(base.format);
            const received = Date.now(),
              checks = [],
              records = [];
            let display = null;
            async function pass(policy) {
              let saved;
              const args = {
                text,
                signal: new AbortController().signal,
                save(record) {
                  assert(!saved);
                  saved = structuredClone(record);
                  records.push([Date.now(), saved.state]);
                },
                async quote(req, signal) {
                  assert(saved && req.postcode === postcode && saved.state[3] === req.items.length);
                  signal.throwIfAborted();
                  const key = id + "-" + checks.length;
                  const deferred = Promise.withResolvers();
                  pending.set(key, deferred);
                  const row = { at: Date.now(), items: req.items };
                  checks.push(row);
                  send({ key, items: req.items });
                  const rows = await deferred.promise;
                  row.finished = Date.now();
                  return { forRequest: req, postcode, rows, observedAt: row.at };
                },
                async report(n, signal) {
                  signal.throwIfAborted();
                  assert(!display);
                  display = { at: Date.now(), ...n };
                  await page.evaluate((row) => window.put([row]), [n.item, n.total]);
                },
              };
              await agent(policy).handle(args);
              if (saved) await agent(policy, saved).handle(args);
            }
            await pass(base);
            if (id === "serial" && !display && checks.length === 1 && Date.now() + 50 < end) {
              const tried = checks[0].items[0];
              await pass({
                ...base,
                strategy: "cheap",
                items: base.items.filter(([s]) => s !== tried),
                localId: "my-other",
              });
            }
            return {
              id,
              received,
              checks,
              display,
              records,
              screen: await page.evaluate(() => window.result),
            };
          }),
        );
        send({ done: true });
        await listen;
        assert.equal(pending.size, 0);
        assert.deepEqual(errors, []);
        send({ screens, docs, paths: reader.paths });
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
