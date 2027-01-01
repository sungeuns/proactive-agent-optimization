"use strict";
const { chromium } = require("playwright"),
  http = require("node:http"),
  assert = require("node:assert/strict");
const readline = require("node:readline"),
  path = require("node:path");
const wire = require("../tools/offerwatch_renew_dropline.js");
const tell = (v) => process.stdout.write(JSON.stringify(v) + "\n");
const screen =
  '<!doctype html><html lang="ko"><meta charset="UTF-8"><title>DropLine</title><link rel="icon" href="data:,"><style>body{font:17px sans-serif;background:#fafafa;margin:24px}main{display:grid;grid-template-columns:repeat(3,1fr);gap:20px}article{background:#d4f4ec;padding:16px;border-radius:12px}output{font-size:22px;font-weight:600}</style><h1>OW-D · 기기별 첫 표시</h1><main></main></html>';
async function main() {
  const io = readline
    .createInterface({ input: process.stdin })
    [Symbol.asyncIterator]();
  const next = async () => JSON.parse((await io.next()).value);
  const { initial, period, cap, omit } = await next();
  let head = wire.baseline(initial.amount),
    html = initial.html;
  const requests = [],
    omitted = [],
    sent = [],
    errors = [],
    waiting = new Map();
  let addr,
    client,
    count = 0,
    id = 0;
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
    const url = req.url;
    if (url === "/") {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      return res.end(screen);
    }
    requests.push({ url, at: Date.now(), rev: head.rev });
    if (url === "/live") {
      assert(!client);
      client = res;
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-store",
      });
      return res.write(": ready\n\n");
    }
    if (url === "/head") return send(res, { rev: head.rev });
    if (url === "/current") return send(res, { head, html });
    assert.match(url, /^\/quote\/[1-9][0-9]*$/);
    const rev = Number(url.split("/")[2]);
    if (!waiting.has(rev)) {
      waiting.set(rev, { id: ++id, queue: [] });
      tell({ op: "quote", rev, id, asked: Date.now() });
    }
    waiting.get(rev).queue.push(res);
  });
  await new Promise((yes, no) =>
    server.once("error", no).listen(0, "127.0.0.1", yes),
  );
  addr = "127.0.0.1:" + server.address().port;
  let browser;
  try {
    browser = await chromium.launch({ args: ["--disable-gpu"] });
    const p = await browser.newPage({
      viewport: { width: 1100, height: 680 },
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    p.on("pageerror", (e) => errors.push(String(e)));
    const origin = "http://" + addr;
    await p.route("**/*", (r) =>
      new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
    );
    await p.goto(origin);
    for (const file of [
      "../tools/offerwatch_renew_dropline.js",
      "catch_renew_dropline_client.js",
    ])
      await p.addScriptTag({ path: path.join(__dirname, file) });
    const clock = await p.evaluate((args) => window.runDropLine(args), {
      cap,
      period,
    });
    tell({ op: "ready", clock });
    let finished;
    while (true) {
      const x = await next();
      if (x.op === "save") {
        const before = head.amount;
        head = wire.advance(head, x.amount);
        html = x.html;
        assert.equal(head.rev, x.rev);
        const note = before > x.amount ? { amount: x.amount, before } : null;
        const skip = Boolean(note && ++count % omit === 0);
        if (skip) omitted.push(x.rev);
        const body =
          "data: " + JSON.stringify({ rev: x.rev, html, note, skip }) + "\n\n";
        sent.push({
          rev: x.rev,
          at: Date.now(),
          bytes: Buffer.byteLength(body),
        });
        client.write(body);
      } else if (x.op === "cart") {
        const pending = waiting.get(x.rev);
        assert.equal(pending.id, x.id);
        waiting.delete(x.rev);
        for (const res of pending.queue) send(res, x);
      } else if (x.op === "finish") {
        finished = p
          .evaluate(() => window.finishDropLine())
          .then((r) =>
            tell({
              op: "final",
              ...r,
              sent,
              requests,
              omitted,
              errors: [...errors, ...r.errors],
              browser: browser.version(),
            }),
          );
      } else if (x.op === "close") {
        await finished;
        break;
      } else throw Error("unexpected command");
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
  process.exitCode = 1;
});
