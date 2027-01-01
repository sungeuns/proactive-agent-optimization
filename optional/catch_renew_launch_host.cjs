"use strict";
// Real OpenClaw session, disposable state and disconnected stdio only.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { spawn, spawnSync } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { createHash } = require("node:crypto");
const { setTimeout: sleep } = require("node:timers/promises");
const bridge = require("/lab/watch.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js",
  events = "/tmp/events",
  file = events + "/notice.json",
  archive = "/lab/OfferWatch-Compact.zip",
  py = "/usr/bin/python3";
const flags = ["-I", "-B", "-S"];
const digest = (file) =>
  createHash("sha256").update(fs.readFileSync(file)).digest("hex");
const epoch = Date.now(),
  elapsed = () => Date.now() - epoch;
function run(cmd, args) {
  const out = spawnSync(cmd, args, {
    env: cmd === process.execPath ? process.env : {},
    encoding: "utf8",
    timeout: 20000,
  });
  assert.equal(out.status, 0, out.stderr);
  return out.stdout;
}
function cli(action) {
  return run(py, [...flags, archive, action, events]);
}
let serial = 0;
async function open(cfg, raw = false) {
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg), { mode: 0o600 });
  const { createSessionMcpRuntime } = await import(entry);
  const start = performance.now();
  const rt = await createSessionMcpRuntime({
    sessionId: "offerwatch-test-" + process.pid + "-" + ++serial,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  const catalog = await rt.getCatalog();
  const startup = Math.round(performance.now() - start);
  assert.deepEqual(catalog.tools, []);
  const servers = Object.keys(catalog.servers);
  assert.deepEqual(servers, raw ? [] : [bridge.name]);
  if (!raw)
    assert.deepEqual(
      (await rt.listResources(bridge.name, {})).map((x) => x.uri),
      [bridge.uri],
    );
  return {
    rt,
    startup,
    servers,
    methods: Object.keys(rt)
      .filter((k) => typeof rt[k] === "function")
      .sort(),
  };
}
async function stop(rt) {
  await rt.dispose();
  await rt.joinCleanup?.();
}
// Separate real MCP client. Subscription notices have no body besides the URI.
async function subscribe(config, changed) {
  const child = spawn(config.command, config.args, {
    env: {},
    stdio: ["pipe", "pipe", "inherit"],
  });
  const done = once(child, "exit");
  const lines = createInterface({ input: child.stdout })[
    Symbol.asyncIterator
  ]();
  const send = (packet) =>
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...packet }) + "\n");
  const next = async () => JSON.parse((await lines.next()).value);
  send({
    id: 1,
    method: "initialize",
    params: {
      protocolVersion: "2025-11-25",
      clientInfo: { name: "local-test", version: "1" },
      capabilities: {},
    },
  });
  assert.equal((await next()).result.capabilities.resources.subscribe, true);
  send({ method: "notifications/initialized" });
  send({ id: 2, method: "resources/subscribe", params: { uri: bridge.uri } });
  assert.deepEqual(await next(), { jsonrpc: "2.0", id: 2, result: {} });
  const reader = (async () => {
    for await (const line of lines) {
      assert.deepEqual(JSON.parse(line), {
        jsonrpc: "2.0",
        method: "notifications/resources/updated",
        params: { uri: bridge.uri },
      });
      await changed();
    }
  })();
  return async () => {
    child.stdin.end();
    await reader;
    assert.equal((await done)[0], 0);
  };
}
function write(data, mode = 0o600) {
  fs.writeFileSync(file + ".tmp", JSON.stringify(data), { mode });
  fs.renameSync(file + ".tmp", file);
}
const state = (row) => [row.atMs - epoch, row.untilMs - epoch, row.state];
async function compare(rt, server) {
  const seen = { poll: [], subscription: [], watch: [] };
  const collect = (key) => (row) => seen[key].push([...state(row), elapsed()]);
  const watch = bridge.listen(rt, events, collect("watch"));
  const direct = bridge.reader(rt, collect("subscription"));
  const poll = bridge.reader(rt, collect("poll"));
  const end = await subscribe(server, direct.wake);
  await Promise.all([watch.ready, direct.wake(), poll.wake()]);
  const pollStart = elapsed();
  const interval = setInterval(poll.wake, 1000);
  const demoStart = elapsed();
  cli("signal-demo");
  const demo = JSON.parse(fs.readFileSync(file));
  await sleep(300);
  write(demo);
  await sleep(Math.max(0, demo.untilMs - Date.now() + 300));
  await quiet(rt);
  const expiry = elapsed();
  const source = String.raw`
import sys, json, time
sys.path.insert(0,sys.argv[1])
from tools import offerwatch_renew_bulletin_host as host
for count, delay in ((16, .250),(64, .050)):
    for i in range(count):
        host.pulse(sys.argv[2], {"status":host.ACTIVE[i%3],"until":time.time()+2,"sku":"LOCAL-CANARY"})
        print(json.dumps(host.hint(sys.argv[2])))
        time.sleep(delay)
`;
  const producer = spawn(py, [...flags, "-c", source, archive, events], {
    env: {},
    stdio: ["ignore", "pipe", "inherit"],
  });
  const done = once(producer, "exit"),
    emitted = [state(demo)];
  for await (const line of createInterface({ input: producer.stdout }))
    emitted.push(state(JSON.parse(line)));
  assert.equal((await done)[0], 0);
  await sleep(1300);
  const pollStop = elapsed();
  clearInterval(interval);
  await end();
  for (const source of [watch, direct, poll]) source.close();
  return {
    emitted,
    seen,
    stats: { poll: poll.stats, subscription: direct.stats, watch: watch.stats },
    pollStart,
    pollStop,
    demoStart,
    expiry,
  };
}
async function quiet(rt) {
  const result = await rt.readResource(bridge.name, bridge.uri);
  assert.deepEqual(result.contents, [
    {
      uri: bridge.uri,
      mimeType: "application/json",
      text: '{"state":"quiet"}',
    },
  ]);
  return "quiet";
}
async function trial() {
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((line) => line.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  assert.equal(process.env.HOME, "/tmp/home");
  const config = JSON.parse(cli("config"));
  const server = config.mcpServers[bridge.name];
  assert.deepEqual(server, {
    command: py,
    args: [...flags, archive, "serve", events],
  });
  const cfg = { mcp: { servers: config.mcpServers } };
  if (process.argv[2] === "--restart") {
    const { rt, startup } = await open(cfg);
    try {
      const received = [];
      const watch = bridge.listen(rt, events, (row) => received.push(row));
      await watch.ready;
      watch.close();
      return { received, startup, at: Date.now() };
    } finally {
      await stop(rt);
    }
  }
  const raw = await open(config, true);
  await stop(raw.rt);
  const { rt, servers, methods, startup } = await open(cfg);
  const result = {
    interfaces,
    openclaw: JSON.parse(fs.readFileSync(root + "/package.json")).version,
    entry: digest(entry),
    archive: digest(archive),
    node: process.versions.node,
    python: run(py, ["-V"]).trim().split(" ")[1],
    raw: raw.servers,
    servers,
    methods,
    startup,
    tools: 0,
    sent: 0,
    model_calls: 0,
  };
  try {
    await quiet(rt);
    result.test = await compare(rt, server);
    const t = Date.now(),
      valid = { state: "submitted", atMs: t, untilMs: t + 15000 };
    result.probes = {};
    for (const [key, row, mode] of [
      ["extra", { ...valid, sku: "LOCAL-CANARY" }],
      ["public", valid, 0o644],
      ["future", { ...valid, atMs: t + 14000 }],
      ["expired", { ...valid, atMs: t - 100, untilMs: t }],
      ["tooLong", { ...valid, untilMs: t + 15001 }],
      ["unknown", { ...valid, state: "buy" }],
    ]) {
      write(row, mode);
      result.probes[key] = await quiet(rt);
    }
    write(valid);
    const first = await bridge.read(rt);
    assert.deepEqual(first, valid);
    await stop(rt);
    const start = elapsed();
    const again = JSON.parse(
      run(process.execPath, ["/lab/worker.cjs", "--restart"]),
    );
    assert.deepEqual(again.received, [first]);
    result.restart = {
      issued: state(first),
      start,
      received: again.received.map(state),
      at: again.at - epoch,
      startup: again.startup,
      done: elapsed(),
    };
    return result;
  } finally {
    if (!result.restart) await stop(rt);
  }
}
trial()
  .then((data) => {
    console.log(JSON.stringify(data));
    process.exit(0);
  })
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
