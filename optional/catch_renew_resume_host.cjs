"use strict";
// Synthetic staggered revisions. OpenClaw can only read pending items. Local CLI owns all writes.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const db = "/tmp/trial.db",
  py = "/usr/bin/python3",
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
  };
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
      sessionId: "resume-" + ++trace.sessions,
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

  const skus = Array.from("ABCDEF", (k) => "OW-" + k);
  const prefs = put(
    "prefs",
    skus.map((sku) => ({
      sku,
      mode: sku === "OW-B" ? "skip" : "continuous",
      cap: 100000,
    })),
  );
  const local = (op, ...args) => run(ledger, db, op, packet, head, ...args);
  function capture(r, prev, ttl = 60000) {
    const csv = "/tmp/r" + r + ".csv";
    const lines = ["shop,zone,revision,sku,unit,shipping,fee,stock,held"];
    for (const sku of skus) {
      const held = Number(r === 3 && ["OW-A", "OW-B", "OW-C"].includes(sku));
      const fee = Number(
        (r === 2 && sku !== "OW-F") || (r === 4 && sku === "OW-C"),
      );
      lines.push(
        ["demo", "04524", "r" + r, sku, 96000, 4000, fee, 1, held].join(","),
      );
    }
    fs.writeFileSync(csv, lines.join("\n") + "\n", { mode: 0o600 });
    const now = Date.now(),
      until = now + ttl;
    const raw = "/tmp/r" + r + ".json";
    const out = call(
      seller,
      "publish",
      csv,
      "--issued-ms",
      String(now),
      "--until-ms",
      String(until),
      ...(prev ? ["--previous", prev.raw] : []),
    );
    fs.writeFileSync(raw, out.stdout, { mode: 0o600 });
    const mark = put("h" + r, run(seller, "head", raw));
    return { csv, raw, mark, until };
  }
  function show(r, marker = r) {
    fs.copyFileSync(r.raw, packet);
    fs.copyFileSync(marker.mark, head);
  }
  async function pull(expected, state = "ready", rev = 5) {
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
  const first = capture(1);
  show(first);
  assert.equal(local("join", prefs, "--consent").count, 6);
  try {
    await start();
    await pull("");
    const r2 = capture(2, first),
      r3 = capture(3, r2),
      r4 = capture(4, r3),
      r5 = capture(5, r4);
    show(r5);
    await pull("", "hold");
    assert.equal(local("check").items.length, 4);
    await pull("BCDE");
    await start();
    await pull("BCDE");
    assert.deepEqual(run(ledger, db, "revoke", "OW-D"), { revoked: true });
    await pull("BCE");
    show(r5, first);
    await pull("", "hold");
    trace.rejected.push("mismatched_head");
    show(first);
    await pull("", "hold");
    trace.rejected.push("rollback");
    assert.equal(exec(2, ledger, db, "check", packet, head).stdout, "");
    show(r5);
    const wrong = "/tmp/wrong.csv";
    fs.writeFileSync(
      wrong,
      fs.readFileSync(r5.csv, "utf8").replace("OW-B,96000", "OW-B,96001"),
    );
    assert.deepEqual(local("accept", "OW-B", wrong), { accepted: null });
    trace.rejected.push("different_total");
    assert.equal(
      exec(2, ledger, db, "accept", packet, head, "OW-B", r4.csv).stdout,
      "",
    );
    trace.rejected.push("old_quote");
    await pull("BCE");
    assert.deepEqual(local("accept", "OW-B", r5.csv), {
      accepted: { sku: "OW-B", total: 100000, revision: 5, witness: 2 },
    });
    assert.deepEqual(local("accept", "OW-B", r5.csv), { accepted: null });
    trace.rejected.push("duplicate");
    await pull("CE");
    const r6 = capture(6, r5, 2400);
    show(r6);
    assert.equal(local("check").items.length, 2);
    await pull("CE", "ready", 6);
    await new Promise((res) =>
      setTimeout(res, Math.max(1, r6.until + 10 - Date.now())),
    );
    await pull("", "hold");
    trace.rejected.push("expired");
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
