"use strict";
// Synthetic seller hints only. The local watch file is replaced by the fixture, never by MCP.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const py = "/usr/bin/python3",
  flags = ["-I", "-B", "-S"];
const file = "/tmp/watches.json",
  csv = "/tmp/holds.csv";
const uri = "offerwatch://local/recheck",
  root = "/lab/openclaw";
const entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
function put(name, value) {
  const file = "/tmp/" + name + ".json";
  fs.writeFileSync(file, JSON.stringify(value), { mode: 0o600 });
  return file;
}
function exec(status, file, ...args) {
  const r = spawnSync(py, [...flags, file, ...args], {
    env: {},
    encoding: "utf8",
    timeout: 6000,
  });
  assert.equal(r.status, status, r.stderr);
  return r;
}
function call(...args) {
  return exec(0, ...args);
}
function run(...args) {
  const r = call(...args);
  assert.equal(r.stderr, "");
  return JSON.parse(r.stdout);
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
  const { createSessionMcpRuntime } = await import(entry);
  const trace = {
    openclaw: JSON.parse(fs.readFileSync(root + "/package.json")).version,
    node: process.versions.node,
    python: call("-V").stdout.trim().split(" ")[1],
    entry: require("node:crypto")
      .createHash("sha256")
      .update(fs.readFileSync(entry))
      .digest("hex"),
    interfaces,
    sessions: 0,
    reads: 0,
    tools: 0,
    model_calls: 0,
    sent: 0,
    snapshots: [],
    states: [],
    hints: 0,
    lengthened: false,
    advanced: false,
    cost_cutoff: false,
  };

  fs.writeFileSync(
    csv,
    "expires_ms,quantity\n1200,1\n2600,1\n2600,2\n5200,2\n7500,1\n",
    { mode: 0o600 },
  );
  function watch(key, elapsed, stock, step, close = 120000, cost = 600) {
    const origin = Date.now() - elapsed;
    const hint = run(
      "/lab/review.py",
      csv,
      "--stock",
      String(stock),
      "--want",
      "5",
      "--step",
      String(step),
      "--close",
      String(close),
      "--cost",
      String(cost),
      "--public-at",
      String(origin),
    );
    assert.deepEqual(Object.keys(hint), ["reviewAt"]);
    trace.hints++;
    return {
      sku: "OW-" + key,
      state: "active",
      receivedAt: Date.now(),
      until: origin + close,
      cost,
      hint,
    };
  }
  const active = watch("A", 5000, 8, 1000),
    later = watch("B", 0, 8, 60000),
    moved = watch("C", 5000, 8, 1000),
    late = watch("D", 0, 8, 1000, 3600);
  assert.equal(late.hint.reviewAt, null);
  assert.ok(later.hint.reviewAt > Date.now());
  const watches = [active, later, moved, late];
  function publish() {
    fs.renameSync(
      put("incoming", { format: "OfferWatch-Recheck-1", watches }),
      file,
    );
  }
  const cfg = {
    mcp: {
      servers: {
        prices: {
          command: py,
          enabled: true,
          args: [...flags, "/lab/agent.py", "serve", file],
        },
      },
    },
  };
  put("config", cfg);
  let rt;
  async function stop() {
    if (rt) {
      await rt.dispose();
      await rt.joinCleanup?.();
      rt = null;
    }
  }
  async function start() {
    await stop();
    rt = await createSessionMcpRuntime({
      sessionId: "rechecktime-" + ++trace.sessions,
      cfg,
      workspaceDir: "/tmp/workspace",
      manifestRegistry: { plugins: [] },
    });
    const cat = await rt.getCatalog();
    assert.deepEqual(cat.tools, []);
    assert.deepEqual(Object.keys(cat.servers), ["prices"]);
    assert.deepEqual(
      (await rt.listResources("prices", {})).map((x) => x.uri),
      [uri],
    );
  }

  async function pull(expected, state = "ready") {
    const before = fs.readFileSync(file);
    const response = await rt.readResource("prices", uri);
    assert.equal(response.contents.length, 1);
    const [content] = response.contents;
    assert.equal(content.uri, uri);
    const body = JSON.parse(content.text);
    const items = Array.from(expected, (k) => ({ sku: "OW-" + k }));
    assert.deepEqual(body, { state, items });
    assert.deepEqual(fs.readFileSync(file), before);
    trace.reads++;
    trace.snapshots.push(body.items.map((c) => c.sku));
    trace.states.push(state);
  }

  try {
    publish();
    await start();
    await pull("AC");
    const now = watch("B", 0, 12, 1000);
    trace.advanced = now.hint.reviewAt < later.hint.reviewAt;
    Object.assign(later, now);
    publish();
    await pull("ABC");
    active.state = "revoked";
    publish();
    await pull("BC");
    const deferred = watch("C", 0, 8, 60000);
    trace.lengthened = deferred.hint.reviewAt > moved.hint.reviewAt;
    Object.assign(moved, deferred);
    publish();
    await pull("B");
    await start();
    await pull("B");
    later.state = "checked";
    const fresh = watch("F", 0, 12, 1000, 7500, 5000);
    watches.push(fresh);
    publish();
    await pull("F");
    await new Promise((resolve) =>
      setTimeout(
        resolve,
        Math.max(1, fresh.until - fresh.cost + 30 - Date.now()),
      ),
    );
    await pull("");
    trace.cost_cutoff = Date.now() < fresh.until;
    // Reject an invalid public hint containing private fields even if not due.
    moved.hint.quantity = 1;
    publish();
    await pull("", "hold");
    delete moved.hint.quantity;
    publish();
    await start();
    await pull("");
    return trace;
  } finally {
    await stop();
  }
}

trial()
  .then((result) => {
    console.log(JSON.stringify(result));
    process.exit(0);
  })
  .catch((err) => {
    console.error(err);
    process.exit(1);
  });
