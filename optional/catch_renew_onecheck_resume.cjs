"use strict";
// Real session runtime, synthetic device and no outgoing channel.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { fork, spawnSync } = require("node:child_process");
const { once } = require("node:events");
const { setTimeout: sleep } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const shared = require("/lab/shared.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js",
  file = "/tmp/device/w.json",
  db = "/tmp/private/work.db",
  marker = "/tmp/device/result",
  py = "/usr/bin/python3",
  uri = "offerwatch://local/inbox";
const cfg = {
  mcp: {
    servers: {
      prices: shared.server(file),
      inbox: {
        command: py,
        enabled: true,
        args: ["-I", "-B", "-S", "/lab/inbox.py", db, file, "serve"],
      },
    },
  },
};
const sku = (key) => "OW-" + key;
const event = (key) => ({ A: "H7", B: "H8", C: "H9", D: "H10", F: "H12" })[key];
const item = (key) => ({ sku: sku(key), event: event(key) });
const fixture = (key, ms = 60000) => {
  const now = Date.now();
  return {
    sku: sku(key),
    state: "active",
    receivedAt: now,
    until: now + ms,
    cost: 25,
    hint: { reviewAt: now },
  };
};
function publish(rows) {
  fs.writeFileSync(
    "/tmp/input",
    JSON.stringify({
      format: "OfferWatch-Recheck-1",
      watches: Object.values(rows),
    }),
  );
  fs.renameSync("/tmp/input", file);
}
async function open(id) {
  const { createSessionMcpRuntime } = await import(entry);
  const rt = await createSessionMcpRuntime({
    sessionId: "onecheck-recovery-" + id,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  const catalog = await rt.getCatalog();
  assert.deepEqual(catalog.tools, []);
  assert.deepEqual(Object.keys(catalog.servers).sort(), ["inbox", "prices"]);
  for (const [name, expected] of [
    ["prices", shared.uri],
    ["inbox", uri],
  ]) {
    const list = await rt.listResources(name, {});
    assert.deepEqual(
      list.map((r) => r.uri),
      [expected],
    );
  }
  return rt;
}
async function stop(rt) {
  await rt.dispose();
  await rt.joinCleanup?.();
}
async function review(rt, rows, key) {
  const result = await shared.check(
    rt,
    file,
    db,
    sku(key),
    event(key),
    async () => {
      // Only F has a one-won surcharge above the test buyer's limit.
      const total = 3 * 96000 + 4000 + Number(key === "F");
      return 5 - 2 >= 3 && total <= 292000 ? "accept" : "reject";
    },
    { receivedAt: rows[key].receivedAt, ttlMs: 2000, timeoutMs: 5000 },
  );
  return [key, result.state, result.checks];
}
async function dispatch(rt, rows, key, afterCommit) {
  const approval = await review(rt, rows, key);
  assert.deepEqual(approval, [key, "won", 1]);
  await afterCommit?.(approval);
  fs.writeFileSync(marker, JSON.stringify(approval));
  return approval;
}
async function interrupted(rows) {
  const rt = await open(1);
  const checks = [];
  for (const key of ["B", "C", "F"]) checks.push(await review(rt, rows, key));
  // Deliberately stop between the local commit and the caller's result sink.
  await dispatch(
    rt,
    rows,
    "A",
    (approval) =>
      new Promise(() => {
        checks.push(approval);
        process.send({ checks }, () => process.exit(74));
      }),
  );
  throw new Error("Unexpected result delivery");
}
async function crash(rows) {
  const worker = fork(__filename, ["--after-commit"], {
    stdio: ["ignore", "ignore", "inherit", "ipc"],
  });
  const timer = setTimeout(() => worker.kill("SIGKILL"), 15000);
  try {
    let reply;
    worker.on("message", (msg) => (reply = msg));
    const exit = once(worker, "exit");
    worker.send(rows);
    const [code] = await exit;
    assert.equal(code, 74);
    assert.ok(reply);
    return { code, ...reply, delivered: fs.existsSync(marker) };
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
    uri,
    reads: [],
  };
  fs.mkdirSync("/tmp/private", { mode: 0o700 });
  fs.mkdirSync("/tmp/device", { mode: 0o700 });
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  // Unsorted watches, including E (never requested) and F (rejected).
  const rows = Object.fromEntries(
    [..."ECFBA"].map((key) => [key, fixture(key)]),
  );
  publish(rows);
  const before = fs.readFileSync(file);
  trace.interrupted = await crash(rows);
  assert.deepEqual(fs.readFileSync(file), before);
  assert.equal(trace.interrupted.delivered, false);
  const sessions = new Set([1]);
  async function read(rt, id, phase, keys, state = "ready") {
    const original = fs.readFileSync(db),
      watches = fs.readFileSync(file);
    const start = Date.now();
    const response = await rt.readResource("inbox", uri);
    const end = Date.now();
    assert.deepEqual(fs.readFileSync(db), original);
    assert.deepEqual(fs.readFileSync(file), watches);
    assert.equal(response.contents.length, 1);
    const [content] = response.contents;
    assert.equal(content.uri, uri);
    assert.equal(content.mimeType, "application/json");
    const data = JSON.parse(content.text);
    assert.deepEqual(data, { state, items: [...keys].map(item) });
    trace.reads.push({ session: id, phase, ...data });
    sessions.add(id);
    return { start, end };
  }
  const first = await open(2);
  try {
    await read(first, 2, "recover", "ABC");
    await read(first, 2, "repeat", "ABC");
  } finally {
    await stop(first);
  }
  const rt = await open(3);
  try {
    await read(rt, 3, "restart", "ABC");
    rows.A.state = "revoked";
    publish(rows);
    await read(rt, 3, "revoked", "BC");
    rows.B.state = "checked";
    publish(rows);
    await read(rt, 3, "checked", "C");
    const next = Date.now();
    assert.ok(next > rows.C.receivedAt);
    rows.C.receivedAt = next;
    rows.C.hint.reviewAt = next;
    publish(rows);
    await read(rt, 3, "replaced", "");
    trace.sameEvent = await review(rt, rows, "C");
    await read(rt, 3, "done", "");
    fs.writeFileSync(file, "{");
    await read(rt, 3, "damaged", "", "hold");
    publish(rows);
    await read(rt, 3, "repaired", "");
    rows.D = fixture("D", 1800);
    publish(rows);
    assert.equal(fs.existsSync(marker), false);
    trace.short = await dispatch(rt, rows, "D");
    trace.delivered = JSON.parse(fs.readFileSync(marker));
    const active = await read(rt, 3, "live", "D");
    await sleep(Math.max(1, rows.D.until - Date.now() + 30));
    const expired = await read(rt, 3, "expired", "");
    trace.expiry = {
      liveEnd: active.end - rows.D.receivedAt,
      deadline: 1800,
      expiredStart: expired.start - rows.D.receivedAt,
    };
    trace.sessions = sessions.size;
    return trace;
  } finally {
    await stop(rt);
  }
}
function fail(err) {
  console.error(err);
  process.exit(1);
}
if (process.argv[2] === "--after-commit")
  process.once("message", (rows) => interrupted(rows).catch(fail));
else
  trial()
    .then((result) => {
      console.log(JSON.stringify(result));
      process.exit(0);
    })
    .catch(fail);
