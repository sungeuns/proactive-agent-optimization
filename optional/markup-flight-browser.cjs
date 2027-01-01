"use strict";
// The seller serves one public SKU and delivery scope. Each synthetic
// subscription uses a separate socket. No subscription ID reaches the store.
const assert = require("node:assert/strict");
const { readFileSync, mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { get } = require("node:http");
const { setTimeout: delay } = require("node:timers/promises");
const {
  gateway,
  shopSession,
  digest,
  presets,
  end,
} = require("./markup-live-browser.cjs");
const { wake } = require("./markup-flight-agent.cjs");

const cases = {
  postage: "HL",
  price: "HP",
  missed: "HL",
  stable: "LL",
  ended: "LH",
  clear: "HL",
  withdraw: "HL",
  rush: "HL",
  late: "HL",
  never: "HH",
};
const methods = ["solo", "join", "version", "batch"];
const route = "watch/public/LEAD-B/KR-guest-1.json";
const clock = () => Number(process.hrtime.bigint() / 1000n);

function schedule(run) {
  assert(["first", "repeat"].includes(run));
  const rows = Object.keys(cases).flatMap((name, index) =>
    methods.map((_, i) => ({
      name,
      method: methods[(i + index) % methods.length],
    })),
  );
  return run === "first" ? rows : rows.reverse();
}
function enrollment(name) {
  return Array.from({ length: 24 }, (_, id) => ({
    sku: "LEAD-B",
    limit: name === "rush" || id % 8 === 0 ? 100000 : 99999,
    allowed: true,
    checked: null,
    sent: false,
  }));
}
function reads(method, pending, changed, n) {
  assert(methods.includes(method) && n > 0);
  if (method === "solo") return n;
  if (pending && (method === "join" || (method === "version" && !changed)))
    return 0;
  return 1;
}
function watchRequest(url, elapsed) {
  return new Promise((resolve, reject) => {
    let port;
    const req = get(url, { agent: false }, (res) => {
      let data = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => {
        data += chunk;
      });
      res.on("error", reject);
      res.on("end", () => {
        try {
          assert.equal(res.statusCode, 200);
          assert(data.length < 256 && res.complete && port);
          resolve({ offer: JSON.parse(data), received: elapsed(), port });
        } catch (e) {
          reject(e);
        }
      });
    });
    req.once("socket", (socket) =>
      socket.once("connect", () => {
        port = socket.localPort;
      }),
    );
    req.setTimeout(30000, () => req.destroy(Error("Stalled price reader")));
    req.on("error", reject);
  });
}
function reply(r, quote) {
  r.res.setHeader("Content-Type", "application/json");
  r.res.end(JSON.stringify(quote));
}
async function workers(ask, op, n) {
  const rows = [];
  while (n > 0) {
    const count = Math.min(n, 12);
    const result = await ask({ op, n: count });
    const group = op === "cart" ? result.carts : result.quotes;
    assert.equal(group.length, count);
    rows.push(...group);
    n -= count;
  }
  return rows;
}
async function setPrice(ask, code) {
  const [unit, shipping, fee] = presets[code];
  const state = await ask({ op: "set", unit, shipping, fee });
  assert.deepEqual(
    [state.unit, state.shipping, state.fee],
    [unit, shipping, 0],
  );
  return state.unit + "/" + state.version;
}
function waitFor(incoming, count) {
  return new Promise((resolve, reject) => {
    if (incoming.length === count) return resolve();
    const timer = setTimeout(
      () => reject(Error("Missing price requests")),
      15000,
    );
    incoming.wake = () => {
      if (incoming.length === count) {
        clearTimeout(timer);
        resolve();
      }
    };
  });
}

function storageKey({ name, method, trial }) {
  return name + "/" + (trial ?? method);
}

