"use strict";
// All paths exist only inside the disconnected lab. Only the fixture changes watches.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { fork, spawnSync } = require("node:child_process");
const { once } = require("node:events");
const { setTimeout: sleep } = require("node:timers/promises");
const bridge = require("/lab/openclaw.cjs"),
  shared = require("/lab/shared.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const file = "/tmp/device/local.json",
  db = "/tmp/private/work.db",
  quote = "/tmp/quote.json";
const cfg = { mcp: { servers: { prices: shared.server(file) } } };
const py = "/usr/bin/python3",
  ttlMs = 1600;
const opened = new Set();
function publish(row) {
  const data = JSON.stringify({
    format: "OfferWatch-Recheck-1",
    watches: [row],
  });
  fs.writeFileSync("/tmp/input", data, { mode: 0o600 });
  fs.renameSync("/tmp/input", file);
  return data;
}
function fixture(key, event, offset = 0) {
  const origin = Date.now();
  const row = {
    sku: "OW-" + key,
    state: "active",
    receivedAt: origin,
    until: origin + 60000,
    cost: 250,
    hint: { reviewAt: origin + offset },
  };
  publish(row);
  return { row, event, origin };
}
async function start(id) {
  const { createSessionMcpRuntime } = await import(entry);
  const rt = await createSessionMcpRuntime({
    sessionId: "onecheck-" + id,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  const catalog = await rt.getCatalog();
  assert.deepEqual(catalog.tools, []);
  assert.deepEqual(Object.keys(catalog.servers), ["prices"]);
  assert.deepEqual(
    (await rt.listResources("prices", {})).map((x) => x.uri),
    [shared.uri],
  );
  opened.add(id);
  return rt;
}
async function stop(rt) {
  await rt.dispose();
  await rt.joinCleanup?.();
}
function instrument(rt, ctx, reads) {
  return {
    async readResource(name, uri) {
      const begin = Date.now() - ctx.origin;
      const result = await rt.readResource(name, uri);
      const end = Date.now() - ctx.origin;
      assert.equal(uri, shared.uri);
      assert.deepEqual(JSON.parse(result.contents[0].text), {
        state: "ready",
        items: [{ sku: ctx.row.sku }],
      });
      reads.push([begin, end]);
      return result;
    },
  };
}
async function verify(signal) {
  // A deliberately slow read-only local cart fixture, never a purchase.
  await sleep(250, undefined, { signal });
  const q = JSON.parse(fs.readFileSync(quote));
  return q.stock - q.held >= 3 && 3 * q.unit + q.shipping + q.fee <= 292000
    ? "accept"
    : "reject";
}
async function baseline(rt, ctx) {
  const reads = [],
    checks = [];
  const stats = await bridge.listen(
    instrument(rt, ctx, reads),
    file,
    async (body) => {
      assert.deepEqual(body, { state: "ready", items: [{ sku: ctx.row.sku }] });
      const begin = Date.now() - ctx.origin;
      const verdict = await verify();
      checks.push([begin, Date.now() - ctx.origin, verdict]);
    },
    { limitMs: 1700, guardMs: 5000 },
  );
  return { checks, reads, stats };
}
async function run(rt, ctx, mode = "normal", limitMs = 650) {
  const reads = [],
    checks = [],
    results = [];
  const { row, event, origin } = ctx;
  const stats = await shared.listen(instrument(rt, ctx, reads), file, db, {
    limitMs,
    guardMs: 5000,
    timeoutMs: 5200,
    waitMs: mode === "takeover" ? 2200 : 400,
    ttlMs,
    eventFor: (sku) =>
      sku === row.sku ? { event, receivedAt: row.receivedAt } : null,
    verify: async (request) => {
      assert.deepEqual(Object.keys(request).sort(), [
        "event",
        "signal",
        "sku",
        "until",
      ]);
      assert.equal(request.sku, row.sku);
      assert.equal(request.event, event);
      const begin = Date.now() - origin;
      if (mode === "exit") {
        // Exit the actual process before returning a verdict or calling resolve.
        process.send({ reads, begin, until: request.until - origin }, () =>
          process.exit(73),
        );
        return new Promise(() => {});
      }
      if (mode === "revoke") publish({ ...row, state: "revoked" });
      const verdict = mode === "retry" ? "retry" : await verify(request.signal);
      checks.push([
        begin,
        Date.now() - origin,
        request.until - origin,
        verdict,
      ]);
      return verdict;
    },
    onResult: (result) => {
      assert.equal(result.sku, row.sku);
      assert.equal(result.event, event);
      assert.deepEqual(Object.keys(result).sort(), [
        "checks",
        "claims",
        "event",
        "sku",
        "state",
        "waits",
      ]);
      results.push([
        Date.now() - origin,
        result.state,
        result.claims,
        result.waits,
        result.checks,
      ]);
    },
  });
  return { reads, checks, results, stats };
}
async function crash(ctx) {
  const child = fork(__filename, ["--exit-during-check"], {
    stdio: ["ignore", "ignore", "inherit", "ipc"],
  });
  const timer = setTimeout(() => child.kill("SIGKILL"), 15000);
  try {
    let observed;
    child.on("message", (msg) => (observed = msg));
    const exit = once(child, "exit");
    child.send(ctx);
    const [code] = await exit;
    assert.equal(code, 73);
    assert.ok(observed);
    return { ...observed, code, stopped: Date.now() - ctx.origin };
  } finally {
    clearTimeout(timer);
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
    .map((r) => r.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  const trace = {
    openclaw: JSON.parse(fs.readFileSync(root + "/package.json")).version,
    node: process.versions.node,
    python: spawnSync(py, ["-V"], { env: {}, encoding: "utf8" })
      .stdout.trim()
      .split(" ")[1],
    entry: require("node:crypto")
      .createHash("sha256")
      .update(fs.readFileSync(entry))
      .digest("hex"),
    interfaces,
    sessions: 0,

    tools: 0,
    model_calls: 0,
    sent: 0,
  };

  fs.mkdirSync("/tmp/device", { mode: 0o700 });
  fs.mkdirSync("/tmp/private", { mode: 0o700 });
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg), { mode: 0o600 });
  const cart = { unit: 96000, shipping: 4000, fee: 0, stock: 5, held: 2 };
  fs.writeFileSync(quote, JSON.stringify(cart));
  const sessions = await Promise.all([start(1), start(2), start(3)]);
  try {
    const a = fixture("A", "shop-sale-1", 700);
    const original = fs.readFileSync(file);
    [trace.independent, trace.shared] = await Promise.all([
      Promise.all(sessions.map((rt) => baseline(rt, a))),
      Promise.all(sessions.map((rt) => run(rt, a, "normal", 1700))),
    ]);
    assert.deepEqual(fs.readFileSync(file), original);
    await Promise.all(sessions.map(stop));
    sessions.length = 0;
    const rt = await start(4);
    sessions.push(rt);
    trace.restart = await run(rt, a);
    assert.deepEqual(fs.readFileSync(file), original);
    const repriced = fixture("A", "shop-sale-1");
    assert.ok(repriced.origin > a.origin);
    trace.sameEvent = await run(rt, repriced);
    const next = fixture("A", "shop-sale-2");
    trace.nextEvent = await run(rt, next);
    const b = fixture("B", "shop-sale-2");
    trace.crash = await crash(b);
    trace.takeover = await run(rt, b, "takeover");
    const c = fixture("C", "shop-sale-2");
    trace.revoked = await run(rt, c, "revoke");
    trace.afterRevoke = await run(rt, c);
    const d = fixture("D", "shop-sale-2");
    fs.writeFileSync(quote, JSON.stringify({ ...cart, fee: 1 }));
    trace.rejected = await run(rt, d);
    trace.repeatReject = await run(rt, d);
    fs.writeFileSync(quote, JSON.stringify(cart));
    const changed = fixture("D", "shop-sale-2");
    assert.ok(changed.origin > d.origin);
    trace.retry = await run(rt, changed, "retry");
    trace.afterRetry = await run(rt, changed);
    trace.sessions = opened.size + Number(trace.crash.code === 73);
    return trace;
  } finally {
    await Promise.all(sessions.map(stop));
  }
}
function failed(error) {
  console.error(error);
  process.exit(1);
}
if (process.argv[2] === "--exit-during-check") {
  process.once("message", async (ctx) => {
    try {
      const rt = await start(5);
      await run(rt, ctx, "exit");
      throw new Error("Worker did not receive a claim");
    } catch (error) {
      failed(error);
    }
  });
} else {
  trial()
    .then((result) => {
      console.log(JSON.stringify(result));
      process.exit(0);
    })
    .catch(failed);
}
