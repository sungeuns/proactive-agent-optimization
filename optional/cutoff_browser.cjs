// Requires cutoff_browser.py's private network, display-free namespace and tmpfs profile.
"use strict";
const assert = require("node:assert/strict");
const http = require("node:http");
const os = require("node:os");
const { chromium } = require("/lab/pw");
const playwright = require("/lab/pw/package.json").version;
assert.equal(process.cwd(), "/tmp");
assert.equal(process.env.HOME, "/tmp");
assert.ok(!process.env.DISPLAY && !process.env.WAYLAND_DISPLAY && !process.env.DBUS_SESSION_BUS_ADDRESS);
assert.ok(
  Object.values(os.networkInterfaces())
    .flat()
    .every((iface) => iface.internal),
);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function readList(reg) {
  const rows = await reg.getNotifications();
  return rows
    .map((n) => {
      if (n.body !== "KRW " + n.data.total || n.title !== "Cutoff" || !n.silent)
        throw Error("Wrong notification");
      return [n.tag, n.data.generation, n.data.total, n.data.until];
    })
    .sort((a, b) => a[0].localeCompare(b[0]));
}

function worker() {
  const reg = self.registration;
  const id = crypto.randomUUID();
  const delay = (ms) => new Promise((done) => setTimeout(done, ms));
  const list = () => readList(reg);
  const byTag = (tag) => reg.getNotifications({ tag });
  const windows = async () =>
    (await self.clients.matchAll({ type: "window", includeUncontrolled: true })).length;
  self.addEventListener("install", (e) => e.waitUntil(self.skipWaiting()));
  self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener("message", (e) =>
    e.waitUntil(handle(e).catch((err) => e.ports[0].postMessage({ error: String(err) }))),
  );
  async function show(tag, generation, total, until) {
    await reg.showNotification("Cutoff", {
      tag,
      body: "KRW " + total,
      silent: true,
      renotify: false,
      requireInteraction: true,
      data: { generation, total, until },
    });
  }
  async function handle(e) {
    const { op, amount, until } = e.data;
    const reply = (msg) => e.ports[0].postMessage({ id, at: Date.now(), ...msg });
    if (op === "cleanup") {
      for (const n of await reg.getNotifications()) n.close();
      await delay(90);
      return reply({ rows: await list() });
    }
    if (op === "late") {
      const labels = ["tag", "price", "version", "held"];
      for (const tag of [...labels, "unique1", "serial"]) await show(tag, 1, 90000, until);
      await show("other", 1, 90000, until + 60000);
      const old = await list();
      const [prior] = await byTag("held");
      const [unique] = await byTag("unique1");
      const signal =
        e.data.reason === "deadline"
          ? { generation: 1, total: 90000 }
          : await (await fetch("/end", { cache: "no-store" })).json();
      if (prior.data.generation !== signal.generation || unique.data.generation !== signal.generation)
        throw Error("Not the original");
      const selected = Date.now();
      if (e.data.reason === "deadline") while (Date.now() < until) await delay(until - Date.now());
      // The serial control closes the prior version before registering the new one.
      const [serial] = await byTag("serial");
      if (serial.data.generation === signal.generation) serial.close();
      const drained = (await byTag("serial")).length;
      await show("serial", 2, amount, until + 30000);
      // The new sale starts between selecting the old handle and invoking close.
      for (const tag of [...labels, "unique2"]) await show(tag, 2, amount, until + 30000);
      const renewed = await list();
      const closing = Date.now();
      for (const n of await byTag("tag")) n.close();
      for (const n of await byTag("price")) if (n.data.total === signal.total) n.close();
      for (const n of await byTag("version")) if (n.data.generation === signal.generation) n.close();
      const priorGeneration = prior.data.generation;
      prior.close();
      unique.close();
      const immediate = await list();
      await delay(120);
      return reply({
        old,
        selected,
        drained,
        renewed,
        priorGeneration,
        closing,
        immediate,
        after: await list(),
      });
    }
    async function post(result) {
      const res = await fetch("/witness", { method: "POST", body: JSON.stringify(result) });
      if (res.status !== 204) throw Error("Witness unavailable");
    }
    async function removeDue() {
      const at = Date.now();
      const closed = [];
      for (const n of await reg.getNotifications()) {
        if (n.data.until <= at) {
          closed.push(n.tag);
          n.close();
        }
      }
      await delay(80);
      return { at, closed: closed.sort(), after: await list() };
    }
    if (op === "timer") {
      for (const tag of ["marker", "timer", "other"]) {
        await show(tag, 1, 90000, tag === "other" ? until + 30000 : until);
      }
      reply({ initial: await list() });
      while (Date.now() < until) await delay(until - Date.now());
      const found = await byTag("timer");
      const at = Date.now();
      for (const n of found) if (n.data.until <= at && n.data.generation === 1) n.close();
      await delay(80);
      return post({ kind: op, at, windows: await windows(), found: found.length, after: await list() });
    }
    if (op === "sweep") return reply(await removeDue());
    async function apply() {
      const signal = await (await fetch("/changes", { cache: "no-store" })).json();
      const targets = await byTag(signal.tag);
      const at = Date.now();
      let closed = 0;
      for (const n of targets) {
        if (signal.revoked && n.data.generation === signal.generation) {
          n.close();
          ++closed;
        }
      }
      await delay(80);
      return { kind: "revocation", at, closed, windows: await windows(), after: await list() };
    }
    if (op === "notice") {
      for (const tag of ["watch", "other"]) await show(tag, 1, 90000, until);
      reply({ initial: await list() });
      if (e.data.listen) await post(await apply());
      return;
    }
    if (op === "sync") return reply(await apply());
    throw Error("Unknown command");
  }
}

