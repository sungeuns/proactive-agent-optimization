"use strict";
const { spawn } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const root = "/" + randomUUID() + "/";
const sizes = [1, 20, 101];
const screen =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><link rel="icon" href="data:,"><title>가격 변경</title><style>body{background:#edf5f9;padding:18px;font:20px sans-serif}main{display:grid;gap:12px}output{padding:20px;color:#10384d;background:white;font-weight:bold}</style><h1>관심 상품 OW-D</h1><main></main></html>';
async function watch({ order, allowed }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const params = { cache: "no-store", credentials: "omit", redirect: "error" };
  async function listen(size) {
    const log = { bytes: 0, lines: 0, items: 0 };
    async function check() {
      const response = await fetch("cart/" + size, params);
      if (!response.ok) throw Error("quote");
      const quote = await response.json();
      log.quote = quote;
      log.checked = Date.now();
      const amount = FirstPage.decide({
        sku: "OW-D",
        max: 110000,
        now: Date.now(),
        expires: Number.MAX_SAFE_INTEGER,
        allowed,
        quote,
      });
      if (amount === null) return;
      const card = document.createElement("output");
      card.textContent =
        size + " · OW-D · " + amount.toLocaleString("ko-KR") + "원";
      main.appendChild(card);
      await frame();
      await frame();
      const b = card.getBoundingClientRect();
      if (
        document.visibilityState !== "visible" ||
        !card.checkVisibility({
          opacityProperty: true,
          visibilityProperty: true,
        }) ||
        b.width < 300 ||
        b.top < 0 ||
        b.bottom > innerHeight ||
        document.elementFromPoint(b.x + 6, b.y + 6) !== card
      )
        throw Error("invisible");
      log.shown = Date.now();
      log.text = card.textContent;
    }
    if (!allowed) return log;
    let task;
    const response = await fetch("feed/" + size, params);
    if (!response.ok) throw Error("stream");
    const reader = response.body.getReader();
    let pending = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      log.bytes += value.length;
      pending += new TextDecoder("ascii").decode(value);
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        log.lines++;
        const rows = JSON.parse(line);
        if (rows.length !== Math.min(size, 101 - log.items))
          throw Error("page");
        for (const [seq, sku, price] of rows) {
          if (seq !== ++log.items || price !== 105000) throw Error("gap");
          if (sku === "OW-D") {
            if (task) throw Error("repeat");
            log.hit = seq;
            log.seen = Date.now();
            task = check();
          }
        }
      }
    }
    if (!task || pending || log.items !== 101) throw Error("short feed");
    await task;
    return log;
  }
  const output = await Promise.all(order.map(listen));
  return Object.fromEntries(order.map((n, i) => [n, output[i]]));
}
async function run() {
  const cases = JSON.parse(readFileSync(0, "utf8"));
  const script = "optional/catch_renew_crossing_woo_run.sh";
  const source = readFileSync(script, "utf8").replace(
    "optional.catch_renew_crossing_woo_live",
    "optional.catch_renew_firstpage_flow_live",
  );
  assert(source.includes("optional.catch_renew_firstpage_flow_live"));
  const proc = spawn("/bin/sh", ["-c", source, script], {
    env: { PATH: "/usr/bin:/bin" },
    stdio: ["pipe", "pipe", "inherit"],
  });
  const done = once(proc, "exit");
  const input = createInterface({ input: proc.stdout })[Symbol.asyncIterator]();
  async function read() {
    const msg = await input.next();
    if (msg.done) throw Error("worker died");
    return JSON.parse(msg.value);
  }
  function send(row) {
    proc.stdin.write(JSON.stringify(row) + "\n");
  }
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  let streams, requests, active, start;
  const server = http.createServer((req, res) => {
    assert(req.url.startsWith(root) && req.method === "GET");
    const route = req.url.slice(root.length);
    if (route === "") {
      res.writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy":
          "default-src 'self'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
      });
      return res.end(screen);
    }
    const [op, n] = route.split("/");
    const k = Number(n);
    assert(sizes.includes(k) && active.allowed);
    res.writeHead(200, {
      "Content-Type":
        op === "feed" ? "application/x-ndjson" : "application/json",
      "Cache-Control": "no-store",
    });
    if (op === "feed") {
      assert(!streams.has(k));
      streams.set(k, res);
      res.flushHeaders();
      if (streams.size === 3) start();
    } else {
      assert(op === "cart" && !requests.has(k));
      requests.set(k, res);
      setTimeout(() => send(["cart", k]), active.lag);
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
    assert((await read()).ready);
    const rows = [];
    for (const fixture of cases) {
      active = fixture;
      streams = new Map();
      requests = new Map();
      const opened = new Promise((resolve) => {
        start = resolve;
      });
      const viewed = page.evaluate(watch, fixture);
      if (active.allowed) await opened;
      send(["batch", [fixture.rank, fixture.state]]);
      const times = [],
        sourceRows = [];
      const wire = {};
      let batch,
        received = 0;
      while (!batch || received < (active.allowed ? 3 : 0)) {
        const msg = await read();
        if (msg.event) {
          const [n, at, sku, price] = msg.event;
          assert.equal(n, times.length + 1);
          times.push(at);
          sourceRows.push([n, sku, price]);
          if (active.allowed)
            for (const k of active.order) {
              if (n % k && n !== 101) continue;
              const chunk = sourceRows.slice(n - (n % k || k));
              const body = JSON.stringify(chunk) + "\n";
              const dest = streams.get(k);
              setTimeout(() => {
                if (chunk.some((x) => x[1] === "OW-D")) wire[k] = Date.now();
                if (n === 101) dest.end(body);
                else dest.write(body);
              }, fixture.lag);
            }
        } else if (msg.quote) {
          const q = msg.quote;
          requests
            .get(msg.arm)
            .end(
              JSON.stringify({ sku: "OW-D", units: 1, currency: "KRW", ...q }),
            );
          received++;
        } else {
          assert(msg.batch && !batch);
          batch = msg.batch;
        }
      }
      const arms = await viewed;
      assert.equal(streams.size, active.allowed ? 3 : 0);
      assert.equal(requests.size, streams.size);
      assert.equal(new Set(sourceRows.map((x) => x[1])).size, 101);
      assert.equal(sourceRows[fixture.rank - 1][1], "OW-D");
      rows.push({ ...fixture, times, wire, batch, arms });
      console.error(
        fixture.shop,
        fixture.rank,
        fixture.lag,
        fixture.state,
        sizes.map((k) => (arms[k].shown ? arms[k].shown - batch.saved : null)),
      );
    }
    proc.stdin.end();
    assert.deepEqual(await done, [0, null]);
    console.log(
      JSON.stringify({
        browser: browser.version(),
        node: process.version,
        rows,
      }),
    );
  } finally {
    if (proc.exitCode === null) proc.kill("SIGKILL");
    server.closeAllConnections();
    server.close();
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exit(1);
});
