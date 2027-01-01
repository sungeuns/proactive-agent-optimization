"use strict";
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setup } = require("./fold.cjs");
const { publish, enroll } = require("../tools/gauge_caps.cjs");
const R = require("../tools/rung.js"),
  S = require("../tools/stamp.js");
const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
async function main() {
  assert.equal(process.argv[2], "--lab");
  const rl = createInterface({ input: process.stdin }),
    it = rl[Symbol.asyncIterator]();
  const read = async () => JSON.parse((await it.next()).value);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 2048, height: 1600 },
    });
    const errors = [];
    page.on("request", () => errors.push("request"));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'"><title>예산별 확인</title><style>body{font:12px/16px monospace}main{display:grid;grid-template-columns:repeat(15,minmax(0,1fr));gap:4px}article{padding:3px;background:#f1f3f6}strong{display:block;font:17px/24px system-ui;min-height:25px}</style><main></main></html>`,
    );
    send({ ready: { node: process.version, chromium: browser.version() } });
    const { duration, keys, store } = await read();
    const p = {
      scope: [store, "sale", "region"],
      caps: [9999, 10000, 10001],
      approved: true,
      allowInference: true,
    };
    const current = {},
      watch = {},
      labels = [],
      arms = [];
    const from = Date.now(),
      until = from + 600000;
    const opts = [R.spec("totalJSON", 500), R.spec("pairedJSON", 500)];
    for (const budget of p.caps)
      for (const type of ["rounded", "paired", "bands"]) {
        const name = type + budget;
        arms.push(name);
        keys.forEach((sku, i) => {
          if (9700 + i + 301 <= budget) return;
          const id = name + "." + sku;
          const grant = { ...p, from, until, budget, item: sku, id };
          current[id] = grant;
          watch[id] = enroll(grant);
          labels.push(id);
        });
      }
    send({ registered: labels.length });
    let rev = 0,
      state = null;
    const spent = new Set();
    for (;;) {
      const next = await read();
      if (!next) break;
      const at = Date.now();
      rev++;
      const totals = keys.map((k) => [k, next[k][2]]);
      state = S.next(state, {
        market: [store, "sale", "KRW", "region"],
        at,
        until,
        approved: true,
        rows: keys.map((k, i) => [k, 9700 + i, next[k][0] + next[k][1]]),
      });
      const docs = opts.map((opt) => R.pack(state, opt));
      const text = publish(p, { rev, at, end: at + duration, rows: totals });
      const start = Date.now();
      await page.evaluate(setup, { items: labels, start, duration });
      const layout = await page.evaluate(() => {
        const cards = Array.from(document.querySelectorAll("article"));
        const outside = cards.filter((el) => {
          const r = el.getBoundingClientRect();
          return r.left < 0 || r.top < 0 || r.right > innerWidth ||
            r.bottom > innerHeight || el.scrollWidth > el.clientWidth;
        });
        return { width: innerWidth, height: innerHeight, cards: cards.length, outside: outside.length };
      });
      assert.equal(layout.cards, labels.length);
      assert.equal(layout.outside, 0);
      const groups = docs.map((t, i) => R.decode(t, opts[i])[6]);
      const want = {},
        pending = {};
      for (const k of arms) {
        want[k] = keys.filter((sku, i) => {
          const id = k + "." + sku;
          const g = current[id];
          if (!g || spent.has(id)) return false;
          if (k.startsWith("bands")) {
            const request = { text, head: rev, now: Date.now(), current: g };
            const done = watch[id](request);
            if (!done) return false;
            assert.equal(watch[id](request), null);
            pending[id] = done;
          } else {
            const row = groups[Number(k.startsWith("paired"))][i];
            assert.equal(row[0], sku);
            if (row[2] > g.budget) return false;
          }
          spent.add(id);
          return true;
        });
      }
      send({ want, start, at, bytes: [...docs, text].map((d) => Buffer.byteLength(d)) });
      const arrivals = [];
      for (;;) {
        const r = await read();
        if (r.done) break;
        const { key, body } = r;
        assert.deepEqual(Object.keys(body), want[key]);
        const rows = [];
        for (const [sku, [shipping, fee, total]] of Object.entries(body)) {
          const id = key + "." + sku;
          assert.equal(total, 9700 + keys.indexOf(sku) + shipping + fee);
          assert(total <= current[id].budget);
          if (pending[id]) {
            const now = Date.now();
            const req = {
              current: current[id],
              head: rev,
              now,
              cart: { scope: p.scope, rev, item: sku, available: true, total, checked: now },
            };
            const v = pending[id](req);
            assert.equal(pending[id](req), null);
            if (v === null) continue;
            assert.equal(v, total);
          }
          rows.push([id, total]);
        }
        arrivals.push([key, Date.now(), rows.length]);
        if (rows.length) await page.evaluate((r) => window.put(r), rows);
      }
      const screen = await page.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send({ arrivals, screen, layout });
    }
  } finally {
    rl.close();
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
