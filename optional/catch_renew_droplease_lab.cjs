"use strict";
const http = require("node:http");
const { fork } = require("node:child_process");
const { once } = require("node:events");
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const { scope } = require("../tools/offerwatch_renew_droplease.cjs");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const read = async () => JSON.parse((await input.next()).value);
const tell = (m) => process.stdout.write(JSON.stringify(m) + "\n");
const later = (ms) => new Promise((r) => setTimeout(r, Math.max(0, ms)));
const wait = (at) => later(at - Date.now());
const content =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><title>OW-D</title><style>body{background:#eff5fb;color:#223953;padding:24px;font:20px sans-serif}main{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}section{display:grid;background:white;padding:24px;gap:16px;border-radius:12px}output{font-weight:700;color:#096749;font-size:32px}</style><h1>OW-D · 총액</h1><main></main></html>';
async function trial(page, c, idx) {
  const result = { requests: [], worker: [], killed: null, restored: null };
  const file = path.join(process.argv[2], idx + ".db");
  let child, port, socket, current;
  const server = http.createServer((req, res) => {
    assert(req.url === "/quote" && req.method === "GET");
    result.requests.push({
      at: Date.now(),
      version: current.p.version,
      bytes: Buffer.byteLength(JSON.stringify(current) + "\n"),
    });
    res.writeHead(200, {
      "Content-Type": "application/x-ndjson",
      "Cache-Control": "no-store",
    });
    res.write(JSON.stringify(current) + "\n");
    socket = res.socket;
  });
  async function listen() {
    const up = once(server, "listening");
    server.listen(port || 0, "127.0.0.1");
    await up;
    port = server.address().port;
  }
  function launch() {
    child = fork(
      path.join(__dirname, "catch_renew_droplease_agent.cjs"),
      [file],
      { stdio: ["ignore", "ignore", "inherit", "ipc"] },
    );
  }
  async function finish(hard) {
    const dead = once(child, "exit");
    if (hard) assert(child.kill("SIGKILL"));
    else child.send({ op: "close" });
    const [code, signal] = await dead;
    if (hard) assert.equal(signal, "SIGKILL");
    else assert.equal(code, 0);
    child = null;
  }
  async function recv(expected, op) {
    const data = once(child, "message");
    if (op) child.send({ op, port, version: c.version });
    const [m] = await data;
    assert.equal(m.op, expected);
    result.worker.push({ ...m, pid: child.pid });
    return m;
  }
  const show = async (kind, data) =>
    page.evaluate((v) => window.updateLease(v), {
      kind,
      offer: data?.watch.offer || null,
      control: c.swap,
      html: data?.html || null,
    });
  function wrap(q, until, closed) {
    const { version, amount, status, end } = q;
    const p = { scope, version, amount, status, end, until, closed };
    const html =
      '<time data-ow-total-until datetime="' +
      new Date(until).toISOString() +
      '">총액 유지</time>';
    return { p, html };
  }
  try {
    await page.setContent(content);
    await page.addScriptTag({
      path: path.join(__dirname, "catch_renew_droplease_client.js"),
    });
    await page.evaluate((m) => window.prepareLease(m), c.modes);
    launch();
    await recv("registered", "enroll");
    await listen();
    tell({ op: "ready" });
    const quote = await read();
    const t = quote.end;
    result.until = t + c.span;
    result.closed = t + 1800;
    current = wrap(quote, result.until, result.closed);
    const got = await recv("received", "connect");
    await show("first", got);
    await wait(t + 85);
    const disconnected = recv("offline");
    const closed = once(server, "close");
    result.cut = Date.now();
    server.close();
    socket.destroy();
    const down = await disconnected;
    await closed;
    await show("down", down);
    await recv("failed", "probe");
    if (c.restart) {
      await wait(t + 180);
      await finish(true);
      result.killed = await show("off");
      await later(90);
      launch();
      const back = await recv("loaded", "restore");
      result.restored = await show("back", back);
    }
    await wait(t + 1080);
    await recv("failed", "probe");
    const signal = await read();
    assert.equal(signal.op, "changed");
    await wait(t + 1500);
    result.resume = Date.now();
    await listen();
    tell({ op: "resumed" });
    const q = await read();
    assert(q.end < result.closed);
    current = wrap(q, result.closed, result.closed);
    const fresh = await recv("received", "connect");
    await show("fresh", fresh);
    await wait(t + 1750);
    const obs = await page.evaluate(() => window.finishLease());
    await finish(false);
    assert.deepEqual(obs.errors, []);
    return { ...result, ...obs };
  } finally {
    if (child) child.kill("SIGKILL");
    server.closeAllConnections();
    server.close();
  }
}
async function run() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1024, height: 740 },
      serviceWorkers: "block",
    });
    await page.route("**/*", (r) => r.abort());
    await page.goto("about:blank");
    tell({ op: "browser", browser: browser.version() });
    let i = 0;
    for (;;) {
      const c = await read();
      if (c.op === "end") break;
      tell({ op: "observed", ...(await trial(page, c, ++i)) });
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exit(1);
});
