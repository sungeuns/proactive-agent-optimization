"use strict";
const http = require("node:http");
const { randomUUID } = require("node:crypto");
const { once } = require("node:events");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const api = require("../tools/offerwatch_renew_firstpage.js");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const read = async () => JSON.parse((await input.next()).value);
const tell = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const delay = (t) => new Promise((resolve) => setTimeout(resolve, t));
const root = "/" + randomUUID() + "/";
const screen =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><link rel="icon" href="data:,"><title>알림 실험</title><style>body{background:#eff6fc;padding:20px;font:20px sans-serif}main{display:grid;gap:12px}output{padding:18px;color:#14384d;background:white;font-weight:bold}</style><h1>관심 상품 OW-D</h1><main></main></html>';
async function trial({ order, allowed, snapshot }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const sku = "OW-D",
    max = 110000;
  const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  await frame();
  const start = performance.now();
  async function run(key) {
    const trace = [];
    const result = { ms: null, bytes: 0, pages: 0, trace };
    async function get(url) {
      const r = await fetch(url, {
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
      });
      if (!r.ok) throw new Error("Missing response");
      const b = await r.arrayBuffer();
      result.bytes += b.byteLength;
      if (url !== "cart") result.pages++;
      trace.push([url, b.byteLength, Math.ceil(performance.now() - start)]);
      const s = new TextDecoder("utf-8", { fatal: true }).decode(b);
      return url === "html" ? s : JSON.parse(s);
    }
    if (!allowed) return result;
    let reason;
    if (key === "html") {
      const doc = new DOMParser().parseFromString(
        await get("html"),
        "text/html",
      );
      const val = doc.querySelector("bdi").textContent;
      if (!/^₩[1-9]\d{0,2}(,\d{3})*$/.test(val))
        throw new Error("price fragment");
      reason =
        Number(val.slice(1).replaceAll(",", "")) <= max ? "recheck" : "over";
    } else if (key === "json") {
      const p = await get("json");
      if (p.currency !== "KRW" || !Number.isSafeInteger(p.price))
        throw new Error("price object");
      reason = p.price <= max ? "recheck" : "over";
    } else {
      reason = await FirstPage.find({
        sku,
        max,
        snapshot,
        pages: key === "first" ? 1 : 6,
        read: (n) => get(key === "compact" ? "all" : "page/" + n),
      });
    }
    result.reason = reason;
    if (reason !== "recheck") return result;
    const quote = await get("cart");
    result.quote = quote;
    // The lab measures even late cards. The public example rejects the actual cutoff.
    const amount = FirstPage.decide({
      allowed,
      sku,
      max,
      now: Math.ceil(performance.now() - start),
      expires: 60000,
      quote,
    });
    if (amount === null) return result;
    const output = document.createElement("output");
    output.textContent =
      key + " · OW-D · 1개 · " + amount.toLocaleString("ko-KR") + "원";
    main.appendChild(output);
    await frame();
    await frame();
    const box = output.getBoundingClientRect();
    if (
      document.visibilityState !== "visible" ||
      !output.checkVisibility({
        opacityProperty: true,
        visibilityProperty: true,
      }) ||
      box.width < 300 ||
      box.top < 0 ||
      box.bottom > innerHeight ||
      document.elementFromPoint(box.x + 6, box.y + 6) !== output
    )
      throw new Error("invisible");
    result.text = output.textContent;
    result.ms = Math.ceil(performance.now() - start);
    return result;
  }
  const arms = await Promise.all(order.map((k) => run(k)));
  return Object.fromEntries(order.map((k, i) => [k, arms[i]]));
}
async function run() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  let packet,
    batch,
    chain = Promise.resolve(),
    calls = 0;
  const server = http.createServer(async (req, res) => {
    try {
      assert(req.method === "GET" && req.url.startsWith(root));
      const url = req.url.slice(root.length);
      let value;
      if (!url) value = screen;
      else {
        await delay(packet.lag);
        calls++;
        if (url === "cart") {
          const q = await (chain = chain.then(async () => {
            tell({ op: "quote" });
            return read();
          }));
          value = { sku: "OW-D", units: 1, currency: "KRW", ...q };
        } else if (url === "html") value = packet.html;
        else if (url === "json")
          value = { price: packet.price, currency: "KRW" };
        else if (url === "all") value = batch(0, 101);
        else {
          assert(/^page\/(0|20|40|60|80|100)$/.test(url));
          value = batch(Number(url.slice(5)), 20);
        }
      }
      res.writeHead(200, {
        "Content-Type":
          typeof value === "string"
            ? "text/html; charset=utf-8"
            : "application/json",
        "Cache-Control": "no-store",
        "Content-Security-Policy":
          "default-src 'self'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
      });
      res.end(typeof value === "string" ? value : JSON.stringify(value));
    } catch (e) {
      console.error(e);
      res.writeHead(500);
      res.end();
    }
  });
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1024, height: 740 },
      serviceWorkers: "block",
    });
    const href = "http://127.0.0.1:" + server.address().port + root;
    await page.route("**/*", (r) =>
      r.request().url().startsWith(href) ? r.continue() : r.abort(),
    );
    await page.goto(href);
    await page.addScriptTag({
      path: path.join(__dirname, "../tools/offerwatch_renew_firstpage.js"),
    });
    tell({ op: "ready", browser: browser.version(), node: process.version });
    for (;;) {
      packet = await read();
      if (packet === null) break;
      batch = api.publish(packet.snapshot, packet.changes);
      calls = 0;
      const arms = await page.evaluate(trial, {
        order: packet.order,
        allowed: packet.allowed,
        snapshot: packet.snapshot,
      });
      assert.equal(
        calls,
        Object.values(arms).reduce((n, a) => n + a.trace.length, 0),
      );
      tell({ op: "trial", arms });
    }
  } finally {
    server.closeAllConnections();
    server.close();
    await browser.close();
  }
}
run().catch((err) => {
  console.error(err);
  process.exit(1);
});
