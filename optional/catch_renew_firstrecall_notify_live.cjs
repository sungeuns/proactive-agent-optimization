"use strict";
// Only the disconnected namespace built by the paired Python launcher can run this file.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
assert.equal(process.cwd(), "/tmp");
assert.equal(process.env.HOME, "/tmp");
assert(
  !process.env.DISPLAY &&
    !process.env.WAYLAND_DISPLAY &&
    !process.env.DBUS_SESSION_BUS_ADDRESS,
);
assert(
  Object.values(os.networkInterfaces())
    .flat()
    .every((n) => n.internal),
);
const { chromium } = require("/lab/pw");
const helper = fs.readFileSync("/lab/recall.js", "utf8");
const delay = (n) => new Promise((r) => setTimeout(r, n));
async function until(label, fn) {
  for (let i = 0; i < 1000; i++) {
    if (fn()) return;
    await delay(8);
  }
  throw Error("no " + label);
}

function worker() {
  const instance = crypto.randomUUID();
  const pause = (n) => new Promise((r) => setTimeout(r, n));
  const report = (value) =>
    fetch("/seen", { method: "POST", body: JSON.stringify(value) });
  const records = async () =>
    (await self.registration.getNotifications())
      .map((n) => [n.tag, n.title, n.body, n.data])
      .sort((a, b) => a[0].localeCompare(b[0]));
  async function plain(slot, event, allowed) {
    const tag = "OfferWatch.Recall." + slot;
    let closed = 0,
      requested = false;
    if (event) {
      if (event.krw === null || Date.now() >= event.until) {
        for (const n of await self.registration.getNotifications({ tag })) {
          n.close();
          closed++;
        }
      } else if (allowed) {
        await self.registration.showNotification("OfferWatch", {
          tag,
          body: event.krw + " KRW",
          data: event,
          silent: true,
          renotify: false,
          requireInteraction: true,
        });
        requested = true;
      }
    }
    return { action: "plain", closed, requested, status: "observed" };
  }
  async function run(message) {
    const { mode, step, slot, event, allowed } = message;
    const woke = Date.now(),
      windows = (
        await self.clients.matchAll({
          type: "window",
          includeUncontrolled: true,
        })
      ).length;
    const permission = Notification.permission;
    const before = await records();
    const row = { instance, windows, permission, step, woke, before };
    if (step === "interrupt") {
      // Abort at the gap between the completed durable write and the first lookup.
      Object.defineProperty(self.registration, "getNotifications", {
        value: async () => {
          const saved = await (
            await (
              await caches.open("OfferWatch.Recall.v1")
            ).match("/.offerwatch/recall/" + slot)
          ).json();
          await report({ ...row, saved, interrupted: Date.now() });
          await new Promise(() => {});
        },
      });
    }
    const result =
      mode === "plain"
        ? await plain(slot, event, allowed)
        : await applyFirstRecall(slot, event, () => allowed);
    const immediate = await records(),
      first = Date.now();
    await pause(65);
    const after = await records(),
      last = Date.now();
    await report({ ...row, result, immediate, first, after, last });
  }
  self.addEventListener("push", (evt) =>
    evt.waitUntil(
      run(evt.data.json()).catch((error) => report({ error: String(error) })),
    ),
  );
}

