"use strict";
// A synthetic seller generates the same timed releases for both isolated arms.
const fs = require("node:fs");
const { AsyncLocalStorage } = require("node:async_hooks");
const account = new AsyncLocalStorage();
const assert = require("node:assert/strict");
const { execFileSync, spawnSync } = require("node:child_process");
const { setTimeout: delay } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const queue = require("/lab/queueonce.cjs");
const cast = require("/lab/pricecast.cjs");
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
    sessionId: "pricecast-" + id,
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
function actor(d, source, kind, stats, before) {
  const follower = cast.follow(source, d.sku, "shop-north-v1");
  const db = d.dir + "/" + kind + ".sqlite";
  const runtime = {
    async readResource(name, uri) {
      assert.equal(account.getStore(), d.id);
      assert.equal(name, d.name);
      assert.equal(uri, queue.uri);
      stats.reads++;
      before?.(stats.reads);
      const result = await d.rt.readResource(name, uri);
      const body = JSON.parse(result.contents[0].text);
      const record = read(d.profile);
      assert.deepEqual(body, {
        state: "ready",
        items: record.active ? [{ sku: d.sku }] : [],
      });
      return result;
    },
  };
  return () =>
    account.run(d.id, () =>
      follower.review(
        runtime,
        d.file,
        db,
        {
          current(sku) {
            assert.equal(account.getStore(), d.id);
            assert.equal(sku, d.sku);
            return read(d.profile);
          },
          onDisplay(req, decision) {
            assert.equal(account.getStore(), d.id);
            const p = read(d.profile);
            const live = source.status();
            assert.ok(
              !req.signal.aborted && Date.now() < req.until && p.active,
            );
            assert.equal(req.sku, d.sku);
            assert.equal(req.event, "shop-north-v1-" + decision.revision);
            assert.equal(live.revision, decision.revision);
            assert.ok(decision.total <= p.cap);
            stats.shown.push([
              decision.revision,
              d.id,
              decision.total,
              Date.now() - live.at,
            ]);
          },
        },
        { name: d.name, ttlMs: 2300, timeoutMs: 5000 },
      ),
    );
}
function arm() {
  return { requests: 0, frames: 0, bytes: 0, reads: 0, shown: [], states: [] };
}
async function chunked(feed, raw) {
  // Split inside the ID, the data line and the final blank delimiter.
  const cuts = [0, 2, Math.floor(raw.length / 2), raw.length - 1, raw.length];
  let result;
  for (let i = 1; i < cuts.length; i++) {
    result = await feed.push(raw.subarray(cuts[i - 1], cuts[i]));
    if (i < 4) assert.deepEqual(result, { state: "waiting", count: 0 });
  }
  return result;
}
async function compare(devices) {
  const direct = arm(),
    stream = arm(),
    frames = [];
  const feeds = devices.map(() => cast.create(market, { mode: "full" }));
  const shared = cast.create(market);
  stream.requests++;
  const a = devices.map((d, i) => actor(d, feeds[i], "direct", direct));
  const b = devices.map((d) => actor(d, shared, "stream", stream));
  let previous = null;
  for (let n = 0; n < path.length; n++) {
    const revision = n + 1,
      at = Date.now(),
      current = [revision, at, ...path[n]];
    const [full, compact] = seller(previous, current);
    frames.push([at, full.length, compact.length]);
    const latest = await Promise.all([
      ...feeds.map((feed) => {
        direct.requests++;
        direct.frames++;
        direct.bytes += full.length;
        return feed.push(full);
      }),
      chunked(shared, compact),
    ]);
    stream.frames++;
    stream.bytes += compact.length;
    for (const result of latest)
      assert.deepEqual(result, { state: "ready", revision, at, count: 1 });
    for (const d of devices)
      publish(
        d,
        at,
        d.id !== 3 || ![5, 6].includes(revision),
        d.id === 3 && revision >= 7 ? "subscription2" : "subscription1",
      );
    const actions = await Promise.all([...a, ...b].map((f) => f()));
    const names = actions.map((r) => r.state);
    direct.states.push(names.slice(0, 4));
    stream.states.push(names.slice(4));
    assert.deepEqual(direct.states.at(-1), stream.states.at(-1));
    const again = await Promise.all(b.map((f) => f()));
    assert.ok(again.every((x) => x.state === "seen" || x.state === "inactive"));
    previous = current;
  }
  for (const feed of [...feeds, shared]) feed.disconnect();
  for (const result of [direct, stream])
    result.shown.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  return { direct, stream, frames };
}
async function faults(d) {
  const feed = cast.create(market),
    stats = { reads: 0, shown: [], events: [] };
  let withdrawAt = -1;
  const observe = actor(d, feed, "interruptions", stats, (n) => {
    if (n === withdrawAt) publish(d, Date.now(), false);
  });
  const point = (r, p) => [r, Date.now(), p, 110000];
  async function check(label, bytes, guard = "first") {
    const status = await feed.push(bytes);
    if (status.state === "ready") publish(d, status.at, true, guard);
    const result = await observe();
    stats.events.push([label, status.state, result.state, result.display]);
    return status;
  }
  const a = point(101, 130000);
  const [full] = seller(null, a);
  await check("partial", full.subarray(0, 13));
  feed.disconnect();
  await check("closed", full.subarray(13));
  feed.reconnect();
  const b = point(102, 95000);
  await check("entry", seller(null, b)[0]);
  const c = point(103, 125000);
  await check("over", seller(b, c)[1]);
  const missing = point(104, 118000);
  await delay(5);
  const e = point(105, 93000);
  const frames = seller(missing, e);
  await check("gap", frames[1]);
  await check("blocked", frames[0]);
  feed.reconnect();
  await check("restart", frames[0]);
  const f = point(106, 120000);
  const old = seller(e, f);
  await check("rise", old[1]);
  const g = point(107, 97000);
  const discount = seller(f, g);
  await check("recovery", discount[1]);
  await check("duplicate", discount[1]);
  feed.reconnect();
  await check("rollback", old[0]);
  feed.reconnect();
  await check("wrongZone", seller(null, g, "south")[0]);
  feed.reconnect();
  await check("sameAnchor", discount[0]);
  const h = point(108, 120000);
  await check("beforeSilence", seller(g, h)[1]);
  await delay(Math.max(1, h[1] + 3020 - Date.now()));
  await check("keepDoesNotRenew", Buffer.from(":keep\n\n"));
  stats.silence = Date.now() - h[1];
  const i = point(109, 96000);
  await check("afterSilence", seller(h, i)[1]);
  const j = point(110, 130000);
  await check("renewed", seller(i, j)[1]);
  const k = point(111, 98000);
  withdrawAt = stats.reads + 3;
  await check("withdrawBeforeDisplay", seller(j, k)[1]);
  const l = point(112, 130000);
  await check("rejoin", seller(k, l)[1], "second");
  const m = point(113, 99000);
  await check("newDiscount", seller(l, m)[1], "second");
  const again = await observe();
  stats.repeat = again.state;
  await check("broken", Buffer.from("id:114\ndata:!\n\n"));
  feed.disconnect();
  return stats;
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
    trace.comparison = await compare(devices);
    trace.faults = await faults(devices[0]);
    return trace;
  } finally {
    await Promise.all(devices.map(stop));
  }
}
trial()
  .then((value) => {
    console.log(JSON.stringify(value));
    process.exit(0);
  })
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
