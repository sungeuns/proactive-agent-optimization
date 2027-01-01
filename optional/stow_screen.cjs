"use strict";
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setup } = require("./fold.cjs");
const { plan, groups, readPublic } = require("../tools/stow.cjs");
const { schedule } = require("../tools/rebound_drop.cjs");
const routes = ["unit", "table", "fresh", "ready"];
const send = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const bytes = (v) => Buffer.byteLength(v);
async function run() {
  assert.equal(process.argv[2], "--lab");
  const rl = createInterface({ input: process.stdin }),
    it = rl[Symbol.asyncIterator]();
  const receive = async () => JSON.parse((await it.next()).value);
  const browser = await chromium.launch();
  try {
    const errors = [];
    const p = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 2240, height: 1440 },
    });
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", () => errors.push("Request"));
    await p.setContent(
      `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'"><title>단품 감시</title><style>body{font:14px/19px monospace}main{display:grid;grid-template-columns:repeat(16,1fr);gap:6px}article{background:#f1f3f6;padding:5px}strong{display:block;font:17px/25px system-ui;min-height:26px}</style><main></main></html>`,
    );
    send({ ready: { node: process.version, chromium: browser.version() } });
    const { snapshot, html, duration } = await receive();
    const wire = JSON.stringify(snapshot);
    const keys = Object.keys(html),
      anchors = Object.fromEntries(snapshot.items.map((r) => [r.sku, r.total]));
    const requests = keys.map((sku, i) => ({ sku, anchor: 10001 + i, cap: 10000, approved: true }));
    const approved = plan(
      readPublic(wire),
      { issuer: "lab", zone: "63122", revision: 1, now: 150 },
      requests,
    );
    assert.deepEqual(approved, { watch: keys, now: [], fallback: [], denied: [] });
    const batches = groups(requests, 16);
    const labels = routes.flatMap((m) => keys.map((k) => m + "." + k));
    const past = Object.fromEntries(keys.map((k) => [k, []])),
      spent = new Set();
    send({ batches, approved, bytes: bytes(wire) });
    let rev = 0;
    for (;;) {
      const message = await receive();
      if (!message) break;
      assert.equal(message.begin, ++rev);
      const start = Date.now();
      await p.evaluate(setup, { items: labels, start, duration });
      send({ start });
      const totals = await receive();
      assert.deepEqual(Object.keys(totals), keys);
      const issued = [];
      for (const sku of keys) {
        const price = totals[sku],
          path = past[sku];
        path.push(price);
        if (schedule(path, [anchors[sku]], "strict").includes(rev - 1)) issued.push([sku, price]);
      }
      const table =
        "<table><tbody>" +
        issued.map(([s, t]) => "<tr><th>" + s + "</th><td>" + t + "</td></tr>").join("") +
        "</tbody></table>";
      const data = JSON.stringify(issued);
      const read = await p.evaluate(
        ({ table, html, data }) => {
          const parser = new DOMParser();
          const unit = Object.entries(html).map(([key, s]) => {
            const el = parser
              .parseFromString(s, "text/html")
              .querySelectorAll("ins .woocommerce-Price-amount");
            if (el.length !== 1) throw Error("Missing unit");
            return [key, Number(el[0].textContent.replace(/[^0-9]/g, ""))];
          });
          const rows = Array.from(
            parser.parseFromString(table, "text/html").querySelectorAll("tbody tr"),
            (r) => [r.cells[0].textContent, Number(r.cells[1].textContent)],
          );
          return { unit, table: rows, fresh: JSON.parse(data), ready: JSON.parse(data) };
        },
        { table, html, data },
      );
      assert.deepEqual(
        read.unit,
        keys.map((k, i) => [k, 9700 + i]),
      );
      const jobs = {};
      for (const name of routes) {
        if (name !== "unit") assert.deepEqual(read[name], issued);
        const selected = read[name]
          .filter(([k, t]) => !spent.has(name + "." + k) && t <= 10000)
          .map(([k]) => k);
        if (selected.length) jobs[name] = selected;
        for (const k of selected) spent.add(name + "." + k);
      }
      send({ issued, bytes: { json: bytes(data), table: bytes(table) }, jobs, at: Date.now() });
      const pending = new Set(Object.keys(jobs)),
        receipts = [];
      while (pending.size) {
        const { name, checks } = await receive();
        assert(pending.delete(name));
        assert.deepEqual(Object.keys(checks), jobs[name]);
        const rows = [];
        for (const [key, val] of Object.entries(checks)) {
          assert.equal(val, totals[key]);
          if (val <= 10000 && Date.now() < start + duration - 60)
            rows.push([name + "." + key, val]);
        }
        receipts.push([name, Date.now(), rows.length]);
        await p.evaluate((r) => window.put(r), rows);
      }
      const screen = await p.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send({ receipts, screen });
    }
  } finally {
    rl.close();
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
