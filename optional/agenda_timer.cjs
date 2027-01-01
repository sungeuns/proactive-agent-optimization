"use strict";
const assert = require("node:assert/strict");
const os = require("node:os"),
  fs = require("node:fs");
const { chromium } = require("/lab/pw");
const playwright = require("/lab/pw/package.json").version;
assert.equal(process.cwd(), "/tmp");
assert.equal(process.env.HOME, "/tmp");
assert.ok(
  !process.env.DISPLAY &&
    !process.env.WAYLAND_DISPLAY &&
    !process.env.DBUS_SESSION_BUS_ADDRESS,
);
assert.ok(
  Object.values(os.networkInterfaces())
    .flat()
    .every((iface) => iface.internal),
);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const until = (ms) => sleep(Math.max(ms - Date.now(), 0));
async function open(profile, paths) {
  return chromium.launchPersistentContext(profile, {
    executablePath: "/lab/chrome/chrome",
    headless: true,
    ignoreDefaultArgs: ["--disable-extensions"],
    args: [
      "--disable-dev-shm-usage",
      "--disable-background-networking",
      "--no-first-run",
      "--disable-extensions-except=" + paths,
      "--load-extension=" + paths,
    ],
  });
}
const methods = [
  "patch",
  "rebuild",
  "bucket",
  "startup",
  "recover",
  "claim",
  "init",
  "memory",
];
function service(method) {
  const storage = chrome.storage.local,
    alarms = chrome.alarms;
  const boot = crypto.randomUUID(),
    timers = [];
  let seq = 0;
  function stamp(type, key = "", scheduled = 0) {
    const n = seq++;
    return storage.set({
      [boot + "_" + n]: [boot, n, type, Date.now(), key, scheduled],
    });
  }
  const ready = stamp("load");
  const item = method === "patch" || method === "rebuild";
  function requests(rows) {
    if (item) return rows.map(([i, t]) => ["i" + i, t]);
    return [...new Set(rows.map((r) => r[1]))]
      .sort((a, b) => a - b)
      .map((t, i) => ["b" + i, t]);
  }
  async function install(rows, old = null) {
    const cleared = [],
      rejected = [];
    let calls = 0,
      clears = 0;
    async function add(name, when) {
      calls++;
      if (method === "memory") {
        timers.push(
          setTimeout(() => stamp("fire", name, when), when - Date.now()),
        );
      } else {
        try {
          await alarms.create(name, { when });
        } catch (e) {
          if (
            e.message !==
            "An extension cannot have more than 500 active alarms."
          )
            throw e;
          rejected.push(name);
        }
      }
    }
    if (old && method === "patch") {
      const live = new Map(rows.map(([i, t]) => [i, t]));
      // Reschedule changed names first while the original array is full.
      for (const [i, t] of old)
        if (live.has(i) && live.get(i) !== t) await add("i" + i, live.get(i));
      for (const [i] of old)
        if (!live.has(i)) {
          clears++;
          if (await alarms.clear("i" + i)) cleared.push(i);
        }
    } else {
      if (old) {
        if (method === "memory") timers.splice(0).forEach(clearTimeout);
        else {
          clears++;
          await alarms.clearAll();
        }
      }
      for (const [key, t] of requests(rows)) await add(key, t);
    }
    return {
      calls,
      clears,
      rejected,
      cleared,
      remaining: (await alarms.getAll()).length,
    };
  }
  globalThis.arm = async (old, rows) => {
    await ready;
    const start = Date.now();
    await storage.set({ rows: old });
    const before = await install(old);
    await storage.set({ rows });
    const after = await install(rows, old);
    const end = Date.now();
    return { boot, start, end, before, after };
  };
  // Serialize local claims before releasing a wave. The fixture has a single schedule revision.
  let tail = Promise.resolve();
  function dispatch(kind, name, when) {
    if (method !== "claim") return stamp(kind, name, when);
    stamp("try", kind, when);
    tail = tail.then(async () => {
      const key = "spent" + when;
      const got = await storage.get([key, "rows"]);
      const now = Date.now();
      if (got[key]) return stamp("duplicate", name, when);
      if (!got.rows.some((r) => r[1] === when && when <= now && now < r[2]))
        return stamp("blocked", name, when);
      await storage.set({ [key]: true });
      await stamp(kind, name, when);
    });
    return tail;
  }
  let recovering = null;
  function recover() {
    return (recovering ??= (async () => {
      const { rows } = await storage.get("rows");
      if (!rows) return;
      const entries = await alarms.getAll();
      await stamp("repair", "", entries.length);
      for (const [name, when] of requests(rows)) {
        if (entries.some((a) => a.name === name && a.scheduledTime === when))
          continue;
        if (Date.now() >= when) {
          if (rows.some((r) => r[1] === when && r[2] > Date.now()))
            await dispatch("catch", name, when);
        } else await alarms.create(name, { when });
      }
    })());
  }
  chrome.runtime.onInstalled.addListener((d) => {
    stamp("install", d.reason);
    if (method === "init") recover();
  });
  chrome.runtime.onStartup.addListener(() => {
    stamp("startup");
    if (method === "startup" || method === "init") recover();
  });
  chrome.alarms.onAlarm.addListener((a) =>
    dispatch("fire", a.name, a.scheduledTime),
  );
  if (method === "recover" || method === "claim") recover();
}
const paths = {};
for (const m of methods) {
  const dir = (paths[m] = "/tmp/" + m);
  fs.mkdirSync(dir);
  fs.writeFileSync(
    dir + "/manifest.json",
    JSON.stringify({
      name: m,
      version: "1.0",
      manifest_version: 3,
      permissions: ["alarms", "storage"],
      background: { service_worker: "worker.js" },
    }),
  );
  fs.writeFileSync(
    dir + "/worker.js",
    "(" + service.toString() + ")(" + JSON.stringify(m) + ");",
  );
  fs.writeFileSync(dir + "/read.html", "<!DOCTYPE html><title>read</title>");
}
async function trial(name, round, lead = 3000) {
  const profile = "/tmp/test-" + name + round;
  const order = round % 2 ? [...methods].reverse() : methods;
  const folders = order.map((m) => paths[m]).join(",");
  let ctx = await open(profile, folders);
  const version = ctx.browser().version();
  try {
    for (
      let i = 0;
      i < 120 && ctx.serviceWorkers().length < methods.length;
      i++
    )
      await sleep(30);
    const workers = ctx.serviceWorkers();
    assert.equal(workers.length, methods.length);
    const mapped = Object.fromEntries(
      await Promise.all(
        workers.map(async (w) => [
          await w.evaluate(() => chrome.runtime.getManifest().name),
          w,
        ]),
      ),
    );
    assert.deepEqual(Object.keys(mapped).sort(), [...methods].sort());
    const t = Date.now() + lead,
      old = [],
      rows = [];
    for (let i = 0; i < 600; i++) {
      const kind = i % 6;
      const initial = t + (kind >= 4 ? 2400 : 0);
      old.push([i, initial, initial + 5000]);
      if (!kind) continue;
      const due = t + (kind === 1 ? 1200 : kind === 5 ? 2400 : 0);
      rows.push([i, due, due + (Math.floor(i / 6) % 2 === 0 ? 500 : 5000)]);
    }
    const result = { version, name, round, t, lead, arms: {} };
    await Promise.all(
      order.map(async (m) => {
        const w = mapped[m];
        result.arms[m] = await w.evaluate(
          ([old, rows]) => arm(old, rows),
          [old, rows],
        );
      }),
    );
    if (name === "stop" || name === "long" || name === "twice") {
      const session = await ctx.newCDPSession(ctx.pages()[0]);
      await session.send("ServiceWorker.enable");
      await session.send("ServiceWorker.stopAllWorkers");
      result.closed = Date.now();
      if (name === "twice") {
        await until(t + 850);
        await session.send("ServiceWorker.stopAllWorkers");
        result.stoppedAgain = Date.now();
      }
    } else if (name !== "stay") {
      await ctx.close();
      result.closed = Date.now();
      await until(
        t + { before: -1450, mid: 640, late: 2720, over: 7600 }[name],
      );
      result.relaunch = Date.now();
      ctx = await open(profile, folders);
      result.open = Date.now();
    }
    await until(t + (name === "over" ? 8950 : 4400));
    result.inspect = Date.now();
    for (const m of order) {
      const p = await ctx.newPage();
      await p.goto(new URL("read.html", mapped[m].url()).href);
      const { events, exact, pending } = await p.evaluate(async (rows) => {
        const { rows: saved, ...log } = await chrome.storage.local.get(null);
        return {
          events: Object.values(log).filter(Array.isArray),
          exact: JSON.stringify(rows) === JSON.stringify(saved),
          pending: (await chrome.alarms.getAll()).length,
        };
      }, rows);
      assert.ok(exact);
      const rec = result.arms[m];
      const boots = [rec.boot];
      delete rec.boot;
      rec.events = events
        .sort((a, b) => a[3] - b[3] || a[1] - b[1])
        .map(([id, ...rest]) => {
          if (!boots.includes(id)) boots.push(id);
          return [boots.indexOf(id), ...rest];
        });
      rec.pending = pending;
      await p.close();
    }
    console.error(
      name,
      round,
      result.open ? result.open - t : "",
      order
        .map(
          (m) =>
            m +
            "=" +
            result.arms[m].events.filter(
              (r) => r[2] === "fire" || r[2] === "catch",
            ).length,
        )
        .join(" "),
    );
    return result;
  } finally {
    await ctx.close();
  }
}
// Exploratory follow-up with no identical starts. The next alarm uses an ordered cursor.
function spreadWorker(q) {
  const store = chrome.storage.local,
    alarms = chrome.alarms,
    id = crypto.randomUUID();
  let n = 0;
  chrome.alarms.onAlarm.addListener(async (a) => {
    const at = Date.now();
    const { t } = await store.get("t");
    const seen = Date.now();
    let first = Number(a.name),
      last = first;
    if (!q) {
      last = Math.min(599, Math.floor((seen - t) / 5));
      if (last < 599)
        await alarms.create(String(last + 1), { when: t + 5 * (last + 1) });
    } else last = Math.min(599, Math.floor((a.scheduledTime - t) / 5));
    await store.set({
      [id + "_" + n++]: [id, first, last, a.scheduledTime, at, seen],
    });
  });
  globalThis.register = async (t) => {
    await store.set({ t });
    let attempted = 0,
      rejected = 0,
      prior = -1;
    for (let i = 0; i < 600; i++) {
      const offset = q ? Math.ceil((i * 5) / q) * q : 0;
      if (prior === offset) continue;
      prior = offset;
      attempted++;
      try {
        await alarms.create(String(i), { when: t + offset });
      } catch (e) {
        if (
          e.message !== "An extension cannot have more than 500 active alarms."
        )
          throw e;
        rejected++;
      }
    }
    return {
      attempted,
      rejected,
      end: Date.now(),
      registered: (await alarms.getAll()).length,
      id,
    };
  };
}
async function spread() {
  const root = "/tmp/spacing";
  const choices = [1, 100, 1000, 0];
  for (const q of choices) {
    const dir = root + q;
    fs.mkdirSync(dir);
    fs.writeFileSync(
      dir + "/manifest.json",
      JSON.stringify({
        name: "q" + q,
        version: "1.0",
        manifest_version: 3,
        permissions: ["alarms", "storage"],
        background: { service_worker: "worker.js" },
      }),
    );
    fs.writeFileSync(
      dir + "/worker.js",
      "(" + spreadWorker.toString() + ")(" + q + ");",
    );
    fs.writeFileSync(dir + "/read.html", "<!DOCTYPE html><title>read</title>");
  }
  const rows = [];
  for (const stop of [false, true]) {
    const order = stop ? choices.toReversed() : choices;
    const ctx = await open(
      root + "-profile" + stop,
      order.map((q) => root + q).join(","),
    );
    try {
      for (
        let i = 0;
        i < 100 && ctx.serviceWorkers().length < choices.length;
        i++
      )
        await sleep(40);
      const workers = ctx.serviceWorkers();
      assert.equal(workers.length, 4);
      const t = Date.now() + 2000;
      const row = { stop, t, arms: {}, version: ctx.browser().version() };
      const urls = {};
      await Promise.all(
        workers.map(async (w) => {
          const method = await w.evaluate(
            () => chrome.runtime.getManifest().name,
          );
          row.arms[method] = await w.evaluate((t) => register(t), t);
          urls[method] = new URL("read.html", w.url()).href;
        }),
      );
      if (stop) {
        const session = await ctx.newCDPSession(ctx.pages()[0]);
        await session.send("ServiceWorker.enable");
        await session.send("ServiceWorker.stopAllWorkers");
      }
      row.armed = Date.now();
      await until(t + 4300);
      row.inspect = Date.now();
      for (const method of Object.keys(urls)) {
        const p = await ctx.newPage();
        await p.goto(urls[method]);
        const { events, pending } = await p.evaluate(async () => {
          const { t, ...log } = await chrome.storage.local.get(null);
          return {
            events: Object.values(log),
            pending: (await chrome.alarms.getAll()).length,
          };
        });
        const a = row.arms[method];
        a.receipts = events
          .map(([boot, ...r]) => [Number(boot !== a.id), ...r])
          .sort((a, b) => a[1] - b[1]);
        a.pending = pending;
        delete a.id;
        await p.close();
      }
      rows.push(row);
    } finally {
      await ctx.close();
    }
  }
  console.log(JSON.stringify({ playwright, rows }));
}
(async () => {
  if (process.argv[2] === "--spread") return spread();
  const rows = [];
  const modes = ["stay", "stop", "twice", "before", "mid", "late", "over"];
  for (const round of [0, 1])
    for (const name of round ? modes.toReversed() : modes)
      rows.push(await trial(name, round));
  rows.push(await trial("long", 0, 34000));
  console.log(JSON.stringify({ playwright, rows }));
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
