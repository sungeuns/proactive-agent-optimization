"use strict";
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { setTimeout: wait } = require("node:timers/promises");
const { chromium } = require("playwright");
const { open, setup } = require("./fold.cjs");
const { policy, restart, temporary } = require("../tools/stamp_run.cjs");
const S = require("../tools/stamp.js");
const R = require("../tools/rung.js");
const { recorder, project } = require("../tools/patrol.cjs");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin }),
    it = input[Symbol.asyncIterator]();
  const send = (m) => process.stdout.write(JSON.stringify(m) + "\n");
  async function receive() {
    const m = await it.next();
    assert(!m.done);
    return JSON.parse(m.value);
  }
  const browser = await chromium.launch(),
    errors = [];
  try {
    const pages = await Promise.all(S.methods.map(() => open(browser, errors)));
    send({ ready: browser.version() });
    while (true) {
      const job = await receive();
      if (!job) break;
      const { item, reverse, until, rung } = job;
      const temp = temporary(),
        market = policy("stamp", item, job.sample[0], until).market;
      const group = rung ? R.modes : S.methods;
      const methods = reverse ? [...group].reverse() : group;
      while (pages.length < methods.length) pages.push(await open(browser, errors));
      const dirs = methods.map(() => temp.allocate());
      const config = methods.map((m) =>
        rung
          ? {
              ...policy(R.method(m, 500), item, job.sample[0], until),
              checks: 1,
              budget: job.budget,
            }
          : policy(m, item, job.sample[0], until),
      );
      const samples = [],
        messages = [];
      let state = null;
      function publish(sample) {
        samples.push(sample);
        const raw = sample[2];
        // The WC reader was independently compared with the real cart.
        const rows = raw.items.map(([sku, p, , c]) => {
          if (p === null) return [sku, null, null];
          const rates = raw.zones["63122"];
          return [sku, Number(p), Number(p) >= rates[2] ? 0 : rates[Number(c)]];
        });
        state = S.next(state, { approved: true, market, at: sample[0], until, rows });
        const docs = Object.fromEntries(
          methods.map((m) => [m, rung ? R.pack(state, R.spec(m, 500)) : S.pack(state, m)]),
        );
        messages.push({ built: Date.now(), docs });
        return docs;
      }
      async function run(docs, first, repeat = false) {
        const pending = new Map();
        async function host(index, type, payload) {
          const key = methods[index];
          if (type === "report") {
            assert((rung || !first) && !repeat && Date.now() < until);
            await pages[index].evaluate((n) => window.put([[n.item, n.total]]), payload);
            return true;
          }
          assert(!repeat && !pending.has(key));
          const p = Promise.withResolvers();
          pending.set(key, p);
          send({ key, item });
          return p.promise;
        }
        const start = Date.now();
        const jobs = methods.map((m, i) =>
          restart(dirs[i], config[i], docs[m], first, (t, p) => host(i, t, p)),
        );
        const inbox = (async () => {
          while (true) {
            const reply = await receive();
            if (reply.end) return;
            const q = pending.get(reply.key);
            assert(q);
            pending.delete(reply.key);
            q.resolve(reply.value);
          }
        })();
        const devices = await Promise.all(jobs);
        if (first && job.hold) await Promise.all(pages.map((p) => p.evaluate(() => window.result)));
        send({ done: true });
        await inbox;
        assert(!pending.size);
        return { start, devices };
      }
      try {
        const initial = publish(job.sample);
        const firstStart = Date.now() + 120;
        if (rung) {
          await Promise.all(
            pages.map((p) =>
              p.evaluate(setup, { items: [item], start: firstStart, duration: 2500 }),
            ),
          );
          await wait(Math.max(0, firstStart - Date.now()));
        }
        const first = await run(initial, true);
        const initialView = rung
          ? {
              firstStart,
              firstScreens: await Promise.all(pages.map((p) => p.evaluate(() => window.result))),
            }
          : {};
        const pair = await receive();
        publish(pair[0]);
        const docs = publish(pair[1]);
        const verifier = recorder();
        samples.forEach(verifier.push);
        const totals = project(verifier.finish(), "special");
        assert.deepEqual(
          state[6].map(([, p, f]) => (p === null ? null : [p, f])),
          totals[2],
        );
        const start = until - 2500;
        assert(Date.now() < start - 100);
        await Promise.all(
          pages.map((p) => p.evaluate(setup, { items: [item], start, duration: until - start })),
        );
        await wait(Math.max(0, start - Date.now()));
        const recovered = await run(docs, false);
        const replay = await run(docs, false, true);
        const screens = await Promise.all(pages.map((p) => p.evaluate(() => window.result)));
        assert.deepEqual(errors, []);
        send({ start, messages, methods, first, recovered, replay, screens, ...initialView });
      } finally {
        temp.close();
      }
    }
  } finally {
    await browser.close();
    input.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