let witness, merchant;
const waitFor = async (fn) => {
  for (let i = 0; i < 150; i++) {
    if (fn()) return;
    await sleep(20);
  }
  throw Error("Missing local worker observation");
};
async function serve() {
  const server = http.createServer((req, res) => {
    res.setHeader("Cache-Control", "no-store");
    if (req.url === "/witness" && req.method === "POST") {
      let raw = "";
      req.on("data", (chunk) => {
        raw += chunk;
      });
      req.on("end", () => {
        witness = JSON.parse(raw);
        res.writeHead(204).end();
      });
      return;
    }
    if (req.url === "/changes" && merchant) {
      merchant.arrivals.push(Date.now());
      const perform = () => {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ tag: "watch", generation: 1, revoked: true }));
      };
      if (merchant.revoked) perform();
      else merchant.respond = perform;
      return;
    }
    if (req.url === "/end") {
      res.writeHead(200, { "Content-Type": "application/json" });
      return res.end(JSON.stringify({ generation: 1, total: 90000 }));
    }
    if (req.url === "/worker.js") {
      res.writeHead(200, { "Content-Type": "text/javascript" });
      return res.end(readList.toString() + "\n(" + worker.toString() + ")();");
    }
    if (req.url === "/") {
      res.writeHead(200, { "Content-Type": "text/html" });
      return res.end("<!doctype html><title>Local</title><script>" + readList.toString() + "</script>");
    }
    res.writeHead(404).end();
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  return server;
}

async function open(profile, origin, restore = false) {
  const ctx = await chromium.launchPersistentContext(profile, {
    executablePath: "/lab/chrome/chrome",
    headless: true,
    args: ["--disable-dev-shm-usage", "--disable-background-networking", "--no-first-run"],
  });
  const session = await ctx.newCDPSession(ctx.pages()[0]);
  await session.send("Browser.setPermission", {
    permission: { name: "notifications" },
    setting: "granted",
    origin,
  });
  const newPage = async () => {
    const next = await ctx.newPage();
    await next.goto(origin);
    return next;
  };
  const page = await newPage();
  if (!restore)
    await page.evaluate(async () => {
      await navigator.serviceWorker.register("/worker.js");
      await navigator.serviceWorker.ready;
    });
  await page.waitForFunction(
    async () => (await navigator.serviceWorker.getRegistration())?.active?.state === "activated",
    null,
    { timeout: 4000 },
  );
  assert.equal(await page.evaluate(() => Notification.permission), "granted");
  return { ctx, session, newPage, page };
}

async function send(page, op, properties = {}) {
  const result = await page.evaluate(
    async (payload) => {
      const reg = await navigator.serviceWorker.ready;
      const channel = new MessageChannel();
      const pending = new Promise((done, reject) => {
        const timer = setTimeout(() => reject(new Error("No worker reply")), 5000);
        channel.port1.onmessage = (e) => {
          clearTimeout(timer);
          done(e.data);
        };
      });
      reg.active.postMessage(payload, [channel.port2]);
      return pending;
    },
    { op, ...properties },
  );
  assert.ok(!result.error, result.error);
  return result;
}

