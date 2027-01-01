"use strict";
const http = require("node:http");
const { fork } = require("node:child_process");
const { once } = require("node:events");
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const { modes, packet } = require("../tools/offerwatch_renew_dropstart.cjs");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const read = async () => JSON.parse((await input.next()).value);
const tell = (m) => process.stdout.write(JSON.stringify(m) + "\n");
const later = (ms) => new Promise((r) => setTimeout(r, Math.max(0, ms)));
const wait = (at) => later(at - Date.now());
const content =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><title>OW-D</title><style>body{background:#eff5fb;color:#223953;padding:24px;font:20px sans-serif}main{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}section{display:grid;background:white;padding:24px;gap:16px;border-radius:12px}output{font-weight:700;color:#096749;font-size:32px}</style><h1>OW-D · 첫 알림 판독 기록</h1><main></main></html>';
async function trial(page, c, idx) {
  const result = { requests: [], worker: [], killed: null, restored: null };
  const file = path.join(process.argv[2], idx + ".db");
  let child, port, socket, current;
  const server = http.createServer((req, res) => {
    assert(
      req.url === (result.requests.length ? "/cart" : "/plan") &&
        req.method === "GET",
    );
    result.requests.push({
      at: Date.now(),
      url: req.url,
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
      path.join(__dirname, "catch_renew_dropstart_agent.cjs"),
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
    if (op) child.send({ op, port });
    const [m] = await data;
    assert.equal(m.op, expected);
    result.worker.push({ ...m, pid: child.pid });
    return m;
  }
  try {
    await page.setContent(content);
    await page.addScriptTag({
      path: path.join(__dirname, "catch_renew_dropstart_client.js"),
    });
    await page.evaluate((m) => window.startTrial(m), modes);
    launch();
    await recv("enroll", "enroll");
    await listen();
    tell({ op: "ready" });
    const plan = await read();
    current = packet(plan, c.fixed);
    result.packet = current;
    await recv("plan", "plan");
    await wait(plan.armed + 100);
    const lost = recv("offline");
    const closed = once(server, "close");
    result.cut = Date.now();
    server.close();
    socket.destroy();
    await lost;
    await closed;
    await recv("failed", "probe");
    tell({ op: "down" });
    if (c.restart) {
      await wait(plan.armed + 170);
      await finish(true);
      result.killed = Date.now();
      await wait(plan.open + 115);
      launch();
      await recv("failed", "probe");
      result.restored = Date.now();
    }
    const alert = await recv("alarm", "timer");
    await page.evaluate((v) => window.presentFirst(v), alert.result);
    await wait(plan.open + c.gap);
    result.resume = Date.now();
    await listen();
    tell({ op: "resumed" });
    const { begin, ...quote } = await read();
    current = quote;
    const checked = await recv("cart", "cart");
    await page.evaluate((v) => window.presentFirst(v), checked.result);
    await wait(Math.max(plan.close + 120, Date.now() + 130));
    const obs = await page.evaluate(() => window.endTrial());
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
