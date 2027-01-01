"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const { setup } = require("./fold.cjs");
const { open } = require("../tools/sieve.cjs");
const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
const paths = ["json", "table", "retry"];
const modes = ["none", "sku", "shared"];
async function table(page, scope, rev, until, rows) {
  const head = [scope, rev, until].join(" ");
  const text =
    "<table><caption>" +
    head +
    "</caption><tbody>" +
    rows
      .map(([k, x]) => "<tr><th>" + k + "</th><td>" + x + "</td></tr>")
      .join("") +
    "</tbody></table>";
  const [caption, values] = await page.evaluate((s) => {
    const doc = new DOMParser().parseFromString(s, "text/html");
    return [
      doc.querySelector("caption").textContent,
      Array.from(doc.querySelectorAll("tr"), (r) => [
        r.cells[0].textContent,
        Number(r.cells[1].textContent),
      ]),
    ];
  }, text);
  assert.equal(caption, head);
  assert.deepEqual(values, rows);
  return values;
}
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const it = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
  const read = async () => JSON.parse((await it.next()).value);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 1760, height: 1320 },
    });
    const errors = [];
    page.on("request", () => errors.push("network"));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>배송 포함 특가</title><style>body{font:15px/23px monospace}main{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:8px}article{padding:8px;background:#ecf9f3}strong{display:block;min-height:32px;font:21px/32px system-ui}</style><main></main></html>',
    );
    send({ ready: { node: process.version, chromium: browser.version() } });
    const { keys, duration, scope } = await read(),
      labels = paths.flatMap((p) => keys.map((k) => p + "." + k));
    const caps = keys.map((k, i) => [k, 10000 + i]);
    const engines = modes.map((m) => [m, open({ scope, caps }, m)]);
    const past = keys.map(() => []),
      seen = new Map(),
      done = new Set();
    send({ registered: labels.length });
    for (let rev = 1; ; rev++) {
      const cmd = await read();
      if (!cmd) break;
      assert.equal(cmd.begin, rev);
      const start = Date.now(),
        until = start + duration;
      await page.evaluate(setup, { items: labels, start, duration });
      send({ start });
      const items = await read();
      const jobs = { full: keys };
      for (const [m, engine] of engines) {
        const { want } = engine.prepare(
          { scope, rev, until, items },
          Date.now(),
        );
        if (want.length) jobs[m] = want;
      }
      send({ jobs, at: Date.now() });
      const seller = await read(),
        issued = {};
      for (const [m, engine] of engines) {
        const rows = (jobs[m] || []).map((k) => {
          const [ship, other, total] = seller[m][k],
            unit = items[keys.indexOf(k)][1];
          return [k, unit, ship + other, total];
        });
        issued[m] = engine.finish({ scope, rev, rows }, Date.now());
      }
      const full = [];
      keys.forEach((k, i) => {
        const x = seller.full[k][2];
        if (x <= caps[i][1] && past[i].filter((v) => v <= x).length < 2)
          full.push([k, x]);
        past[i].push(x);
      });
      for (const m of modes) assert.deepEqual(issued[m], full);
      const streams = {
        json: JSON.parse(JSON.stringify(issued.shared)),
        table: await table(page, scope, rev, until, full),
        retry: JSON.parse(JSON.stringify(issued.sku)),
      };
      const requests = {},
        expected = [];
      for (const p of paths)
        for (const [k, x] of streams[p]) {
          const label = p + "." + k;
          if (x > 10000 || done.has(label)) continue;
          if (p === "retry" && !seen.has(k)) {
            seen.set(k, rev);
            continue;
          }
          (requests[p] ??= []).push(k);
          expected.push([label, x]);
        }
      send({ jobs: requests, issued: issued.shared, at: Date.now() });
      const buyer = await read(),
        ready = [];
      for (const [p, skus] of Object.entries(requests))
        for (const k of skus) {
          const x = buyer[p][k][2],
            label = p + "." + k;
          assert(x <= 10000 && !done.has(label));
          ready.push([label, x]);
          done.add(label);
        }
      assert.deepEqual(ready, expected);
      assert(Date.now() < until);
      await page.evaluate((rows) => window.put(rows), ready);
      const screen = await page.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send(screen);
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