async function publicPrices(ask, home, observe, page, row) {
  const { name, method } = row;
  const [before, after] = cases[name];
  await page.evaluate(wake, storageKey(row));
  const previous = await setPrice(ask, before);
  const incoming = [];
  let start = 0;
  const elapsed = () => clock() - start;
  const handle = () => {
    throw Error("Invalid route");
  };
  handle.serve = ({ route: url, req, res }) => {
    assert.equal(url, route);
    assert(!req.headers.cookie && !req.headers.authorization);
    incoming.push({ res, port: req.socket.remotePort, time: elapsed() });
    incoming.wake?.();
  };
  const url = home + route;
  await observe(handle, async () => {
    const lead = watchRequest(url, elapsed);
    await waitFor(incoming, 1);
    const leader = incoming.shift();
    row.oldStart = clock();
    row.old = await ask({ op: "quote" });
    row.oldReady = clock();
    let pending = true;
    const release = () => {
      assert(pending);
      row.release = clock();
      pending = false;
      reply(leader, row.old);
    };
    if (name === "clear") {
      release();
      assert.deepEqual((await lead).offer, row.old);
    }
    const current = await setPrice(ask, after);
    row.updated = clock();
    const published = name === "missed" ? previous : current;
    row.changed = published !== previous;
    [row.probe] = await workers(ask, "cart", 1);
    row.probed = clock();
    do start = clock();
    while (start <= row.probed);
    for (const field of ["oldStart", "oldReady", "updated", "probed"])
      row[field] -= start;
    const clients = Promise.all(
      Array.from({ length: 24 }, () => watchRequest(url, elapsed)),
    );
    await waitFor(incoming, 24);
    row.withdrawn = name === "withdraw" ? [0, 8, 16] : [];
    if (row.withdrawn.length)
      await page.evaluate((ids) => window.watch.withdraw(ids), row.withdrawn);
    row.dispatch = elapsed();
    const n = reads(method, pending, row.changed, incoming.length);
    if (pending) release();
    row.release -= start;
    row.quotes = await workers(ask, "quotes", n);
    row.ready = elapsed();
    const byPort = new Map();
    incoming.forEach((req, i) => {
      byPort.set(req.port, req.time);
      reply(req, n === 0 ? row.old : row.quotes[i % n]);
    });
    assert.equal(byPort.size, 24);
    const results = await clients;
    assert.deepEqual((await lead).offer, row.old);
    row.arrivals = results.map((r) => byPort.get(r.port));
    row.received = results.map((r) => r.received);
    row.offers = results.map((r) => r.offer);
    assert(row.arrivals.every((a) => a > 0 && a <= row.dispatch));
  });
  row.checks = await page.evaluate((o) => window.watch.choose(o), row.offers);
  row.cartAt = elapsed();
  return elapsed;
}
async function measure(ask, home, observe, page, row, run) {
  const elapsed = await publicPrices(ask, home, observe, page, row);
  if (row.size) {
    assert.equal(row.checks.length, 24);
    if (run === "repeat") row.checks.reverse();
    row.groups = [];
    row.batches = [];
    row.carts = [];
    for (let i = 0; i < row.checks.length; i += 4) {
      row.carts.push(...(await workers(ask, "cart", 4)));
      row.batches.push(elapsed());
      if ((i + 4) % row.size === 0) {
        const group = { checks: row.checks.slice(i + 4 - row.size, i + 4) };
        await deliver(page, name, group, elapsed, row.carts.slice(-row.size));
        row.groups.push(group);
      }
    }
    row.done = elapsed();
    return;
  }
  row.carts = await workers(ask, "cart", row.checks.length);
  await deliver(page, name, row, elapsed, row.carts);
}
async function deliver(page, name, row, elapsed, carts) {
  const messages = await page.evaluate((input) => window.watch.confirm(input), {
    ids: row.checks,
    carts,
  });
  Object.assign(row, {
    send: null,
    receipt: null,
    insert: null,
    ack: null,
    screens: [],
  });
  row.done = elapsed();
  if (!messages.length || row.done >= end) return;
  row.send = row.done;
  if (name === "late")
    while (elapsed() < end) await delay(Math.ceil((end - elapsed()) / 1000));
  row.receipt = elapsed();
  if (row.receipt >= end) return;
  const inbox = structuredClone(messages);
  row.insert = elapsed();
  if (row.insert >= end) return;
  row.screens = await page.evaluate((m) => window.watch.show(m), inbox);
  row.ack = elapsed();
  assert.deepEqual(
    row.screens,
    inbox.map(({ id, sku, total }) => ({
      id,
      text: sku + " " + total,
      visible: true,
    })),
  );
}

