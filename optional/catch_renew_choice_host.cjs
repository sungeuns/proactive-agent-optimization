"use strict";
// Offline replay of an already verified Woo session through native MCP.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const data = JSON.parse(fs.readFileSync(0, "utf8"));
const app = "/lab/finish.pyz",
  py = "/usr/bin/python3",
  args = ["-I", "-B", "-S", app];
const goals = ["save", "return"];
const db = (g) => "/tmp/" + g + ".db";
const invoke = (...cmd) =>
  JSON.parse(
    execFileSync(py, [...args, ...cmd], {
      env: {},
      encoding: "utf8",
      timeout: 6000,
    }),
  );
function write(k, x) {
  const path = "/tmp/" + k + ".json";
  fs.writeFileSync(path, JSON.stringify(x), { mode: 0o600 });
  return path;
}
async function trial() {
  process.umask(0o077);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(fs.existsSync("/tmp/config.json"), false);
  assert.deepEqual(
    fs
      .readFileSync("/proc/net/dev", "utf8")
      .trim()
      .split("\n")
      .slice(2)
      .map((r) => r.split(":")[0].trim()),
    ["lo"],
  );
  const root = "/lab/openclaw";
  const entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
  const { createSessionMcpRuntime } = await import(entry);
  const uri = "offerwatch://local/check-price";
  const servers = {};
  const trace = {
    openclaw: JSON.parse(fs.readFileSync(root + "/package.json")).version,
    node: process.versions.node,
    entry: require("node:crypto")
      .createHash("sha256")
      .update(fs.readFileSync(entry))
      .digest("hex"),
    tools: 0,
    sessions: 0,
    reads: 0,
    steps: [],
  };
  for (const g of goals)
    servers[g] = { command: py, enabled: true, args: [...args, "mcp", db(g)] };
  const cfg = { mcp: { servers } };
  write("config", cfg);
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
      sessionId: "choice-" + ++trace.sessions,
      cfg,
      workspaceDir: "/tmp/workspace",
      manifestRegistry: { plugins: [] },
    });
    const cat = await rt.getCatalog();
    assert.deepEqual(cat.tools, []);
    assert.deepEqual(Object.keys(cat.servers).sort(), ["return", "save"]);
    for (const g of goals)
      assert.deepEqual(
        (await rt.listResources(g, {})).map((x) => x.uri),
        [uri],
      );
  }
  async function pull(g) {
    const res = await rt.readResource(g, uri);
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
    return body.items;
  }
  try {
    for (const [i, raw] of data.snapshots.entries()) {
      const line = { ...raw, at: Date.now() };
      const f = write("catalog", [line]);
      for (const g of goals) {
        if (!i) {
          const prefs = line.items.map((p) => ({
            sku: p.sku,
            goal: g,
            cap: 100000,
            minimum: 1000,
          }));
          assert.equal(
            invoke("enroll", db(g), f, write("prefs", prefs), "--consent")
              .count,
            8,
          );
        } else invoke("scan", db(g), f);
        if (i === 1)
          assert.equal(invoke("revoke", db(g), "OW-H").revoked, true);
      }
      if (!i || i === 2 || i === 3) await start();
      for (const g of goals) {
        const list = await pull(g);
        const step = {
          goal: g,
          index: i,
          candidates: list.map((c) => c.sku),
          confirmed: [],
          held: [],
        };
        for (const c of list) {
          assert.notEqual(c.sku, "OW-H");
          const bill = data.bills[i][c.sku];
          const { price, ...ref } = c;
          assert.equal(price, line.items.find((p) => p.sku === c.sku).price);
          const q = write("quote", {
            ...ref,
            total: bill.total ?? null,
            available: bill.status === 201,
            observed_ms: Date.now(),
          });
          const res = invoke("confirm", db(g), q);
          step[res.confirmed ? "confirmed" : "held"].push(c.sku);
          assert.equal(invoke("confirm", db(g), q).confirmed, false);
        }
        assert.deepEqual(step.confirmed, data.oracle[g][i]);
        assert.equal(invoke("scan", db(g), f).count, 0);
        assert.deepEqual(await pull(g), []);
        trace.steps.push(step);
      }
    }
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