const inspect = (page) => page.evaluate(async () => readList(await navigator.serviceWorker.ready));

async function race(profile, origin, amount, reason) {
  const { page, ctx } = await open(profile, origin);
  try {
    const until = Date.now() + (reason === "deadline" ? 600 : 30000);
    const { id, ...observed } = await send(page, "late", { amount, until, reason });
    const check = await inspect(page);
    const cleanup = await send(page, "cleanup");
    assert.deepEqual(cleanup.rows, []);
    return { browser: ctx.browser().version(), amount, reason, until, ...observed, check };
  } finally {
    await ctx.close();
  }
}

async function timed(profile, origin, mode) {
  let env = await open(profile, origin);
  witness = null;
  try {
    if (mode === "stopped") await env.session.send("ServiceWorker.enable");
    const browser = env.ctx.browser().version();
    const until = Date.now() + 1250;
    const { id, initial, at } = await send(env.page, "timer", { until });
    await env.page.close();
    const tabClosed = Date.now();
    if (mode === "stopped") await env.session.send("ServiceWorker.stopAllWorkers");
    if (mode === "restart") await env.ctx.close();
    const interrupted = Date.now();
    await sleep(Math.max(0, until + 350 - Date.now()));
    if (mode === "restart") env = await open(profile, origin, true);
    else env.page = await env.newPage();
    const pending = await inspect(env.page);
    const checked = Date.now();
    const outcome = witness;
    const { id: next, ...sweep } = await send(env.page, "sweep");
    const check = await inspect(env.page);
    return {
      browser,
      mode,
      until,
      at,
      initial,
      tabClosed,
      interrupted,
      checked,
      outcome,
      pending,
      newWorker: next !== id,
      sweep,
      check,
    };
  } finally {
    await env.ctx.close();
  }
}

async function revoke(profile, origin, mode) {
  const listen = mode !== "quiet";
  const { page, newPage, ctx, session } = await open(profile, origin);
  witness = null;
  merchant = { arrivals: [] };
  try {
    if (mode === "stopped") await session.send("ServiceWorker.enable");
    const until = Date.now() + 30000;
    const { id, initial, at } = await send(page, "notice", { until, listen });
    await page.close();
    const tabClosed = Date.now();
    if (listen) await waitFor(() => merchant.respond);
    if (mode === "stopped") await session.send("ServiceWorker.stopAllWorkers");
    const armed = Date.now();
    await sleep(90);
    const revoked = (merchant.revoked = Date.now());
    if (merchant.respond) merchant.respond();
    await sleep(450);
    const receiver = await newPage();
    const pending = await inspect(receiver);
    const checked = Date.now();
    const outcome = witness;
    const { id: next, ...sync } = await send(receiver, "sync");
    const check = await inspect(receiver);
    return {
      browser: ctx.browser().version(),
      mode,
      armed,
      until,
      initial,
      at,
      tabClosed,
      revoked,
      checked,
      outcome,
      arrivals: merchant.arrivals,
      pending,
      newWorker: next !== id,
      sync,
      check,
    };
  } finally {
    await ctx.close();
    merchant = null;
  }
}

(async () => {
  const server = await serve();
  try {
    const origin = "http://127.0.0.1:" + server.address().port;
    const timeouts = [],
      revocations = [],
      races = [];
    for (let n = 0; n < 3; n++) {
      const order = (values) => (n === 1 ? values.reverse() : values);
      for (const reason of order(["revoke", "deadline"])) {
        for (const amount of order([90000, 87000])) {
          races.push(await race("/tmp/race" + n + reason + amount, origin, amount, reason));
        }
      }
      for (const mode of order(["active", "stopped", "restart"])) {
        timeouts.push(await timed("/tmp/timer" + n + mode, origin, mode));
      }
      for (const mode of order(["listen", "quiet", "stopped"])) {
        revocations.push(await revoke("/tmp/early" + n + mode, origin, mode));
      }
    }
    console.log(JSON.stringify({ playwright, races, timeouts, revocations }));
  } finally {
    server.closeAllConnections();
    server.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
