"use strict";
// Keep one current quote, one merchant backup and a separate local watch ledger.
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
    enrollments: [],
    candidates: [],
    accepted: [],
    revoked: null,
  };

  const input = JSON.parse(fs.readFileSync(0, "utf8"));

  assert.equal(input.boards.length, 6);
  const db = "/tmp/private.db",
    archive = "/tmp/merchant.db",
    store = "/lab/keepsake.py",
    csv = "/tmp/current.csv",
    marker = "/tmp/backup.json";
  function advance(rev) {
    // Only a single CSV slot exists. The restore process never receives a past CSV.
    fs.writeFileSync(csv, input.boards.shift(), { mode: 0o600 });
    const out = call(
      store,
      "save",
      archive,
      csv,
      ...(rev === 1 ? [] : ["--previous", marker]),
    );
    assert.equal(out.stderr, "");
    assert.equal(JSON.parse(out.stdout).revision, rev);
    if (rev === 6) fs.copyFileSync(marker, "/tmp/stale.json");
    fs.writeFileSync(marker, out.stdout, { mode: 0o600 });
  }
  function restore(rev) {
    const now = Date.now();
    const limits = [
      "--issued-ms",
      String(now),
      "--until-ms",
      String(now + 60000),
    ];
    const args = [store, "restore", archive, csv];
    const before = fs.readFileSync(archive);
    if (rev === 6) {
      const stale = exec(2, ...args, "/tmp/stale.json", ...limits);
      assert.equal(stale.stdout, "");
      trace.rejected.push("stale_merchant_marker");
    }
    const raw = call(...args, marker, ...limits);
    assert.equal(raw.stderr, "");
    assert.equal(JSON.parse(raw.stdout).revision, rev);
    assert.deepEqual(fs.readFileSync(archive), before);
    fs.writeFileSync(packet, raw.stdout, { mode: 0o600 });
    fs.writeFileSync(head, call(seller, "head", packet).stdout, {
      mode: 0o600,
    });
  }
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
      sessionId: "keepsake-" + ++trace.sessions,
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
    const before = fs.readFileSync(db);
    const response = await rt.readResource("prices", uri);
    assert.equal(response.contents.length, 1);
    const [content] = response.contents;
    assert.equal(content.uri, uri);
    const body = JSON.parse(content.text);
    const items = expected.map(({ sku, total, revision }) => ({
      sku,
      total,
      revision,
    }));
    assert.deepEqual(body, { state, items });
    assert.deepEqual(fs.readFileSync(db), before);
    trace.reads++;
    trace.snapshots.push(body.items.map((c) => c.sku));
    trace.states.push(state);
  }

  function join(rev) {
    const list = input.groups[rev];
    const prefs = put("local-" + rev, list);
    const { count } = local("join", prefs, "--consent");
    trace.enrollments.push([rev, list.length, count]);
  }
  try {
    advance(1);
    restore(1);
    join(1);
    await start();
    await pull([]);
    for (let i = 2; i <= 6; i++) {
      advance(i);
      if (i === 4) {
        restore(i);
        join(i);
      }
    }
    assert.deepEqual(input.boards, []);
    restore(6);
    await pull([], "hold");
    trace.candidates = local("check").items;
    assert.equal(trace.candidates.length, 21);
    await pull(trace.candidates);
    const withdrawal = run(ledger, db, "revoke", "OW-G");
    assert.deepEqual(withdrawal, { revoked: true });
    trace.revoked = "OW-G";
    const remaining = trace.candidates.filter(
      (row) => row.sku !== trace.revoked,
    );
    assert.equal(remaining.length, 20);
    await pull(remaining);
    await start();
    await pull(remaining);
    for (const item of remaining) {
      const { accepted } = local("accept", item.sku, csv);
      assert.deepEqual(accepted, item);
      trace.accepted.push(accepted.sku);
    }
    assert.deepEqual(local("accept", "OW-F", csv), { accepted: null });
    trace.rejected.push("duplicate_accept");
    await pull([]);
    await start();
    await pull([]);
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
