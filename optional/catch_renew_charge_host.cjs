"use strict";
// Synthetic carts. OpenClaw can only read pending items. Local CLI owns all writes.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const db = "/tmp/trial.db",
  py = "/usr/bin/python3",
  flags = ["-I", "-B", "-S"];
const watch = "/lab/watch.py",
  settle = "/lab/settle.py",
  notice = "/lab/notice.py";
const uri = "offerwatch://local/check-price",
  root = "/lab/openclaw";
const entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
function put(name, value) {
  const file = "/tmp/" + name + ".json";
  fs.writeFileSync(file, JSON.stringify(value), { mode: 0o600 });
  return file;
}
function call(file, ...args) {
  const r = spawnSync(py, [...flags, file, ...args], {
    env: {},
    encoding: "utf8",
    timeout: 6000,
  });
  assert.equal(r.status, 0, r.stderr);
  return r;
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
    outcomes: {},
    repeats_blocked: 0,
  };
  const cfg = {
    mcp: {
      servers: {
        prices: {
          command: py,
          enabled: true,
          args: [...flags, watch, "mcp", db],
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
      sessionId: "charge-" + ++trace.sessions,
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
  async function pull() {
    const res = await rt.readResource("prices", uri);
    assert.equal(res.contents.length, 1);
    assert.equal(res.contents[0].uri, uri);
    const body = JSON.parse(res.contents[0].text);
    assert.deepEqual(Object.keys(body), ["items"]);
    for (const c of body.items)
      assert.deepEqual(Object.keys(c).sort(), [
        "at",
        "price",
        "shop",
        "sku",
        "token",
        "zone",
      ]);
    trace.reads++;
    trace.snapshots.push(body.items.map((c) => c.sku));
    return body.items;
  }
  const skus = ["OW-A", "OW-B", "OW-C", "OW-D", "OW-E"];
  const zone = "04524";
  const page = (prices) =>
    put("catalog", [
      {
        shop: "demo",
        zone,
        at: Date.now(),
        items: skus.map((sku, i) => ({
          sku,
          price: prices[i],
          available: true,
        })),
      },
    ]);
  const prefs = put(
    "prefs",
    skus.map((sku) => ({ sku, goal: "save", cap: 100000, minimum: 1000 })),
  );
  const initial = page(skus.map(() => 100000));
  assert.equal(run(watch, "enroll", db, initial, prefs, "--consent").count, 5);
  const fee = put("fee", {
    sku: skus[0],
    zone,
    quantity: 1,
    fee: 100,
    revision: 7,
    at: Date.now(),
  });
  function scan(prices, revision) {
    const r = call(
      notice,
      page(prices),
      fee,
      "--format",
      "json",
      "--revision",
      String(revision),
    );
    const rows = JSON.parse(r.stdout);
    assert.equal(Boolean(r.stderr), revision !== 7);
    const count = run(watch, "scan", db, put("adjusted", rows)).count;
    return { estimate: rows[0].items[0].price, count };
  }
  try {
    await start();
    trace.current = scan([99000, 100000, 100000, 100000, 100000], 7);
    assert.deepEqual(await pull(), []);
    trace.superseded = scan([99000, 98999, 98999, 99000, 98999], 8);
    const pending = await pull();
    assert.deepEqual(
      pending.map((c) => c.sku),
      skus,
    );
    await start();
    assert.deepEqual(await pull(), pending);
    assert.equal(run(watch, "revoke", db, "OW-E").revoked, true);
    const until = String(Date.now() + 30000);
    for (const c of pending) {
      const { price, ...ref } = c;
      const quote = put("cart", {
        ...ref,
        total: price + (c.sku === "OW-A" ? 0 : 1),
        observed_ms: Date.now(),
        available: true,
      });
      const args = [settle, db, quote, "--until-ms", until];
      if (!["OW-A", "OW-B"].includes(c.sku)) args.push("--accept-revised");
      const ans = run(...args);
      if (ans.confirmed) {
        assert.equal(ans.sku, c.sku);
        assert.equal(ans.price, 99000);
      }
      trace.outcomes[c.sku] = ans.confirmed
        ? ans.revised
          ? "revised"
          : "exact"
        : "held";
      assert.deepEqual(run(...args), { confirmed: false });
      trace.repeats_blocked++;
    }
    assert.deepEqual(await pull(), []);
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
