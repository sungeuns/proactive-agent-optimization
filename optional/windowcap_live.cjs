"use strict";

// The live measurement serves only these fixed, synthetic rows on loopback.
// The offline verifier does not need Playwright, a server or browser access.
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const { performance } = require("node:perf_hooks");
const assert = require("node:assert/strict");
const watch = require("../tools/twin_agent.cjs");
const epoch = 1798329600;
const skus = ["A", "B", "C", "D"];
const arms = ["html", "json", "html_end", "json_end", "csv_end"];
const cases = {
  exact: { actual: [2, 4, 8, 8], posted: [2, 4, 8, 8] },
  equal: { actual: [8, 8, 8, 8], posted: [8, 8, 8, 8] },
  swapped: { actual: [2, 4, 8, 8], posted: [8, 8, 2, 4] },
  cart: { actual: [2, 4, 8, 8], posted: [2, 4, 8, 8] },
};
const original = Object.keys(cases);
cases.oneEarly = { actual: [2, 4, 8, 8], posted: [2, 4, 2, 8] };
cases.oneLate = { actual: [2, 4, 8, 8], posted: [8, 4, 8, 8] };
cases.lowerTotal = { actual: [2, 4, 8, 8], posted: [2, 4, 8, 8] };
const names = (version) => (version === 1 ? original : Object.keys(cases));
const guarded = (version, index) =>
  version === 2 && ["html_end", "json_end"].includes(arms[index % arms.length]);
function permutations(xs) {
  if (!xs.length) return [[]];
  return xs.flatMap((x) => permutations(xs.filter((y) => y !== x)).map((ys) => [x, ...ys]));
}
const orders = permutations([1, 2, 3, 4]);
const n = orders.length * arms.length;
const dimensions = [160, 28];
const fields = ["id", "price", "sale_price", "availability", "sale_price_effective_date"];
const iso = (sec) => new Date((epoch + sec) * 1000).toISOString().slice(0, 19) + "Z";
const label = (id, total) => id + "   " + total.toLocaleString("en-US") + " KRW";
const tokens = ["", ...skus.map((id) => label(id, 100000)), "A   100,001 KRW"];
const palette = (version) => (version === 1 ? tokens : [...tokens, "D   99,999 KRW"]);
const file = path.join(__dirname, "../results/measured/windowcap.json");