async function main() {
  let received = null;
  const server = http.createServer(async (req, res) => {
    res.setHeader("cache-control", "no-store");
    if (req.url === "/worker.js") {
      res.setHeader("content-type", "application/javascript");
      res.end(helper + "\n;(" + worker + ")()");
    } else if (req.url === "/seen" && req.method === "POST") {
      let text = "";
      for await (const c of req) text += c;
      received = JSON.parse(text);
      res.writeHead(204).end();
    } else {
      res.setHeader("content-type", "text/html");
      res.end("<!doctype html><title>Memory</title>");
    }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const origin = "http://127.0.0.1:" + server.address().port;
  const trials = [];
  async function trial(pair, mode) {
    const profile = "/tmp/profile-" + pair + "-" + mode;
    let ctx, session, id, status, browser;
    const instances = new Map(),
      rows = [];
    async function launch(restart) {
      ctx = await chromium.launchPersistentContext(profile, {
        headless: true,
        executablePath: "/lab/chrome/chrome",
        args: [
          "--disable-background-networking",
          "--no-first-run",
          "--disable-dev-shm-usage",
        ],
      });
      browser = ctx.browser().version();
      id = null;
      status = null;
      session = await ctx.newCDPSession(ctx.pages()[0]);
      session.on(
        "ServiceWorker.workerRegistrationUpdated",
        ({ registrations }) => {
          for (const r of registrations)
            if (!r.isDeleted && r.scopeURL === origin + "/")
              id = r.registrationId;
        },
      );
      session.on("ServiceWorker.workerVersionUpdated", ({ versions }) => {
        for (const v of versions)
          if (v.scriptURL === origin + "/worker.js") status = v.runningStatus;
      });
      await session.send("ServiceWorker.enable");
      await session.send("Browser.setPermission", {
        permission: { name: "notifications" },
        setting: "granted",
        origin,
      });
      const page = await ctx.newPage();
      await page.goto(origin);
      const info = await page.evaluate(async (restart) => {
        const old = await navigator.serviceWorker.getRegistration();
        if (!restart) await navigator.serviceWorker.register("/worker.js");
        if (restart && !old?.active) throw Error("registration lost");
        const reg = await navigator.serviceWorker.ready;
        return {
          permission: Notification.permission,
          existing: Boolean(old?.active),
          scope: new URL(reg.scope).pathname,
        };
      }, restart);
      await page.waitForFunction(
        async () =>
          (await navigator.serviceWorker.getRegistration())?.active?.state ===
          "activated",
      );
      await page.close();
      await until("registration", () => id && status);
      return { ...info, closed: Date.now() };
    }
    async function stop() {
      await session.send("ServiceWorker.stopAllWorkers");
      await until("worker stop", () => status === "stopped");
    }
    async function push(step, slot, event, allowed = true) {
      await stop();
      assert(ctx.pages().every((p) => !p.url().startsWith(origin)));
      const msg = { mode, step, slot, event, allowed };
      received = null;
      const sent = Date.now(),
        prior = status;
      await session.send("ServiceWorker.deliverPushMessage", {
        origin,
        registrationId: id,
        data: JSON.stringify(msg),
      });
      await until(mode + "/" + step, () => received);
      assert(!received.error, JSON.stringify(received));
      assert.equal(received.step, step);
      if (!instances.has(received.instance))
        instances.set(received.instance, instances.size + 1);
      rows.push({
        ...msg,
        sent,
        prior,
        ...received,
        instance: instances.get(received.instance),
      });
      if (step === "interrupt") await stop();
    }
    try {
      const first = await launch(false);
      const far = Date.now() + 90000;
      const offer = (seq, krw, until = far) => ({ seq, until, krw });
      await push("peer", "B", offer(1, 74000));
      await push("first", "A", offer(1, 97000));
      const withdrawnAt = Date.now();
      await delay(300);
      await push("close", "A", offer(2, null));
      await push("reverse", "A", offer(1, 97000));
      await push("next", "A", offer(3, 95000));
      await push("oldClose", "A", offer(2, null));
      await push("duplicate", "A", offer(3, 95000));
      await push("closeAgain", "A", offer(4, null));
      await push("noConsent", "C", offer(1, 66000), false);
      const short = Date.now() + 850;
      await push("limited", "D", offer(1, 43000, short));
      await stop();
      await delay(Math.max(0, short + 120 - Date.now()));
      await push("inspect", "D", null);
      await push("overdue", "D", offer(2, 41000, short));
      if (mode === "versioned") {
        await push("beforeKill", "A", offer(5, 93000));
        await push("interrupt", "A", offer(6, null));
        await push("reconcile", "A", null);
      }
      await ctx.close();
      ctx = null;
      const reopened = await launch(true);
      await push("restart", "A", offer(3, 95000));
      await push("newSale", "A", offer(7, 91000));
      await push("cleanup", "A", offer(8, null));
      trials.push({ pair, mode, browser, first, withdrawnAt, reopened, rows });
    } finally {
      if (ctx) await ctx.close();
    }
  }
  try {
    for (let i = 0; i < 4; i++)
      for (const mode of i % 2
        ? ["versioned", "plain"]
        : ["plain", "versioned"])
        await trial(i, mode);
    console.log(
      JSON.stringify({
        playwright: require("/lab/pw/package.json").version,
        trials,
      }),
    );
  } finally {
    server.closeAllConnections();
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
