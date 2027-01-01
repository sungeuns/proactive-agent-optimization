"use strict";
// Disconnected OpenClaw session lab. The only display is a temporary marker.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { fork, spawnSync } = require("node:child_process");
const { once } = require("node:events");
const { setTimeout: sleep } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const q = require("/lab/queueonce.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js",
  file = "/tmp/device/w.json",
  db = "/tmp/private/queue.sqlite",
  cart = "/tmp/device/cart.json",
  marker = "/tmp/device/local-display",
  py = "/usr/bin/python3";
const cfg = { mcp: { servers: { prices: q.server(file) } } };
const options = { ttlMs: 2600, waitMs: 650, timeoutMs: 5500 };
function key(id) {
  return { sku: "OW-" + id, event: "shop-" + id };
}
function publish(row) {
  fs.writeFileSync(
    "/tmp/input",
    JSON.stringify({ format: "OfferWatch-Recheck-1", watches: [row] }),
  );
  fs.renameSync("/tmp/input", file);
  return row;
}
function prices(id, changes = {}) {
  fs.writeFileSync(
    cart,
    JSON.stringify({
      ...key(id),
      unit: 96000,
      shipping: 4000,
      fee: 0,
      held: 2,
      stock: 5,
      promo: true,
      ...changes,
    }),
  );
}
function register(id, offset = 0, lifetime = 60000) {
  prices(id);
  const now = Date.now();
  return publish({
    sku: key(id).sku,
    state: "active",
    receivedAt: now,
    until: now + lifetime,
    cost: 25,
    hint: { reviewAt: now + offset },
  });
}
function quote(req, trace) {
  assert.deepEqual(Object.keys(req).sort(), [
    "event",
    "signal",
    "sku",
    "until",
  ]);
  assert.equal(req.signal.aborted, false);
  const p = JSON.parse(fs.readFileSync(cart));
  assert.equal(req.sku, p.sku);
  const total = p.unit * 3 + p.shipping + p.fee;
  const eligible =
    p.promo &&
    p.event === req.event &&
    p.stock - p.held >= 3 &&
    total <= 292000;
  const verdict = eligible ? "accept" : "reject";
  trace.push([total, p.promo, verdict]);
  return verdict;
}
function outcome(result, id) {
  assert.equal(result.sku, key(id).sku);
  assert.equal(result.event, key(id).event);
  assert.deepEqual(Object.keys(result).sort(), [
    "checks",
    "claims",
    "display",
    "event",
    "sku",
    "state",
    "waits",
  ]);
  return [
    result.state,
    result.claims,
    result.waits,
    result.checks,
    result.display,
  ];
}
function onDisplay(req) {
  assert.deepEqual(Object.keys(req).sort(), [
    "event",
    "signal",
    "sku",
    "until",
  ]);
  assert.ok(!req.signal.aborted && Date.now() < req.until);
  fs.appendFileSync(marker, req.sku + "\n");
}
async function open(id) {
  const { createSessionMcpRuntime } = await import(entry);
  const rt = await createSessionMcpRuntime({
    sessionId: "queueonce-" + id,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  const catalog = await rt.getCatalog();
  assert.deepEqual(catalog.tools, []);
  assert.deepEqual(Object.keys(catalog.servers), ["prices"]);
  const resources = await rt.listResources("prices", {});
  assert.deepEqual(
    resources.map((r) => r.uri),
    [q.uri],
  );
  return rt;
}
async function stop(rt) {
  await rt.dispose();
  await rt.joinCleanup?.();
}
function instrument(rt, id, origin, reads, beforeRead) {
  return {
    async readResource(name, uri) {
      assert.equal(name, "prices");
      assert.equal(uri, q.uri);
      beforeRead?.(reads.length);
      const start = Date.now() - origin;
      const result = await rt.readResource(name, uri);
      const end = Date.now() - origin;
      const payload = JSON.parse(result.contents[0].text);
      assert.deepEqual(payload, {
        state: "ready",
        items: [{ sku: key(id).sku }],
      });
      reads.push([start, end]);
      return result;
    },
  };
}
async function list() {
  const body = await q.pending(file, db);
  assert.equal(body.state, "ready");
  return body.items;
}
async function worker() {
  const rt = await open(1);
  const row = register("A", 700);
  const reads = [],
    checks = [],
    origin = row.receivedAt;
  const abort = new AbortController();
  await q.listen(instrument(rt, "A", origin, reads), file, db, {
    ...options,
    limitMs: 4000,
    guardMs: 5000,
    signal: abort.signal,
    eventFor: (sku) =>
      sku === row.sku ? { event: key("A").event, receivedAt: origin } : null,
    verify: (req) => quote(req, checks),
    onResult: (result) => {
      assert.equal(result.state, "queued");
      const note = {
        reads,
        checks,
        outcome: outcome(result, "A"),
        finished: Date.now() - origin,
      };
      // Terminate the real checker before any UI handoff.
      process.send(note, () => process.exit(75));
      return new Promise(() => {});
    },
  });
  throw new Error("Expected a queued candidate");
}
async function crash() {
  const child = fork(__filename, ["--stop-after-queue"], {
    stdio: ["ignore", "ignore", "inherit", "ipc"],
  });
  const timer = setTimeout(() => child.kill("SIGKILL"), 15000);
  try {
    let reply;
    child.on("message", (value) => (reply = value));
    const [code] = await once(child, "exit");
    assert.equal(code, 75);
    assert.ok(reply);
    return { ...reply, code, displayed: fs.existsSync(marker) };
  } finally {
    clearTimeout(timer);
  }
}
async function contest(runtimes) {
  const snapshots = await Promise.all(runtimes.map(() => list()));
  assert.deepEqual(snapshots, [[key("A")], [key("A")]]);
  const origin = Date.now(),
    raw = fs.readFileSync(file);
  const runs = await Promise.all(
    runtimes.map(async (rt, k) => {
      const reads = [],
        checks = [],
        sinks = [],
        verification = [];
      const result = await q.present(
        instrument(rt, "A", origin, reads),
        file,
        db,
        snapshots[k][0],
        async (req) => {
          const start = Date.now() - origin;
          assert.deepEqual(await list(), [key("A")]);
          await sleep(300, undefined, { signal: req.signal });
          const verdict = quote(req, checks);
          verification.push([start, Date.now() - origin, req.until - origin]);
          return verdict;
        },
        (req) => {
          onDisplay(req);
          sinks.push(Date.now() - origin);
        },
        options,
      );
      return {
        reads,
        checks,
        sinks,
        verification,
        outcome: outcome(result, "A"),
        finished: Date.now() - origin,
      };
    }),
  );
  assert.deepEqual(fs.readFileSync(file), raw);
  return { snapshots, runs, after: await list() };
}
async function stage(rt, id, row) {
  const checks = [];
  const result = await q.stage(
    rt,
    file,
    db,
    { ...key(id), receivedAt: row.receivedAt },
    (req) => quote(req, checks),
    options,
  );
  return { checks, outcome: outcome(result, id) };
}
async function dispatch(rt, id, row, mode) {
  const reads = [],
    checks = [],
    sinks = [];
  const wrapped = instrument(rt, id, row.receivedAt, reads, (n) => {
    if (mode === "afterCommit" && n === 1) {
      // This still returns the same SKU from the live MCP resource.
      const current = Date.now();
      assert.ok(current > row.receivedAt);
      publish({ ...row, receivedAt: current, hint: { reviewAt: current } });
    }
  });
  const result = await q.present(
    wrapped,
    file,
    db,
    key(id),
    async (req) => {
      const verdict = quote(req, checks);
      if (mode === "withdraw") publish({ ...row, state: "revoked" });
      if (mode === "changedCost") publish({ ...row, cost: row.cost + 1 });
      return verdict;
    },
    (req) => {
      sinks.push(req.sku);
      if (mode === "failedDisplay")
        throw new Error("Simulated local renderer failure");
      onDisplay(req);
    },
    options,
  );
  return { reads: reads.length, checks, sinks, outcome: outcome(result, id) };
}
async function scenario(rt, id, mode) {
  const row = register(id);
  const initial = await stage(rt, id, row);
  const before = await list();
  if (mode === "fee") prices(id, { fee: 1 });
  if (mode === "promo") prices(id, { promo: false });
  const final = await dispatch(rt, id, row, mode);
  const record = { initial, before, final, after: await list() };
  if (mode === "fee" || mode === "afterCommit" || mode === "failedDisplay") {
    record.replay = await dispatch(rt, id, row);
  }
  if (mode === "fee") {
    const fresh = register(id);
    assert.ok(fresh.receivedAt > row.receivedAt);
    record.newer = await stage(rt, id, fresh);
    record.newerDisplay = await dispatch(rt, id, fresh);
    record.newerAfter = await list();
  }
  return record;
}
async function expiry(rt) {
  const id = "G",
    row = register(id, 0, 1800);
  const initial = await stage(rt, id, row);
  const before = await list();
  const live = Date.now() - row.receivedAt;
  let requested = 0,
    aborted = false;
  const reads = [];
  const result = await q.present(
    instrument(rt, id, row.receivedAt, reads),
    file,
    db,
    key(id),
    async (req) => {
      requested = Date.now() - row.receivedAt;
      assert.equal(req.until, row.until);
      req.signal.addEventListener(
        "abort",
        () => {
          aborted = true;
        },
        { once: true },
      );
      await sleep(2400, undefined, { signal: req.signal });
      return "accept";
    },
    onDisplay,
    options,
  );
  await sleep(Math.max(1, row.until - Date.now() + 25));
  const completed = Date.now() - row.receivedAt;
  return {
    initial,
    before,
    live,
    requested,
    aborted,
    completed,
    reads,
    outcome: outcome(result, id),
    after: await list(),
  };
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
    python: spawnSync(py, ["-V"], { env: {}, encoding: "utf8" })
      .stdout.trim()
      .split(" ")[1],
    entry: createHash("sha256").update(fs.readFileSync(entry)).digest("hex"),
    tools: 0,
    model_calls: 0,
    sent: 0,
  };
  fs.mkdirSync("/tmp/private", { mode: 0o700 });
  fs.mkdirSync("/tmp/device", { mode: 0o700 });
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  trace.interrupted = await crash();
  assert.equal(trace.interrupted.displayed, false);
  const sessions = await Promise.all([open(2), open(3)]);
  try {
    trace.race = await contest(sessions);
    const [rt] = sessions;
    const replacement = register("A");
    trace.spent = await stage(rt, "A", replacement);
    trace.withdraw = await scenario(rt, "B", "withdraw");
    trace.fee = await scenario(rt, "C", "fee");
    trace.changedCost = await scenario(rt, "D", "changedCost");
    trace.afterCommit = await scenario(rt, "E", "afterCommit");
    trace.promo = await scenario(rt, "F", "promo");
    trace.expiry = await expiry(rt);
    trace.failedDisplay = await scenario(rt, "H", "failedDisplay");
    trace.sessions = sessions.length + Number(trace.interrupted.code === 75);
    trace.displays = fs.readFileSync(marker, "utf8").trim().split("\n");
    return trace;
  } finally {
    await Promise.all(sessions.map(stop));
  }
}
function fail(error) {
  console.error(error);
  process.exit(1);
}
if (process.argv[2] === "--stop-after-queue") worker().catch(fail);
else
  trial()
    .then((result) => {
      console.log(JSON.stringify(result));
      process.exit(0);
    })
    .catch(fail);
