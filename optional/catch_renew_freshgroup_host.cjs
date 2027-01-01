"use strict";
// One disconnected process, four independent synthetic device configurations.
const fs = require("node:fs");
const { AsyncLocalStorage } = require("node:async_hooks");
const account = new AsyncLocalStorage();
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { setTimeout: delay } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const queue = require("/lab/queueonce.cjs");
const fresh = require("/lab/freshgroup.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const opts = { ttlMs: 2600, timeoutMs: 5500, waitMs: 600 };
const names = ["ABC", "ABD", "ACE", "ADE"];
const preferences = [
  [2, 200000],
  [2, 199999],
  [3, 300000],
  [1, 110000],
];
const sku = (k) => "OW-" + k;
const skus = [
  ..."ABCDE",
  ...Array.from({ length: 59 }, (_, i) => String(i + 6)),
].map(sku);
const read = (path) => JSON.parse(fs.readFileSync(path));
function write(path, data) {
  fs.writeFileSync(path + ".next", JSON.stringify(data));
  fs.renameSync(path + ".next", path);
}
function publish(d, letters) {
  const at = Date.now();
  write(d.file, {
    format: "OfferWatch-Recheck-1",
    watches: [...letters].map((k) => ({
      sku: sku(k),
      state: "active",
      receivedAt: at,
      until: at + 90000,
      cost: 35,
      hint: { reviewAt: at },
    })),
  });
  const [want, cap] = preferences[d.id - 1];
  write(d.prefs, { want, cap, blocked: d.id === 4 ? sku("E") : null });
}
async function open(id) {
  const dir = "/tmp/device" + id;
  fs.mkdirSync(dir, { mode: 0o700 });
  const d = {
    id,
    dir,
    file: dir + "/w.json",
    prefs: dir + "/private.json",
    name: "prices" + id,
  };
  publish(d, names[id - 1]);
  const { createSessionMcpRuntime } = await import(entry);
  const cfg = { mcp: { servers: { [d.name]: queue.server(d.file) } } };
  d.rt = await createSessionMcpRuntime({
    sessionId: "freshgroup-" + id,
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
function session(d, stats, before) {
  return {
    async readResource(name, uri) {
      assert.equal(name, d.name);
      assert.equal(uri, queue.uri);
      before?.();
      stats.reads++;
      const response = await d.rt.readResource(name, uri);
      const body = JSON.parse(response.contents[0].text);
      const items = read(d.file)
        .watches.filter((r) => r.state === "active")
        .map(({ sku }) => ({ sku }));
      assert.deepEqual(body, { state: "ready", items });
      return response;
    },
  };
}
const db = (d, kind) => d.dir + "/" + kind + ".sqlite";
async function stage(devices, kind) {
  const stats = { reads: 0, checks: 0 };
  await Promise.all(
    devices.flatMap((d) =>
      read(d.file).watches.map(async (row) => {
        const item = {
          sku: row.sku,
          event: "shop-sale",
          receivedAt: row.receivedAt,
        };
        const result = await queue.stage(
          session(d, stats),
          d.file,
          db(d, kind),
          item,
          (req) => {
            // Original campaign was eligible across all four profiles.
            const { want, cap } = read(d.prefs);
            assert.equal(req.event, item.event);
            assert.ok(want * 70000 + 4000 <= cap);
            stats.checks++;
            return "accept";
          },
          { ...opts, name: d.name },
        );
        assert.equal(result.state, "queued");
      }),
    ),
  );
  return stats;
}
async function candidates(devices, kind) {
  const lists = await Promise.all(
    devices.map(async (d) => {
      const body = await queue.pending(d.file, db(d, kind));
      assert.equal(body.state, "ready");
      return body.items.map((item) => ({ d, item }));
    }),
  );
  return lists.flat();
}
const idOf = (d, item) => String(d.id) + item.sku.slice(3);
function board(head) {
  const surcharge =
    head.zone === "south" || head.scope === "store2" || head.seq === 12;
  return {
    head,
    items: skus.map((code, i) => ({
      sku: code,
      unit: [98000, 90000, 96000, 105000, 80000][i] ?? 95000,
      shipping: 4000,
      fee: surcharge ? 4000 : 0,
      stock: 5,
      held: i === 2 ? 3 : 2,
      promo: true,
    })),
  };
}
async function trialMode(devices, mode) {
  const main = mode === "shared" || mode === "direct";
  if (!main) for (const d of devices) publish(d, "A");
  const original = await stage(devices, mode);
  const ready = await candidates(devices, mode);
  assert.equal(ready.length, main ? 12 : 2);
  const at = Date.now(),
    heads = new Map(),
    controllers = new Map();
  for (const d of devices) {
    const head = { scope: "store", zone: "north", seq: 11, at };
    if (mode === "expired") head.at -= 3000;
    if (d.id === 3) {
      if (mode === "scope") head.scope = "store2";
      if (mode === "zone") head.zone = "south";
      if (mode === "seq") head.seq++;
      if (mode === "time") head.at--;
    }
    heads.set(d.id, head);
    controllers.set(d.id, new AbortController());
  }
  const raised = new Set();
  const move = (d) =>
    heads.set(d.id, { ...heads.get(d.id), seq: 12, at: Date.now() });
  function intervene() {
    if (mode === "drift") devices.forEach(move);
    if (mode === "withdraw") {
      const doc = read(devices[0].file);
      doc.watches[0].state = "revoked";
      write(devices[0].file, doc);
    }
    if (mode === "budget") {
      const path = devices[0].prefs;
      write(path, { ...read(path), cap: 199999 });
    }
    if (mode === "cancel") controllers.get(1).abort();
  }
  let round = 0,
    report,
    late = 0;
  async function load(head, signal) {
    assert.equal(account.getStore(), undefined);
    report.anonymous++;
    assert.deepEqual(Object.keys(head).sort(), ["at", "scope", "seq", "zone"]);
    assert.ok(Object.isFrozen(head));
    assert.ok(signal instanceof AbortSignal);
    assert.ok(![...controllers.values()].some((c) => c.signal === signal));
    const first = round === 0;
    const key = [
      head.scope,
      head.zone,
      head.seq,
      head.at === at ? "base" : head.at < at ? "earlier" : "new",
    ];
    report.calls.push(key.join("/"));
    const value = board(head);
    if (first && mode === "timeout") {
      // An uncooperative old operation must never poison its successor.
      await delay(620);
      assert.ok(signal.aborted);
      late++;
      value.items[0].stock = 2;
      return value;
    }
    await delay(main ? 750 : 240, undefined, { signal });
    assert.equal(account.getStore(), undefined);
    if (first && mode === "failure")
      throw new Error("Synthetic provider failure");
    if (mode === "wrongZone") value.head = { ...head, zone: "south" };
    if (mode === "extra") value.items[0].couponFor = "private";
    return value;
  }
  const create = () =>
    fresh.create(load, { timeoutMs: mode === "timeout" ? 420 : 1800 });
  const shared = create();
  async function run(tasks) {
    const start = Date.now();
    report = { calls: [], shown: [], reads: 0, anonymous: 0 };
    const results = await Promise.all(
      tasks.map(async ({ d, item }) => {
        const source = mode === "direct" ? create() : shared;
        let n = 0;
        const runtime = session(d, report, () => {
          if (mode === "late" && d.id === 1 && round === 0 && n === 1) move(d);
          n++;
        });
        const result = await account.run(d.id, () =>
          fresh.present(
            runtime,
            d.file,
            db(d, mode),
            item,
            source,
            {
              current(req) {
                assert.equal(account.getStore(), d.id);
                const active = read(d.file).watches.find(
                  (row) => row.sku === req.sku && row.state === "active",
                );
                if (!active) return null;
                const { want, cap, blocked } = read(d.prefs);
                const state = {
                  head: heads.get(d.id),
                  skus,
                  sku: req.sku,
                  event: "shop-sale",
                  guard: "rules1",
                  want,
                  cap,
                  eligible: req.sku !== blocked,
                };
                if (!main && round === 0 && !raised.has(d.id)) {
                  raised.add(d.id);
                  if (raised.size === devices.length) setImmediate(intervene);
                }
                return state;
              },
              onDisplay(req, quote) {
                assert.equal(account.getStore(), d.id);
                assert.ok(!req.signal.aborted && Date.now() < req.until);
                const prefs = read(d.prefs);
                assert.equal(quote.want, prefs.want);
                assert.ok(
                  quote.total <= prefs.cap && req.sku !== prefs.blocked,
                );
                assert.ok(
                  read(d.file).watches.some(
                    (r) => r.sku === req.sku && r.state === "active",
                  ),
                );
                report.shown.push(idOf(d, req) + "=" + quote.total);
              },
            },
            { ...opts, name: d.name, signal: controllers.get(d.id).signal },
          ),
        );
        return idOf(d, item) + "/" + result.state + "/" + result.display;
      }),
    );
    report.ms = Date.now() - start;
    report.calls.sort();
    report.shown.sort();
    report.outcomes = results.sort();
    report.pending = (await candidates(devices, mode)).map(({ d, item }) =>
      idOf(d, item),
    );
    return report;
  }
  const first = await run(mode === "duplicate" ? [...ready, ready[0]] : ready);
  round++;
  const record = { original, first };
  if (["failure", "timeout", "budget", "drift"].includes(mode)) {
    record.next = await run(await candidates(devices, mode));
  }
  if (mode === "late" || mode === "shared") record.next = await run(ready);
  if (mode === "timeout") record.discarded = late;
  return record;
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
    python: spawnSync("/usr/bin/python3", ["-V"], { env: {}, encoding: "utf8" })
      .stdout.trim()
      .split(" ")[1],
    entry: createHash("sha256").update(fs.readFileSync(entry)).digest("hex"),
    tools: 0,
    model_calls: 0,
    sent: 0,
    size: skus.length,
    publicFields: ["at", "scope", "seq", "zone"],
    cases: {},
  };
  fs.writeFileSync(
    "/tmp/config.json",
    JSON.stringify({ mcp: { servers: {} } }),
  );
  const devices = await Promise.all([1, 2, 3, 4].map(open));
  try {
    trace.sessions = devices.length;
    trace.direct = await trialMode(devices, "direct");
    trace.shared = await trialMode(devices, "shared");
    for (const mode of [
      "zone",
      "scope",
      "seq",
      "time",
      "drift",
      "withdraw",
      "budget",
      "cancel",
      "failure",
      "timeout",
      "duplicate",
      "late",
      "wrongZone",
      "extra",
      "expired",
    ]) {
      trace.cases[mode] = await trialMode([devices[0], devices[2]], mode);
    }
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
