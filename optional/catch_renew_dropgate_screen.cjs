"use strict";
const { chromium } = require("playwright");
const http = require("node:http");
const assert = require("node:assert/strict");
const path = require("node:path");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const take = async () => JSON.parse((await input.next()).value);
const tell = (v) => process.stdout.write(JSON.stringify(v) + "\n");
const page =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><title>OfferWatch</title><link rel="icon" href="data:,"><style>body{margin:20px;background:#edf5f7;color:#132e47;font:19px sans-serif}main{display:grid;grid-template-columns:1fr 1fr;gap:10px}section{background:white;padding:10px 26px;border-radius:12px;display:flex;align-items:center;justify-content:space-between}h2{font-size:19px}output{font-size:30px;font-weight:bold;color:#046552}</style><h1>OW-D · 할인 금액 확인</h1><main></main></html>';
async function main() {
  const first = await take();
  let addr,
    browser,
    client,
    id = 0;
  const errors = [],
    requests = [],
    sent = [],
    waiting = new Map();
  let head = {
    version: first.initial.version,
    pending: false,
    stock: 1,
    html: first.initial.html,
  };
  const send = (res, obj) => {
    res.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    });
    res.end(JSON.stringify(obj));
  };
  const server = http.createServer((req, res) => {
    assert.equal(req.headers.host, addr);
    assert.equal(req.method, "GET");
    if (req.url === "/") {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      return res.end(page);
    }
    const item = {
      url: req.url,
      at: Date.now(),
      version: head.version,
      pending: head.pending,
    };
    requests.push(item);
    if (req.url === "/live") {
      assert(!client);
      client = res;
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-store",
      });
      return res.write(": ready\n\n");
    }
    if (req.url === "/current") return send(res, head);
    assert.equal(req.url, "/cart");
    const key = head.version + "/" + Number(head.pending);
    if (!waiting.has(key)) {
      waiting.set(key, { id: ++id, batch: [] });
      tell({ op: "quote", key, id, asked: Date.now() });
    }
    const pool = waiting.get(key);
    item.id = pool.id;
    pool.batch.push(res);
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  addr = "127.0.0.1:" + server.address().port;
  try {
    browser = await chromium.launch({ args: ["--disable-gpu"] });
    const p = await browser.newPage({
      viewport: { width: 1080, height: 750 },
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    p.on("pageerror", (e) => errors.push(String(e)));
    const origin = "http://" + addr;
    await p.route("**/*", (r) =>
      new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
    );
    await p.goto(origin);
    for (const name of [
      "../tools/offerwatch_renew_dropgate.js",
      "catch_renew_dropgate_client.js",
    ])
      await p.addScriptTag({ path: path.resolve(__dirname, name) });
    const ready = await p.evaluate((arg) => window.openGate(arg), {
      base: head.version,
      cap: first.cap,
    });
    tell({ op: "ready", ready });
    let finish;
    for (;;) {
      const v = await take();
      if (v.op === "cart") {
        const q = waiting.get(v.key);
        assert.equal(q.id, v.id);
        waiting.delete(v.key);
        for (const res of q.batch) send(res, v);
      } else if (v.op === "finish") {
        finish = p
          .evaluate(() => window.finishGate())
          .then((r) =>
            tell({
              ...r,
              op: "final",
              errors: [...errors, ...r.errors],
              requests,
              sent,
              browser: browser.version(),
            }),
          );
      } else if (v.op === "close") {
        await finish;
        break;
      } else {
        if (v.op === "pending") head = { version: v.version, pending: true };
        else if (v.op === "save")
          head = {
            version: v.version,
            pending: false,
            html: v.html,
            stock: v.stock,
          };
        else assert.equal(v.op, "start");
        const body = "data: " + JSON.stringify(v) + "\n\n";
        sent.push({
          op: v.op,
          version: v.version,
          at: Date.now(),
          bytes: Buffer.byteLength(body),
        });
        client.write(body);
      }
    }
  } finally {
    if (browser) await browser.close();
    if (client) client.end();
    server.closeAllConnections();
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
