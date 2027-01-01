"use strict";
// A synthetic seller generates the same timed releases for both isolated arms.
const fs = require("node:fs");
const { AsyncLocalStorage } = require("node:async_hooks");
const account = new AsyncLocalStorage();
const assert = require("node:assert/strict");
const { execFileSync, spawnSync } = require("node:child_process");

const { createHash } = require("node:crypto");
const queue = require("/lab/queueonce.cjs");
const cast = require("/lab/readycast.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const python = "/usr/bin/python3";
const codes = [
  "OW-A",
  "OW-B",
  ...Array.from(
    { length: 62 },
    (_, i) => "OW-" + String(i + 3).padStart(2, "0"),
  ),
];
const market = {
  shop: "shop",
  zone: "north",
  block: "single-taxed",
  codes,
  until: Date.now() + 180000,
};
const caps = [100000, 99999, 95000, 90000];
const path = [
  [120000, 100000],
  [100000, 100000],
  [99999, 100000],
  [96000, 90000],
  [102000, 90000],
  [95000, 91000],
  [94000, 91000],
  [130000, 91000],
  [94000, 90000],
  [null, 100000],
  [90000, 89000],
  [125000, 89000],
  [94000, 101000],
  [120000, 91000],
  [100000, 90000],
  [99500, 90000],
];
const read = (p) => JSON.parse(fs.readFileSync(p));
function write(p, v) {
  fs.writeFileSync(p + ".next", JSON.stringify(v));
  fs.renameSync(p + ".next", p);
}
function seller(previous, current, zone = "north") {
  assert.equal(account.getStore(), undefined);
  const query = JSON.stringify([market.until, previous, current, zone]);
  const answer = execFileSync(
    python,
    ["-I", "-B", "-S", "/lab/seller.py", query],
    { env: {}, stdio: ["ignore", "pipe", "inherit"], timeout: 4000 },
  );
  return JSON.parse(answer).map((s) => Buffer.from(s, "base64"));
}
function publish(d, at, active = true, guard = "subscription1") {
  const now = Date.now();
  const row = {
    sku: d.sku,
    state: active ? "active" : "revoked",
    receivedAt: now,
    until: market.until,
    cost: 25,
    hint: { reviewAt: at },
  };
  write(d.file, { format: "OfferWatch-Recheck-1", watches: [row] });
  write(d.profile, {
    sku: d.sku,
    guard,
    active,
    receivedAt: now,
    cap: caps[d.id - 1],
  });
}
async function open(id) {
  const dir = "/tmp/device" + id;
  fs.mkdirSync(dir, { mode: 0o700 });
  const d = {
    id,
    dir,
    sku: id === 4 ? "OW-B" : "OW-A",
    file: dir + "/w.json",
    profile: dir + "/prefs.json",
    name: "prices" + id,
  };
  publish(d, Date.now());
  const cfg = { mcp: { servers: { [d.name]: queue.server(d.file) } } };
  const { createSessionMcpRuntime } = await import(entry);
  d.rt = await createSessionMcpRuntime({
    sessionId: "readycast-" + id,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  const catalog = await d.rt.getCatalog();
  assert.deepEqual(catalog.tools, []);
  assert.deepEqual(Object.keys(catalog.servers), [d.name]);
  assert.deepEqual(
    (await d.rt.listResources(d.name, {})).map((r) => r.uri),
    [queue.uri],
  );
  return d;
}
async function stop(d) {
  await d.rt.dispose();
  await d.rt.joinCleanup?.();
}

const stamp = () => Number(process.hrtime.bigint() / 1000n);
const children = new Set();
globalThis.addWorker = (child) => {
  children.add(child);
  child.once("close", () => children.delete(child));
};
function memory() {
  let total = 0;
  for (const child of children) {
    const stats = fs.readFileSync(
      "/proc/" + child.pid + "/smaps_rollup",
      "utf8",
    );
    total += Number(stats.match(/^Pss:\s+(\d+) kB/m)[1]);
  }
  return [children.size, total];
}
const operations = new Map();
globalThis.observeQueue = async (cfg, input, signal, invoke) => {
  const id = account.getStore();
  assert.ok(id && cfg.db.startsWith("/tmp/device" + id + "/"));
  const entries = operations.get(id);
  const t = stamp();
  const result = await invoke(cfg, input, signal);
  entries.push([input.op, t, stamp(), result.state]);
  return result;
};
function observer(d, feed, db, worker) {
  const follower = cast.follow(feed, d.sku, "shop-north-v1");
  return (revision, cutoff) =>
    account.run(d.id, async () => {
      const rec = {
        id: d.id,
        begin: stamp(),
        events: [],
        callback: null,
        emitted: false,
      };
      operations.set(d.id, rec.events);
      const rt = {
        async readResource(name, uri) {
          const t = stamp();
          assert.equal(account.getStore(), d.id);
          assert.equal(name, d.name);
          assert.equal(uri, queue.uri);
          const res = await d.rt.readResource(name, uri);
          const end = stamp();
          const payload = JSON.parse(res.contents[0].text);
          assert.deepEqual(payload, {
            state: "ready",
            items: [{ sku: d.sku }],
          });
          rec.events.push(["read", t, end, "ready"]);
          return res;
        },
      };
      const decision = await follower.review(
        rt,
        d.file,
        db,
        {
          current(sku) {
            assert.equal(account.getStore(), d.id);
            assert.equal(sku, d.sku);
            return read(d.profile);
          },
          onDisplay(req, offer) {
            const pref = read(d.profile);
            const info = feed.status();
            assert.equal(account.getStore(), d.id);
            assert.equal(req.sku, d.sku);
            assert.equal(req.event, "shop-north-v1-" + revision);
            assert.ok(
              !req.signal.aborted && Date.now() < req.until && pref.active,
            );
            assert.equal(offer.revision, revision);
            assert.equal(info.revision, revision);
            assert.equal(rec.callback, null);
            assert.ok(offer.total !== null && offer.total <= pref.cap);
            const attempt = stamp();
            rec.callback = [attempt, offer.total];
            if (cutoff !== null && attempt >= cutoff) return;
            rec.emitted = true;
          },
        },
        { name: d.name, account: worker, timeoutMs: 5000, ttlMs: 2300 },
      );
      rec.end = stamp();
      rec.result = decision.state;
      rec.repeat = (
        await follower.review(
          rt,
          d.file,
          db,
          {
            current() {
              return read(d.profile);
            },
            onDisplay() {
              assert.fail("duplicate");
            },
          },
          { name: d.name, account: worker },
        )
      ).state;
      return rec;
    });
}
async function measure(devices, arm, deadline) {
  assert.equal(children.size, 0);
  const dbs = devices.map(
    (d) => d.dir + "/" + arm + "-" + (deadline ?? "trace") + ".sqlite",
  );
  const start = stamp();
  const [reader, ...workers] = await Promise.all([
    ["both", "reader"].includes(arm) ? cast.openReader() : undefined,
    ...devices.map((d, i) =>
      ["both", "ledger"].includes(arm)
        ? account.run(d.id, () => cast.openAccount(d.file, dbs[i]))
        : undefined,
    ),
  ]);
  const feed = cast.create(market, { reader });
  const actions = devices.map((d, i) => observer(d, feed, dbs[i], workers[i]));
  const prepared = stamp();
  const rows = [];
  try {
    let previous = null;
    const prices =
      deadline === null
        ? path
        : Array.from({ length: 6 }, (_, i) =>
            i % 2 ? [89000, 89000] : [120000, 120000],
          );
    for (const [i, price] of prices.entries()) {
      const revision = i + 1;
      const begin = stamp();
      const at = Date.now();
      const current = [revision, at, ...price];
      const packet = seller(previous, current)[1];
      previous = current;
      const received = stamp();
      const cutoff = deadline === null ? null : received + deadline * 1000;
      const state = await feed.push(packet);
      const decoded = stamp();
      assert.deepEqual(state, { state: "ready", revision, at, count: 1 });
      for (const d of devices) {
        const third = deadline === null && d.id === 3;
        publish(
          d,
          at,
          !third || ![5, 6].includes(revision),
          third && revision >= 7 ? "subscription2" : "subscription1",
        );
      }
      const filed = stamp();
      const results = await Promise.all(
        actions.map((action) => action(revision, cutoff)),
      );
      const end = stamp();
      rows.push({
        revision,
        price,
        at,
        bytes: packet.length,
        begin,
        received,
        decoded,
        filed,
        results,
        end,
      });
    }
    return { arm, deadline, start, prepared, memory: memory(), rows };
  } finally {
    feed.disconnect();
    await Promise.all([reader, ...workers].map((w) => w?.close()));
    assert.equal(children.size, 0);
  }
}
async function trial() {
  process.umask(0o077);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(fs.existsSync("/tmp/config.json"), false);
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  const trace = {
    interfaces,
    openclaw: JSON.parse(fs.readFileSync(root + "/package.json")).version,
    node: process.versions.node,
    python: spawnSync(python, ["-V"], { env: {}, encoding: "utf8" })
      .stdout.trim()
      .split(" ")[1],
    entry: createHash("sha256").update(fs.readFileSync(entry)).digest("hex"),
    tools: 0,
    model_calls: 0,
    sent: 0,
    until: market.until,
  };
  fs.writeFileSync(
    "/tmp/config.json",
    JSON.stringify({ mcp: { servers: {} } }),
  );
  const devices = await Promise.all([1, 2, 3, 4].map(open));
  try {
    trace.sessions = devices.length;
    const mode = process.argv[2];
    const rev = (items) => (mode === "repeat" ? items.reverse() : items);
    trace.mode = mode;
    trace.runs = [];
    const arms = ["start", "reader", "ledger", "both"];
    for (const arm of rev(mode === "probe" ? ["both"] : arms)) {
      trace.runs.push(await measure(devices, arm, null));
    }
    trace.races = [];
    if (mode !== "probe") {
      for (const ms of rev([100, 250, 500]))
        for (const arm of rev(["start", "both"])) {
          trace.races.push(await measure(devices, arm, ms));
        }
    }
    return trace;
  } finally {
    await Promise.all(devices.map(stop));
  }
}
trial()
  .then((value) => {
    process.stdout.write(JSON.stringify(value) + "\n", () => process.exit(0));
  })
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
