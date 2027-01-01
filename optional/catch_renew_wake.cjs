"use strict";
const assert = require("node:assert/strict"),
  http = require("node:http"),
  fs = require("node:fs"),
  os = require("node:os");
const { chromium } = require("/pw");
const delay = (ms) => new Promise((r) => setTimeout(r, ms));
async function wait(fn) {
  for (let i = 0; i < 1100; i++) {
    if (fn()) return;
    await delay(10);
  }
  throw Error("No observation");
}
function worker() {
  self.addEventListener("install", (e) => e.waitUntil(self.skipWaiting()));
  self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener("push", (e) =>
    e.waitUntil(
      awake(e.data.json()).catch((err) => report({ error: err.message })),
    ),
  );
  function report(obj) {
    return fetch("/proof", { method: "POST", body: JSON.stringify(obj) });
  }
  // Strict parser for the exact fixed HTML fixture. Never evaluates content or follows links.
  function parse(line, format) {
    const [card, script] = line.split('<script type="application/ld+json">');
    const found =
      /^<article><h2>(WX-10[1-8])<\/h2><p>(\d+) KRW<\/p><p>End (\d+)<\/p>(?:<p>Regular (\d+) (\d+)<\/p>|<p>Start (\d+)<\/p>)?<\/article>$/.exec(
        card,
      );
    if (!found) throw Error("card");
    const [_, sku, unit, end, stamp, prior, start] = found;
    const row = [
      sku,
      +unit,
      +end,
      stamp ? +stamp : start ? +start : null,
      prior ? +prior : null,
    ];
    if (format % 2 === 0) return row;
    if (!script.endsWith("</script>")) throw Error("data");
    const p = JSON.parse(script.slice(0, -9));
    const data = [
      p.sku,
      p.offers.price,
      p.offers.priceValidUntil
        ? Date.parse(p.offers.priceValidUntil)
        : p.additionalProperty[0].value,
      ...(p.additionalProperty.length > 1
        ? p.additionalProperty.slice(1).map((k) => k.value)
        : [null, null]),
    ];
    if (
      p.offers.priceCurrency !== "KRW" ||
      JSON.stringify(row) !== JSON.stringify(data)
    )
      throw Error("mismatch");
    return data;
  }
  async function awake({ id, round }) {
    const begin = Date.now(),
      windows = (
        await self.clients.matchAll({
          type: "window",
          includeUncontrolled: true,
        })
      ).length;
    const log = { begin, windows, checks: [], chosen: [], rejected: 0 };
    const finish = (outcome) => report({ ...log, outcome, done: Date.now() });
    const cache = await caches.open("demo");
    const profile = await (await cache.match("/watch")).json();
    const { since, cap, allowed, limit, format } = profile.options[id];
    if (profile.round !== round || windows) throw Error("round");
    if (!allowed || Notification.permission !== "granted") return finish("off");
    const receipt = "/seen/" + round + "/" + id;
    if (await cache.match(receipt)) return finish("repeat");
    const raw = await (
      await fetch("/offers/" + format, {
        cache: "no-store",
        credentials: "omit",
      })
    ).text();
    const [, ...lines] = raw.trim().split("\n");
    if (lines.length !== 8) throw Error("missing");
    const rows = lines.map((l) => parse(l, format));
    const watches = new Map(profile.skus.map((s) => [s, [since, cap]]));
    const api = offerWatchWake;
    const candidates = api.choose(rows, watches, Date.now(), limit, allowed);
    log.chosen = candidates.map((c) => c.name);
    for (const item of candidates) {
      const before = Date.now();
      if (before >= item.end) break;
      const token = crypto.getRandomValues(new Uint8Array(12)).toHex();
      const ask = api.request(item, token, before);
      const r = await fetch("/quote", {
        method: "POST",
        body: JSON.stringify(ask),
        headers: { "Content-Type": "application/json" },
        credentials: "omit",
        cache: "no-store",
      });
      if (!r.ok) {
        log.rejected++;
        continue;
      }
      const body = await r.json();
      try {
        log.checks.push(api.verify(item, ask, body, before, Date.now()));
      } catch {
        log.rejected++;
      }
    }
    const current = await (await cache.match("/watch")).json();
    if (
      current.round !== round ||
      !current.options[id].allowed ||
      Notification.permission !== "granted"
    )
      return finish("off");
    const msg = api.message(log.checks, Date.now(), true);
    if (!msg) return finish("none");
    await cache.put(receipt, new Response("pending"));
    const tag = "test-" + round + "-" + id;
    if (log.checks.some((r) => r[2] <= Date.now())) return finish("late");
    await self.registration.showNotification(msg.title, {
      body: msg.body,
      tag,
      silent: true,
      requireInteraction: true,
    });
    log.first = (await self.registration.getNotifications()).length;
    return finish("requested");
  }
}
async function main() {
  assert.equal(process.env.HOME, "/tmp");
  assert(!process.env.DISPLAY && !process.env.DBUS_SESSION_BUS_ADDRESS);
  assert(
    Object.values(os.networkInterfaces())
      .flat()
      .every((i) => i.internal),
  );
  const code =
    fs.readFileSync("/lab/tools/offerwatch_renew_wake.js", "utf-8") +
    "\n;(" +
    worker.toString() +
    ")();";
  let publication, report, port, fault, offered, calls;
  const server = http.createServer(async (req, res) => {
    res.setHeader("Cache-Control", "no-store");
    if (req.url === "/sw.js") {
      res.setHeader("Content-Type", "text/javascript");
      return res.end(code);
    }
    if (req.url === "/") {
      res.setHeader("Content-Type", "text/html");
      return res.end("<!doctype html><title>Local</title>");
    }
    if (/^\/offers\/[0-4]$/.test(req.url)) {
      offered.push(+req.url.at(-1));
      res.setHeader("Content-Type", "text/html");
      return res.end(publication[+req.url.at(-1)]);
    }
    if (req.method === "POST" && ["/proof", "/quote"].includes(req.url)) {
      let raw = "";
      for await (const part of req) raw += part;
      if (req.url === "/proof") {
        report = JSON.parse(raw);
        return res.end("ok");
      }
      const got = await fetch("http://127.0.0.1:" + port + "/quote", {
        method: "POST",
        body: raw,
        headers: { "Content-Type": "application/json" },
      });
      let data = await got.json();
      calls.push([JSON.parse(raw)[1], got.status]);
      if (fault && got.ok)
        data[8] =
          data[8][0] === "0" ? "1" + data[8].slice(1) : "0" + data[8].slice(1);
      res.setHeader("Content-Type", "application/json");
      res.writeHead(got.status);
      return res.end(JSON.stringify(data));
    }
    res.writeHead(404);
    res.end();
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const origin = "http://127.0.0.1:" + server.address().port;
  const ctx = await chromium.launchPersistentContext("/tmp/wake", {
    executablePath: "/chrome/chrome",
    headless: true,
    args: [
      "--disable-dev-shm-usage",
      "--disable-background-networking",
      "--no-first-run",
    ],
  });
  try {
    const s = await ctx.newCDPSession(ctx.pages()[0]);
    let registrationId, status;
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
    const stop = async () => {
      await s.send("ServiceWorker.stopAllWorkers");
      await wait(() => status === "stopped");
    };
    const log = (data) => console.log(JSON.stringify(data));
    log({ engine: ctx.browser().version() });
    const lines = require("node:readline").createInterface({
      input: process.stdin,
    });
    for await (const line of lines) {
      const d = JSON.parse(line);
      if (d.op === "close") break;
      if (d.op === "enroll") {
        port = d.port;
        const p = await ctx.newPage();
        await p.goto(origin);
        const since = await p.evaluate(async ({ options, round, skus }) => {
          await navigator.serviceWorker.register("/sw.js");
          await navigator.serviceWorker.ready;
          const c = await caches.open("demo");
          const since = Date.now();
          await c.put(
            "/watch",
            new Response(
              JSON.stringify({
                round,
                options: options.map((item) => ({ ...item, since })),
                skus,
              }),
            ),
          );
          return since;
        }, d);
        await p.close();
        await stop();
        log({ since, status });
        continue;
      }
      publication = d.publication;
      const stats = [];
      for (const id of d.ids) {
        calls = [];
        offered = [];
        report = null;
        fault = id === 11;
        await stop();
        assert(
          registrationId &&
            ctx.pages().every((p) => !p.url().startsWith(origin)),
        );
        const sent = Date.now();
        await s.send("ServiceWorker.deliverPushMessage", {
          origin,
          registrationId,
          data: JSON.stringify({ id, round: d.round }),
        });
        await wait(() => report);
        assert(!report.error, report.error);
        await delay(85);
        const sw = ctx.serviceWorkers().at(-1);
        assert(sw && status === "running");
        const proof = await sw.evaluate(async () => {
          const list = await self.registration.getNotifications();
          const active = list.map((n) => [n.title, n.body, n.tag]);
          const checked = Date.now();
          for (const n of list) n.close();
          for (
            let i = 0;
            i < 40 && (await self.registration.getNotifications()).length;
            i++
          )
            await new Promise((r) => setTimeout(r, 10));
          return {
            checked,
            active,
            left: (await self.registration.getNotifications()).length,
          };
        });
        stats.push({ id, sent, ...report, ...proof, calls, offered });
      }
      await stop();
      log(stats);
    }
  } finally {
    await ctx.close();
    server.close();
    server.closeAllConnections();
    process.stdin.unref();
  }
}
main().catch((err) => {
  console.error(err);
  process.exit(1);
});