function records(scenario, at) {
  return skus.map((sku, i) => [
    sku,
    "112000 KRW",
    at < cases[scenario].actual[i] * 1000 ? "97500 KRW" : "",
    "in_stock",
    iso(0) + "/" + iso(cases[scenario].posted[i]),
  ]);
}
function catalog(scenario, at, arm) {
  const count = arm.endsWith("_end") ? 5 : 4;
  const columns = fields.slice(0, count);
  const rows = records(scenario, at).map((r) => r.slice(0, count));
  if (arm === "csv_end") return [columns, ...rows].map((r) => r.join(",")).join("\n");
  if (arm.startsWith("json"))
    return JSON.stringify(
      rows.map((row) => Object.fromEntries(columns.map((name, i) => [name, row[i]]))),
    );
  const line = (tag, vals) =>
    "<tr>" + vals.map((x) => "<" + tag + ">" + x + "</" + tag + ">").join("") + "</tr>";
  return "<table>" + line("th", columns) + rows.map((r) => line("td", r)).join("") + "</table>";
}
function cart(scenario, id, at) {
  const i = skus.indexOf(id),
    end = cases[scenario].actual[i];
  const price = at < end * 1000 ? 97500 : 112000;
  const shipping =
    scenario === "cart" && id === "A" ? 2501 : scenario === "lowerTotal" && id === "D" ? 2499 : 2500;
  const available = !(scenario === "cart" && id === "C");
  return {
    id,
    quantity: 1,
    currency: "KRW",
    price,
    shipping,
    total: price + shipping,
    available,
    end: epoch + end,
  };
}
function csv(rows) {
  return [
    "Handle,Published,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity",
    ...rows.map(([id, price, sale, available]) =>
      [
        "product-" + id,
        "TRUE",
        "active",
        id,
        "Size",
        "M",
        (sale || price).split(" ")[0],
        sale ? price.split(" ")[0] : "",
        "shopify",
        available === "in_stock" ? "8" : "0",
      ].join(","),
    ),
  ].join("\n");
}
const baseline = csv(records("exact", 9000));
function options(index, version = 1) {
  return {
    store: "mock",
    currency: "KRW",
    registeredAt: epoch - 60,
    expiresAt: epoch + 10,
    maxAge: 2,
    approved: orders[Math.floor(index / arms.length)],
    baseline,
    priority: guarded(version, index) ? "guarded" : "deadline",
    nextIn: 2,
  };
}
function snapshot(rows, slot) {
  const observedAt = epoch + slot * 2;
  const scope = { store: "mock", currency: "KRW", observedAt };
  const text = [fields, ...rows].map((r) => r.join(",")).join("\n");
  const schedule =
    rows[0].length === 5 ? { ...scope, confirmed: true, kind: "csv", text } : undefined;
  return { ...scope, current: csv(rows), limit: 1, now: observedAt, schedule };
}
function valid(receipt, task, ms) {
  return (
    receipt &&
    receipt.id === skus[task.before - 1] &&
    receipt.currency === "KRW" &&
    receipt.quantity === 1 &&
    receipt.available === true &&
    Number.isSafeInteger(receipt.price) &&
    receipt.price > 0 &&
    Number.isSafeInteger(receipt.shipping) &&
    receipt.shipping >= 0 &&
    Number.isSafeInteger(receipt.end) &&
    receipt.price === Number(task.to) &&
    receipt.total === receipt.price + receipt.shipping &&
    receipt.total <= 100000 &&
    ms >= 0 &&
    ms < (Math.min(receipt.end, task.checkBefore) - epoch) * 1000
  );
}
async function parse(page, body, arm) {
  if (arm === "csv_end")
    return body
      .split("\n")
      .slice(1)
      .map((line) => line.split(","));
  if (arm.startsWith("json")) {
    return JSON.parse(body).map((o) =>
      fields.slice(0, arm.endsWith("_end") ? 5 : 4).map((k) => o[k]),
    );
  }
  // The table contains only plain visible text. No event code or DOM metadata.
  return page.evaluate((html) => {
    const doc = new DOMParser().parseFromString(html, "text/html");
    return Array.from(doc.querySelector("table").rows)
      .slice(1)
      .map((r) => Array.from(r.cells, (c) => c.textContent));
  }, body);
}
function scene() {
  const [w, h] = dimensions;
  return (
    '<!doctype html><meta charset="utf-8"><style>body{margin:0;display:grid;grid-template-columns:repeat(5,' +
    w +
    "px)}div{background:#f3f7fc;color:#163042;text-align:center;white-space:pre;font:14px/" +
    h +
    "px monospace;height:" +
    h +
    "px;box-shadow:inset 0 0 0 1px #b8cbdb}</style>" +
    "<main hidden>Local synthetic receipts</main>" +
    '<div role="status"></div>'.repeat(n)
  );
}
async function paint(page, values) {
  await page.evaluate(
    (values) =>
      new Promise((resolve) => {
        document.querySelectorAll("div").forEach((cell, i) => (cell.textContent = values[i]));
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }),
    values,
  );
}
async function measure(version) {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ headless: true });
  let scenario, base, port;
  const ms = () => Math.floor(performance.now() - base);
  const wait = (at) => new Promise((done) => setTimeout(done, Math.max(0, at - ms())));
  const server = http.createServer((req, res) => {
    const at = ms();
    const arm = arms.find((a) => req.url === "/offers/" + a);
    const sku = skus.find((s) => req.url === "/cart/" + s);
    if (!scenario || req.method !== "GET" || (!arm && !sku)) {
      res.writeHead(404);
      res.end();
      return;
    }
    const body = arm ? catalog(scenario, at, arm) : JSON.stringify(cart(scenario, sku, at));
    res.writeHead(200, {
      "Content-Type": arm?.startsWith("html")
        ? "text/html"
        : arm === "csv_end"
          ? "text/csv"
          : "application/json",
      "Cache-Control": "no-store",
      "X-Observed": String(at),
    });
    res.end(body);
  });
  async function get(target) {
    const start = ms();
    const response = await fetch("http://127.0.0.1:" + port + target, { redirect: "error" });
    assert.equal(response.status, 200);
    const body = await response.text();
    return { start, at: Number(response.headers.get("x-observed")), received: ms(), body };
  }
  try {
    await new Promise((ok, no) => server.once("error", no).listen(0, "127.0.0.1", ok));
    port = server.address().port;
    const page = await browser.newPage({
      viewport: { width: dimensions[0] * arms.length, height: dimensions[1] * orders.length },
    });
    await page.context().setOffline(true);
    await page.setContent(scene());
    await page.evaluate(() => document.fonts.ready);
    async function snap() {
      const start = ms();
      const data = await page.screenshot({ type: "png" });
      return { start, finish: ms(), png: data.toString("base64") };
    }
    const blank = Array(n).fill("");
    base = performance.now();
    const calibration = palette(version);
    await paint(
      page,
      blank.map((_, i) => calibration[i % calibration.length]),
    );
    const result = {
      version,
      browser: browser.version(),
      calibration: (await snap()).png,
      scenes: {},
    };
    await paint(page, blank);
    for (scenario of names(version)) {
      const logs = (result.scenes[scenario] = { ticks: [] });
      const states = blank.map((_, i) => watch.start(options(i, version)).checkpoint());
      base = performance.now();
      for (let j = 0; j < 4; j++) {
        await wait(2000 * j + 15);
        const order = arms.map(
          (_, i) => (i + j + Object.keys(cases).indexOf(scenario)) % arms.length,
        );
        const offers = [],
          requests = Array(n).fill(null),
          painted = blank.slice(),
          sources = [];
        await Promise.all(
          order.map(async (i) => {
            offers[i] = await get("/offers/" + arms[i]);
            const rows = await parse(page, offers[i].body, arms[i]);
            assert.deepEqual(
              rows,
              records(scenario, offers[i].at).map((r) =>
                r.slice(0, arms[i].endsWith("_end") ? 5 : 4),
              ),
            );
            sources[i] = snapshot(rows, j);
          }),
        );
        await Promise.all(
          blank.map(async (_, index) => {
            // Restore from the previous tick. An individual cart is never shared.
            const session = watch.start(
              options(index, version),
              JSON.parse(JSON.stringify(states[index])),
            );
            const [task] = session.plan(sources[index % arms.length]);
            if (task) {
              const req = await get("/cart/" + skus[task.before - 1]);
              const quote = JSON.parse(req.body);
              if (valid(quote, task, ms())) {
                if (guarded(version, index)) session.observeEnd(task, quote.end);
                painted[index] = label(quote.id, quote.total);
                session.remove(task.before);
              }
              requests[index] = req;
            }
            states[index] = session.checkpoint();
          }),
        );
        await paint(page, painted);
        const early = await snap();
        await wait(early.finish + 560);
        const late = await snap();
        await paint(page, blank);
        const clear = await snap();
        logs.ticks.push({ offers, requests, early, late, clear });
        console.log(scenario, j, early.finish, late.finish, clear.finish);
        assert.ok(clear.finish < (j + 1) * 2000, "Timing overrun, reject this measurement");
      }
      await wait(8020);
      logs.closed = await snap();
    }
    return result;
  } finally {
    server.closeAllConnections();
    server.close();
    await browser.close();
  }
}
const followup = path.join(__dirname, "../results/measured/windowcap-guard.json");
if (require.main === module) {
  assert.ok(["--measure", "--guard"].includes(process.argv[2]));
  const version = process.argv[2] === "--measure" ? 1 : 2;
  const target = version === 1 ? file : followup;
  assert.equal(process.argv.length, 3);
  assert.ok(!fs.existsSync(target), "Preserve the original observation");
  measure(version).then((r) => fs.writeFileSync(target, JSON.stringify(r) + "\n", { flag: "wx" }));
}
module.exports = {
  palette,
  names,
  guarded,
  followup,
  arms,
  epoch,
  cases,
  orders,
  skus,
  fields,
  tokens,
  file,
  dimensions,
  cart,
  catalog,
  records,
  options,
  snapshot,
  valid,
};
