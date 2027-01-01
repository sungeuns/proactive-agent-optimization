"use strict";
const fs = require("node:fs"),
  http = require("node:http"),
  assert = require("node:assert/strict");
const Encore = require("../tools/offerwatch_renew_encore.js");
const Doorbell = require("../tools/offerwatch_renew_doorbell.js");
const { chromium } = require("/pw");
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (obj) => console.log(JSON.stringify(obj));
async function wait(fn) {
  for (let i = 0; i < 700; i++) {
    if (fn()) return;
    await delay(10);
  }
  throw Error("timed out");
}
function worker() {
  function send(data) {
    return fetch("/report", { method: "POST", body: JSON.stringify(data) });
  }
  async function run(message) {
    const { op, raw } = message,
      woke = Date.now();
    const windows = (
      await self.clients.matchAll({ type: "window", includeUncontrolled: true })
    ).length;
    const info = { woke, windows };
    const report = (status) => send({ ...info, status, at: Date.now() });
    if (windows) throw Error("open window");
    let price = 100000,
      end = 0;
    if (op === "cal") price = message.value;
    else {
      const store = await caches.open("demo");
      const read = async () => (await store.match("/watch")).json();
      const v = Doorbell.enter(await read(), raw, Date.now());
      if (v.next)
        await store.put("/watch", new Response(JSON.stringify(v.next)));
      if (v.status !== "inspect") return report(v.status);
      const h = v.next.held;
      const resp = await fetch("/cart", {
        method: "POST",
        cache: "no-store",
        credentials: "omit",
        body: JSON.stringify([h.shop, h.sku, h.zone, h.rev]),
      });
      const bill = await resp.json();
      const current = await read();
      const verdict = Doorbell.check(current, bill, Date.now());
      if (verdict !== "candidate") return report(verdict);
      price = h.total;
      end = h.end;
    }
    const title = "Mug · " + price.toLocaleString("ko-KR") + "원";
    const tag = "check";
    await self.registration.showNotification(title, {
      body: "OfferWatch",
      tag,
      requireInteraction: true,
      silent: true,
    });
    const items = await self.registration.getNotifications({ tag });
    info.items = items.map((item) => [item.title, item.body]);
    await report("requested");
    if (!end) return;
    await new Promise((r) =>
      setTimeout(r, Math.max(0, end - 120 - Date.now())),
    );
    for (const item of items) item.close();
    await fetch("/closed", { method: "POST", body: String(Date.now()) });
  }
  self.addEventListener("push", (e) =>
    e.waitUntil(
      run(e.data.json()).catch((err) => send({ error: err.message })),
    ),
  );
}
function prices(t, middle, start = 0, continuous = false) {
  const seq = [
    [t - 1000, 102000],
    [t, 100000],
    [middle, 99000],
  ];
  if (start)
    seq.push(
      [start - 40, continuous ? 100000 : 102000],
      [start, 100000],
      [start + 240, 100000],
    );
  return Encore.series(
    [
      Encore.header,
      ...seq.map(([at, total], i) =>
        [
          "CartLab",
          "Mug",
          "63122",
          i + 1,
          at,
          total - 4000,
          4000,
          1,
          i >= 4 ? start + 1800 : at + 30000,
        ].join(","),
      ),
    ].join("\n"),
  );
}
async function main() {
  let report, bill, calls, closed;
  const source = ["encore", "doorbell"]
    .map((n) =>
      fs.readFileSync("/lab/tools/offerwatch_renew_" + n + ".js", "utf8"),
    )
    .join("\n");
  const server = http.createServer(async (req, res) => {
    res.setHeader("cache-control", "no-store");
    if (req.url === "/sw.js") {
      res.setHeader("Content-Type", "application/javascript");
      res.end(source + "\n(" + worker + ")()");
    } else if (req.method === "POST") {
      let s = "";
      for await (const c of req) s += c;
      if (req.url === "/report") report = JSON.parse(s);
      else if (req.url === "/closed") closed = Number(s);
      else if (req.url === "/cart") {
        const request = JSON.parse(s);
        await delay(50);
        const reply = { ...bill, checked: Date.now() };
        calls.push({ request, reply });
        return res.end(JSON.stringify(reply));
      } else throw Error("route");
      res.end("ok");
    } else {
      res.setHeader("Content-Type", "text/html");
      res.end("<!doctype html><title>Local</title>");
    }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const origin = "http://127.0.0.1:" + server.address().port;
  const ctx = await chromium.launchPersistentContext("/tmp/chrome", {
    executablePath: "/chrome/chrome",
    headless: false,
    args: [
      "--disable-dev-shm-usage",
      "--disable-background-networking",
      "--no-first-run",
      "--enable-features=NativeNotifications",
    ],
  });
  try {
    const s = await ctx.newCDPSession(ctx.pages()[0]);
    let registrationId, status, enrolled, middle, start;
    s.on("ServiceWorker.workerRegistrationUpdated", ({ registrations }) => {
      for (const r of registrations)
        if (!r.isDeleted && r.scopeURL === origin + "/")
          registrationId = r.registrationId;
    });
    s.on("ServiceWorker.workerVersionUpdated", ({ versions }) => {
      for (const v of versions)
        if (v.scriptURL === origin + "/sw.js") status = v.runningStatus;
    });
    await s.send("ServiceWorker.enable");
    await s.send("Browser.setPermission", {
      permission: { name: "notifications" },
      setting: "granted",
      origin,
    });
    async function stop() {
      await s.send("ServiceWorker.stopAllWorkers");
      await wait(() => status === "stopped" && registrationId);
    }
    async function push(payload) {
      assert(ctx.pages().every((p) => !p.url().startsWith(origin)));
      report = null;
      const before = status,
        sent = Date.now();
      const data = JSON.stringify(payload);
      await s.send("ServiceWorker.deliverPushMessage", {
        origin,
        registrationId,
        data,
      });
      await wait(() => report);
      assert(!report.error, report.error);
      return { before, sent, bytes: Buffer.byteLength(data), ...report };
    }
    async function reset(allowed) {
      const page = await ctx.newPage();
      await page.goto(origin);
      enrolled = Date.now();
      const doc = Encore.read(
        Encore.serialize(Encore.publish(prices(enrolled, enrolled + 1), 2)),
      );
      const w = Doorbell.start(
        Encore.remember(doc, "sku,budget_krw\nMug,100000\n"),
        allowed,
      );
      const old = await page.evaluate(async (w) => {
        await navigator.serviceWorker.register("/sw.js");
        const reg = await navigator.serviceWorker.ready;
        const current = await reg.getNotifications();
        for (const n of current) n.close();
        const store = await caches.open("demo");
        await store.put("/watch", new Response(JSON.stringify(w)));
        return current.length;
      }, w);
      await page.close();
      await stop();
      return old;
    }
    await reset(false);
    log({ engine: ctx.browser().version() });
    const packet = (d, seq, rev) =>
      Encore.serialize(Encore.publish(seq, rev, d.kind), d.html);
    for await (const line of require("node:readline").createInterface({
      input: process.stdin,
    })) {
      const d = JSON.parse(line);
      if (d.op === "close") break;
      if (d.op === "cal") {
        log(await push(d));
        continue;
      }
      if (d.op === "reset") {
        log({ old: await reset(d.active) });
        continue;
      }
      if (d.op === "prep") {
        closed = null;
        bill = null;
        calls = [];
        middle = Date.now();
        const first = await push({
          op: "check",
          raw: packet(d, prices(enrolled, middle), 3),
        });
        assert(["quiet", "off"].includes(first.status));
        await stop();
        start = Date.now() + 180;
        log({ enrolled, middle, first, start });
        continue;
      }
      if (d.op === "end") {
        log({ state: status, closed, calls });
        continue;
      }
      assert.equal(d.op, "run");
      const later = ["gap", "late"].includes(d.scene),
        rev = later ? 6 : 5;
      const seq = prices(enrolled, middle, start, d.scene === "steady");
      const payload = { op: "check", raw: packet(d, seq, rev) };
      bill = {
        shop: "CartLab",
        sku: "Mug",
        zone: "63122",
        rev,
        total: 100000,
        end: start + 1800,
        currency: "KRW",
        quantity: 1,
        available: d.scene !== "stock",
      };
      const at = start + (later ? (d.scene === "gap" ? 380 : 940) : 0);
      while (Date.now() < at) await delay(at - Date.now());
      const result = await push(payload);
      let stopped = null,
        repeated = null;
      if (d.scene === "crash") {
        await delay(260);
        await stop();
        stopped = Date.now();
      }
      if (d.scene === "repeat") {
        await delay(160);
        repeated = await push(payload);
      }
      log({ result, stopped, repeated });
    }
  } finally {
    await ctx.close();
    server.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exit(1);
});
