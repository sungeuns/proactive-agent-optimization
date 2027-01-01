"use strict";
// Replay two separate first publications of r6. Only the local CLI writes the ledger.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const py = "/usr/bin/python3",
  flags = ["-I", "-B", "-S"];
const packet = "/tmp/current.json",
  head = "/tmp/marker.json",
  seller = "/lab/resume.py",
  ledger = "/lab/device.py";
const uri = "offerwatch://local/resume",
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
    rejected: [],
    witnesses: [],
    revoked: [],
  };

  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  const csv = (key) => "/tmp/" + key + ".csv";
  for (const key of ["first", "current", "partial", "repaired"])
    fs.writeFileSync(csv(key), input[key], { mode: 0o600, flag: "wx" });
  const prefs = put(
    "prefs",
    Array.from("ACFG", (k) => ({
      sku: "OW-" + k,
      mode: "continuous",
      cap: 100000,
    })),
  );
  function publish(key) {
    const now = Date.now();
    const args =
      key === "first"
        ? [seller, "publish", csv(key)]
        : ["/lab/project.py", csv(key), csv("current")];
    const raw = call(
      ...args,
      "--issued-ms",
      String(now),
      "--until-ms",
      String(now + 60000),
    );
    assert.equal(raw.stderr, "");
    fs.writeFileSync(packet, raw.stdout, { mode: 0o600 });
    fs.writeFileSync(head, call(seller, "head", packet).stdout, {
      mode: 0o600,
    });
  }
  async function branch(key) {
    const db = "/tmp/" + key + ".db";
    assert.equal(fs.existsSync(db), false);
    const local = (op, ...args) => run(ledger, db, op, packet, head, ...args);
    const cfg = {
      mcp: {
        servers: {
          prices: {
            command: py,
            enabled: true,
            args: [...flags, "/lab/mcp.py", db, packet, head],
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
        sessionId: "tracegap-" + ++trace.sessions,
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

    async function pull(expected, state = "ready", rev = 6) {
      const before = fs.readFileSync(db);
      const response = await rt.readResource("prices", uri);
      assert.equal(response.contents.length, 1);
      const [content] = response.contents;
      assert.equal(content.uri, uri);
      const body = JSON.parse(content.text);
      const items = Array.from(expected, (k) => ({
        sku: "OW-" + k,
        total: 100000,
        revision: rev,
      }));
      assert.deepEqual(body, { state, items });
      assert.deepEqual(fs.readFileSync(db), before);
      trace.reads++;
      trace.snapshots.push(body.items.map((c) => c.sku));
      trace.states.push(state);
    }

    publish("first");
    assert.deepEqual(local("join", prefs, "--consent"), { count: 4 });
    const withdrawal = run(ledger, db, "revoke", "OW-G");
    assert.deepEqual(withdrawal, { revoked: true });
    trace.revoked.push(withdrawal.revoked);
    try {
      await start();
      await pull("");
      publish(key);
      await pull("", "hold");
      const candidates = local("check").items;
      const partial = key === "partial";
      assert.deepEqual(
        candidates,
        partial
          ? []
          : [
              { sku: "OW-A", total: 100000, revision: 6, witness: 2 },
              { sku: "OW-F", total: 100000, revision: 6, witness: 5 },
            ],
      );
      trace.witnesses.push(candidates.map((c) => [c.sku, c.witness]));
      await pull(partial ? "" : "AF");
      if (partial) {
        const before = fs.readFileSync(db);
        publish("repaired");
        assert.equal(exec(2, ledger, db, "check", packet, head).stdout, "");
        assert.deepEqual(fs.readFileSync(db), before);
        trace.rejected.push("changed_same_revision");
        await pull("", "hold");
      } else {
        await start();
        await pull("AF");
      }
    } finally {
      await stop();
    }
  }
  await branch("partial");
  await branch("repaired");
  return trace;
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