async function experiment(run, rush = false) {
  assert(["first", "repeat"].includes(run));
  const rows = rush
    ? (run === "first" ? [24, 12, 4, 4, 12, 24] : [4, 12, 24, 24, 12, 4]).map(
        (size, trial) => ({ name: "rush", method: "batch", size, trial }),
      )
    : schedule(run);
  const plan_sha256 = digest(
    readFileSync(
      path.join(
        __dirname,
        "..",
        "research",
        rush ? "markup-flight-rush-plan.ko.md" : "markup-flight-plan.ko.md",
      ),
    ),
  );
  return shopSession((ask) =>
    gateway(async (home, observe) => {
      const browser = await restarted(
        home,
        rows,
        (row) => enrollment(row.name),
        async (page, row) => {
          await measure(ask, home, observe, page, row, run);
          console.error(
            run,
            row.name,
            row.method,
            row.quotes.length + 1,
            row.carts.length,
            row.size
              ? [row.size, row.groups.map((g) => g.ack)]
              : row.screens.length,
            row.ack ?? row.done,
          );
        },
      );
      const stop = await ask({ op: "stop" });
      assert.deepEqual(stop, {
        orders: 0,
        cartCount: rows.reduce((n, r) => n + 1 + r.carts.length, 0),
        quoteCount: rows.reduce((n, r) => n + 1 + r.quotes.length, 0),
      });
      return {
        run,
        browser,
        plan_sha256,
        end,
        enrollments: 24 * rows.length,
        rows,
        ...stop,
      };
    }),
  );
}

async function restarted(home, rows, enroll, visit) {
  const { chromium } = require("playwright");
  const profile = mkdtempSync(path.join(tmpdir(), "ow-flight-"));
  let browser;
  const stored = Object.fromEntries(
    rows.map((row) => [storageKey(row), JSON.stringify(enroll(row))]),
  );
  assert.equal(Object.keys(stored).length, rows.length);
  try {
    for (const enrolling of [true, false]) {
      const context = await chromium.launchPersistentContext(profile, {
        locale: "ko-KR",
        viewport: { width: 1024, height: 940 },
        args: ["--disable-gpu"],
        serviceWorkers: "block",
      });
      const process = context.browser();
      try {
        browser ??= process.version();
        assert.equal(browser, process.version());
        await context.route("**/*", (r) =>
          r.request().url() === home ? r.continue() : r.abort(),
        );
        const page = context.pages()[0] || (await context.newPage());
        await page.goto(home);
        if (enrolling)
          await page.evaluate((all) => {
            for (const [key, value] of Object.entries(all))
              localStorage.setItem(key, value);
          }, stored);
        assert.deepEqual(
          await page.evaluate(() => ({ ...localStorage })),
          stored,
        );
        if (!enrolling) for (const row of rows) await visit(page, row);
      } finally {
        await context.close();
        assert(!process.isConnected());
      }
    }
  } finally {
    rmSync(profile, { recursive: true, force: true });
  }
  return browser;
}
if (require.main === module) {
  const rush = process.argv[3] === "--rush";
  assert.equal(process.argv.length, rush ? 4 : 3);
  experiment(process.argv[2], rush)
    .then((data) => console.log(JSON.stringify(data)))
    .catch((err) => {
      console.error(err);
      process.exitCode = 1;
    });
}
module.exports = {
  reads,
  enrollment,
  schedule,
  workers,
  publicPrices,
  restarted,
  setPrice,
};
