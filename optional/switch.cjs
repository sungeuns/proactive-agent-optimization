"use strict";
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const { setup, open } = require("./fold.cjs");
const { until } = require("../tools/fold_demo.cjs");
const { agent } = require("../tools/switch_agent.cjs");
const server = require("../tools/switch_watch.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin }),
    it = input[Symbol.asyncIterator]();
  const send = (m) => process.stdout.write(JSON.stringify(m) + "\n");
  async function next() {
    const msg = await it.next();
    assert(!msg.done);
    return JSON.parse(msg.value);
  }
  const browser = await chromium.launch(),
    errors = [];
  try {
    const pages = await Promise.all(Array.from({ length: 7 }, () => open(browser, errors)));
    send({ ready: browser.version() });
    for (;;) {
      const spec = await next();
      if (!spec) break;
      const { initial, registered, start, at, end, paths } = spec;
      const service = await server.open({ scope, end, approved: true });
      const publications = [],
        pending = new Map();
      function publish(value, stamp) {
        const entered = Date.now();
        const p = value && entered < end ? service.publish(value, stamp) : null;
        publications.push({
          entered,
          sent: Date.now(),
          step: p?.step ?? null,
          docs: p?.docs ?? null,
        });
      }
      const inbox = (async () => {
        for (;;) {
          const m = await next();
          if (m.end) return;
          if (Object.hasOwn(m, "change")) {
            if (m.terms && m.change) {
              const r = require("../tools/switch_terms.cjs").reconcile({
                initial,
                at: start,
                terms: m.change,
                observedAt: m.readAt,
                approved: true,
              });
              publish(r.snapshot, r.at);
            } else publish(m.change, m.readAt);
            continue;
          }
          const wait = pending.get(m.key);
          assert(wait);
          pending.delete(m.key);
          wait.resolve(m.row);
        }
      })();
      inbox.catch(() => {});
      try {
        await Promise.all(
          pages.map((p) => p.evaluate(setup, { items: ["X38"], start: at, duration: end - at })),
        );
        const observe = async (key, page) => {
          const format = ["now", "mid", "last", "signal"].includes(key)
            ? "price"
            : key === "once"
              ? "html"
              : key === "recover"
                ? "json"
                : key;
          const config = {
            scope,
            format,
            postcode: "63122",
            item: "X38",
            localId: "local-one",
            approved: true,
            price: "11000",
            unitLimit: "9800",
            ceiling: "10000",
            maxShipping: "301",
            maxChecks: 1,
            reserve: 50,
            maxAge: 20000,
            registeredAt: registered,
            until: end + 1000,
          };
          let device = agent(config),
            saved,
            check = null,
            notice = null,
            last = null;
          const connections = [],
            received = [],
            writes = [];
          const signal = new AbortController().signal;
          const consume = async (once) => {
            connections.push(Date.now());
            for await (const text of server.read(service.port, format, signal)) {
              const id = publications.find((p) => p.docs?.[format] === text)?.step;
              assert(id);
              received.push([id, Date.now()]);
              if (key === "signal" && id === 1) continue;
              last = text;
              if (key === "mid" || key === "last")
                await until(key === "mid" ? at + 3000 : end - 700);
              await device
                .handle({
                  text,
                  signal,
                  save(r) {
                    saved = structuredClone(r);
                    writes.push([r.state[0], r.state[5], Date.now()]);
                  },
                  async quote(q, s) {
                    s.throwIfAborted();
                    assert(saved.state[5] && !check && q.postcode === "63122" && q.item === "X38");
                    check = { asked: Date.now(), step: q.step, postcode: q.postcode, item: q.item };
                    const task = Promise.withResolvers();
                    pending.set(key, task);
                    send({ key, postcode: q.postcode, item: q.item });
                    const row = await task.promise;
                    check.returned = Date.now();
                    return { forRequest: q, observedAt: check.asked, postcode: q.postcode, row };
                  },
                  async report(n, s) {
                    s.throwIfAborted();
                    assert(!notice && check);
                    notice = { ...n, reported: Date.now() };
                    await page.evaluate((row) => window.put([row]), [n.item, n.total]);
                  },
                })
                .catch((e) => {
                  if (e.name !== "TimeoutError") throw e;
                });
              if (device.done() || once) break;
            }
          };
          await consume(key === "recover" || key === "once" || format === "price");
          if (key === "recover" && !device.done()) {
            assert(saved);
            await until(at + 4450);
            device = agent(config, saved);
            await consume(false);
          }
          if (!last) {
            assert(key === "signal" && received.length === 1 && !saved);
            return {
              key,
              format,
              connections,
              received,
              writes,
              check,
              notice,
              replayed: false,
              screen: await page.evaluate(() => window.result),
            };
          }
          assert(last && saved);
          const replay = agent(config, saved);
          const reject = () => {
            throw Error("duplicate action");
          };
          await replay.handle({ text: last, signal, save: reject, quote: reject, report: reject });
          return {
            key,
            format,
            connections,
            received,
            writes,
            check,
            notice,
            replayed: true,
            screen: await page.evaluate(() => window.result),
          };
        };
        const results = Promise.all(paths.map((key, i) => observe(key, pages[i])));
        results.catch(() => {});
        await until(at);
        assert.equal(service.count(), paths.length);
        publish(initial, start);
        const screens = await results;
        send({ done: true });
        await inbox;
        assert.equal(pending.size, 0);
        assert.deepEqual(errors, []);
        assert.equal(publications.length, 2);
        send({ publications, screens });
      } finally {
        await service.close();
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
