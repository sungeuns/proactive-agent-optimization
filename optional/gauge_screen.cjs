"use strict";
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setup } = require("./fold.cjs");
const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
const methods = ["slots", "every", "sample", "memory", "table", "json"];
const limit = 10000;
function table(values, keys) {
  return (
    "<table>" +
    values.map((v, i) => "<tr><th>" + keys[i] + "</th><td>" + v + "</td></tr>").join("") +
    "</table>"
  );
}
function decodeTable(doc, keys) {
  const rows = Array.from(
    doc.matchAll(/<tr><th>(X[0-9]{2})<\/th><td>([0-9]+)<\/td><\/tr>/g),
    (m) => [m[1], Number(m[2])],
  );
  assert.deepEqual(
    rows.map((r) => r[0]),
    keys,
  );
  const values = rows.map((r) => r[1]);
  assert.equal(table(values, keys), doc);
  return values;
}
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
      viewport: { width: 1920, height: 1360 },
    });
    const errors = [];
    page.on("request", () => errors.push("request"));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      `<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>가격 점검</title><style>body{font:15px system-ui}main{display:grid;grid-template-columns:repeat(16,1fr);gap:5px}article{padding:5px;background:#f1f3f6}strong{display:block;font-size:18px;min-height:27px}</style><main></main></html>`,
    );
    send({ ready: { node: process.version, chromium: browser.version() } });
    const { duration, html } = await read();
    const keys = Object.keys(html);
    const used = {},
      claimed = {};
    for (const k of methods) {
      used[k] = new Set();
      claimed[k] = new Set();
    }
    const labels = methods.flatMap((k) => keys.map((id) => k + "." + id));
    send({ registered: keys.length });
    let last = 0;
    for (;;) {
      const job = await read();
      if (!job) break;
      const start = Date.now();
      await page.evaluate(setup, { items: labels, start, duration });
      assert.equal(job.issue, last + 1);
      assert.deepEqual(job.html, html);
      const values = await page.evaluate(
        (blocks) =>
          Object.values(blocks).map((s) => {
            const doc = new DOMParser().parseFromString(s, "text/html");
            const unit = doc.querySelectorAll("ins .woocommerce-Price-amount");
            if (unit.length !== 1) throw Error("Expected one sale amount");
            return Number(unit[0].textContent.replace(/[^0-9]/g, ""));
          }),
        job.html,
      );
      assert.deepEqual(
        values,
        keys.map((_, i) => 9700 + i),
      );
      const memory = table(job.caps.total, keys),
        full = table(job.caps.api, keys);
      const wire = JSON.stringify(keys.map((key, i) => [key, job.caps.api[i]]));
      const caps = {
        memory: decodeTable(memory, keys),
        table: decodeTable(full, keys),
        json: JSON.parse(wire).map(([id, v], i) => {
          assert.equal(id, keys[i]);
          return v;
        }),
      };
      assert.deepEqual(caps.table, caps.json);
      const want = {};
      for (const k of methods) {
        want[k] = keys.filter((id, i) => {
          if (used[k].has(id) || claimed[k].has(id) || values[i] > limit) return false;
          if (k === "slots") return i % 12 === last;
          if (k === "every") return true;
          if (k === "sample") return job.sample === true;
          return caps[k][i] <= limit;
        });
        if (k !== "every") for (const id of want[k]) used[k].add(id);
      }
      last = job.issue;
      send({
        want,
        start,
        request: Date.now(),
        bytes: [...Object.values(html), memory, full, wire].map((s) => Buffer.byteLength(s)),
      });
      const seen = new Set(),
        arrivals = [];
      for (;;) {
        const msg = await read();
        if (msg.done) break;
        const { key, body } = msg;
        assert(!seen.has(key));
        seen.add(key);
        assert.deepEqual(Object.keys(body), want[key]);
        const rows = [];
        for (const [id, [shipping, fee, total]] of Object.entries(body)) {
          assert.equal(values[keys.indexOf(id)] + shipping + fee, total);
          if (total > limit) continue;
          assert(!claimed[key].has(id));
          claimed[key].add(id);
          rows.push([key + "." + id, total]);
        }
        arrivals.push([key, Date.now(), rows.length]);
        if (rows.length) await page.evaluate((r) => window.put(r), rows);
      }
      assert.equal(seen.size, methods.filter((k) => want[k].length).length);
      const screen = await page.evaluate(() => window.result);
      assert.deepEqual(errors, []);
      send({ arrivals, screen });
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
