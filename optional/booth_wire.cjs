"use strict";
// Two loopback-only HTTP routes for fixed, synthetic records. No external endpoints.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const http = require("node:http");
const { DatabaseSync } = require("node:sqlite");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const { setup } = require("./fold.cjs");
const { enroll, receive, revoke } = require("../tools/booth.cjs");
const ids = [
  "visible",
  "keep",
  "missing",
  "lost",
  "duplicate",
  "revoked",
  "early",
  "full",
  "blind",
];
const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
function listen(handler) {
  const server = http.createServer(async (req, res) => {
    try {
      assert.equal(req.method, "POST");
      assert.equal(req.socket.remoteAddress, "127.0.0.1");
      let body = "";
      for await (const chunk of req) {
        body += chunk;
        assert(body.length <= 2048);
      }
      const answer = await handler(req.url, JSON.parse(body));
      if (answer === null) return res.destroy();
      res.writeHead(200, {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
      });
      res.end(JSON.stringify(answer));
    } catch (error) {
      console.error(error);
      process.exit(1);
    }
  });
  return new Promise((resolve) =>
    server.listen(0, "127.0.0.1", () => resolve(server)),
  );
}
function post(server, route, body) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        host: "127.0.0.1",
        port: server.address().port,
        path: route,
        method: "POST",
        agent: false,
        headers: { "Content-Type": "application/json" },
      },
      (res) => {
        let text = "";
        res.on("data", (buf) => (text += buf));
        res.on("end", () => {
          assert.equal(res.statusCode, 200);
          resolve(JSON.parse(text));
        });
      },
    );
    req.setTimeout(8000, () => req.destroy(Error("timeout")));
    req.on("error", (e) =>
      e.code === "ECONNRESET" ? resolve(null) : reject(e),
    );
    req.end(JSON.stringify(body));
  });
}
function display({ id, total, end }) {
  const cards = [...document.querySelectorAll("article")];
  const card = cards.find((c) => c.firstChild.textContent === id);
  if (!card) throw Error("Missing card");
  const el = card.querySelector("strong"),
    want = total.toLocaleString("ko-KR") + "원";
  window.put([[id, total]]);
  return new Promise((resolve) => {
    let first = null,
      previous = null;
    function frame() {
      const t = Date.now(),
        rect = el.getBoundingClientRect();
      if (t >= end - 60) return resolve(false);
      if (
        document.hidden ||
        el.textContent !== want ||
        rect.width === 0 ||
        rect.height === 0 ||
        rect.left < 0 ||
        rect.top < 0 ||
        rect.right > innerWidth ||
        rect.bottom > innerHeight ||
        getComputedStyle(el).visibility !== "visible" ||
        getComputedStyle(el).opacity !== "1" ||
        document.elementFromPoint(
          rect.x + rect.width / 2,
          rect.y + rect.height / 2,
        ) !== el
      )
        return resolve(false);
      if (previous !== null && t - previous > 100) first = null;
      first ??= t;
      previous = t;
      if (t - first >= 500) return resolve([first, t]);
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  });
}
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const commands = [],
    readers = [],
    inflight = new Map();
  let index = 0;
  createInterface({ input: process.stdin }).on("line", (line) => {
    const x = JSON.parse(line);
    if (x?.job) {
      const finish = inflight.get(x.job);
      assert(finish);
      inflight.delete(x.job);
      finish(x);
    } else if (readers.length) readers.shift()(x);
    else commands.push(x);
  });
  const read = () =>
    commands.length
      ? Promise.resolve(commands.shift())
      : new Promise((resolve) => readers.push(resolve));
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "booth-lab-"));
  const browser = await chromium.launch(),
    errors = [];
  const page = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width: 1410, height: 910 },
  });
  page.on("request", () => errors.push("network"));
  page.on("pageerror", (e) => errors.push(e.message));
  await page.setContent(
    '<!doctype html><html lang="ko"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>표시 후 수신 확인</title><style>body{background:#fcf8ee;color:#16372c;font:18px system-ui;margin:34px}main{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}article{background:white;padding:14px 24px;border-radius:14px}strong{display:block;font-size:26px;min-height:48px}</style><h1>배송 포함 가격 확인</h1><main></main></html>',
  );
  let cfg, db, proof, clock, done;
  const shop = await listen(async (route, body) => {
    const mode = route.slice(1);
    assert(["single", "full", "address", "read"].includes(mode));
    assert.deepEqual(body, { scope: cfg.scope, sku: "X03" });
    const job = ++index;
    const result = await new Promise((resolve) => {
      inflight.set(job, resolve);
      send({ ask: job, mode });
    });
    return result;
  });
  const agent = await listen(async (route, o) => {
    const id = o.id;
    assert.equal(route, "/notice");
    assert(ids.includes(id));
    if (o.rev === 1 && ["early", "missing"].includes(id)) return null;
    const reply = await receive(db, o, {
      now: Date.now,
      quote: async (body) => {
        const mode =
          id === "full" ? "full" : id === "blind" ? "single" : cfg.mode;
        const q = post(shop, "/" + mode, body);
        if (id === "revoked") revoke(db, id);
        const result = await q;
        assert(!proof.quotes[id]);
        proof.quotes[id] = { ...result, returned: clock(), mode };
        return result.amount;
      },
      present: async ({ total, end }, live) => {
        if (!live()) return false;
        const span = await page.evaluate(display, { id, total, end });
        if (!span || !live()) return false;
        proof.shown[id] = span.map((t) => t - proof.start);
        return true;
      },
    });
    if (id === "lost" && o.rev === 1) return null;
    return reply;
  });
  try {
    send({ ready: { node: process.version, chromium: browser.version() } });
    for (;;) {
      cfg = await read();
      if (!cfg) break;
      const { scope, rev, duration, group, amount } = cfg;
      assert(["normal", "coupled"].includes(group));
      const file = path.join(temp, group + ".sqlite");
      db = new DatabaseSync(file);
      if (rev === 1) {
        done = new Set();
        for (const id of ids)
          enroll(db, {
            id,
            scope,
            sku: "X03",
            budget: 10000,
            from: Date.now(),
            until: Date.now() + 60000,
            approved: true,
          });
      }
      const start = Date.now(),
        until = start + duration;
      clock = () => Date.now() - start;
      await page.evaluate(setup, { items: ids, start, duration });
      proof = { start, requests: [], quotes: {}, shown: {} };
      const due = ids.filter((k) => !done.has(k));
      if (rev === 1) due.push("duplicate");
      await Promise.all(
        due.map(async (id) => {
          const [ship, fee, total] = amount;
          const offer = {
            id,
            scope,
            sku: "X03",
            rev,
            at: start,
            until,
            unit: 9703,
            ship,
            fee,
            total,
          };
          const sent = clock();
          const result = await post(agent, "/notice", offer);
          const end = clock();
          if (result !== null) assert.deepEqual(Object.keys(result), ["stop"]);
          if ((result?.stop && id !== "keep") || id === "early") done.add(id);
          proof.requests.push([
            id,
            sent,
            end,
            result === null ? null : result.stop,
          ]);
        }),
      );
      assert.equal(inflight.size, 0);
      proof.screen = await page.evaluate(() => window.result);
      proof.state = db
        .prepare("SELECT id,spent,displayed,revoked FROM booth ORDER BY id")
        .all();
      db.close();
      db = null;
      assert.deepEqual(errors, []);
      send({ result: proof });
    }
  } finally {
    if (db?.isOpen) db.close();
    agent.close();
    shop.close();
    await browser.close();
    for (const file of fs.readdirSync(temp))
      fs.unlinkSync(path.join(temp, file));
    fs.rmdirSync(temp);
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
