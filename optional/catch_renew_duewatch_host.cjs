"use strict";
// Isolated OpenClaw host. Only the synthetic device fixture replaces its file.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { setTimeout: sleep } = require("node:timers/promises");
const bridge = require("/lab/openclaw.cjs");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const file = "/tmp/device/local.json",
  py = "/usr/bin/python3";
const sku = (x) => "OW-" + x;
const keys = (body) => body.items.map(({ sku }) => sku);
async function until(target) {
  while (Date.now() < target) await sleep(Math.max(1, target - Date.now()));
}
function watch(letter, at, end) {
  return {
    sku: sku(letter),
    state: "active",
    receivedAt: Date.now(),
    until: end,
    cost: 100,
    hint: { reviewAt: at },
  };
}
function publish(watches) {
  const data = JSON.stringify({ format: "OfferWatch-Recheck-1", watches });
  fs.writeFileSync("/tmp/pending", data, { mode: 0o600 });
  fs.renameSync("/tmp/pending", file);
  return data;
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
  publish([]);
  let rt;
  async function stop() {
    if (rt) {
      await rt.dispose();
      await rt.joinCleanup?.();
      rt = null;
    }
  }
  async function start(names) {
    await stop();
    const cfg = {
      mcp: {
        servers: Object.fromEntries(
          names.map((name) => [name, bridge.server(file)]),
        ),
      },
    };
    fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg), { mode: 0o600 });
    rt = await createSessionMcpRuntime({
      sessionId: "duewatch-" + ++trace.sessions,
      cfg,
      workspaceDir: "/tmp/workspace",
      manifestRegistry: { plugins: [] },
    });
    const catalog = await rt.getCatalog();
    assert.deepEqual(catalog.tools, []);
    assert.deepEqual(Object.keys(catalog.servers).sort(), [...names].sort());
    for (const name of names) {
      assert.deepEqual(
        (await rt.listResources(name, {})).map((x) => x.uri),
        [bridge.uri],
      );
    }
  }
  // Capture every actual resource read plus every callback *after* revalidation.
  async function observe(origin, ms, before = () => {}, after = () => {}) {
    const calls = [],
      deliveries = [];
    const runtime = {
      async readResource(name, uri) {
        assert.equal(name, "prices");
        assert.equal(uri, bridge.uri);
        const begin = Date.now() - origin;
        before(calls.length);
        const response = await rt.readResource(name, uri);
        const end = Date.now() - origin;
        const body = JSON.parse(response.contents[0].text);
        calls.push([begin, end, body.state, keys(body)]);
        return response;
      },
    };
    const started = Date.now() - origin;
    const stats = await bridge.listen(
      runtime,
      file,
      (body) => {
        deliveries.push([Date.now() - origin, body.state, keys(body)]);
        after(deliveries.length);
      },
      { limitMs: ms, guardMs: 5000, diagnostics: true },
    );
    return {
      started,
      elapsed: Date.now() - origin - started,
      ms,
      calls,
      deliveries,
      stats,
    };
  }
  async function compare() {
    // Apply identical snapshots to separate MCP servers. No path consumes a watch.
    const base = Date.now() + 250;
    const a = watch("A", base + 350, base + 950),
      b = watch("B", base + 1350, base + 1950),
      c = watch("C", base + 1450, base + 2950),
      d = watch("D", base + 2050, base + 2250),
      e = watch("E", base + 3150, base + 3750),
      f = watch("F", base + 3150, base + 3750);
    const rows = [
      a,
      b,
      c,
      d,
      e,
      f,
      watch("G", null, base + 3900),
      watch("H", base + 1100, base + 1200),
    ];
    const edits = [];
    let latest;
    function commit(action) {
      const begin = Date.now() - base;
      latest = publish(rows);
      edits.push([action, begin, Date.now() - base]);
    }
    commit("initial");
    async function change() {
      await until(base + 630);
      commit("unchanged");
      await until(base + 875);
      b.state = "revoked";
      commit("revoke");
      await until(base + 1030);
      c.receivedAt = Date.now();
      c.hint.reviewAt = base + 2350;
      commit("later");
      await until(base + 1170);
      d.receivedAt = Date.now();
      d.hint.reviewAt = base + 1650;
      commit("earlier");
    }
    async function periodic(name, phase, step) {
      const calls = [];
      for (let at = phase; at < 4000; at += step) {
        await until(base + at);
        const begin = Date.now() - base;
        const result = await bridge.readNow(rt, { name });
        calls.push([begin, Date.now() - base, result.state, keys(result)]);
      }
      return calls;
    }
    const [signal, fast, even, odd] = await Promise.all([
      observe(base, 4400),
      periodic("fast", 0, 100),
      periodic("even", 0, 1000),
      periodic("odd", 500, 1000),
      change(),
    ]);
    assert.equal(fs.readFileSync(file, "utf8"), latest);
    return { edits, signal, fast, even, odd };
  }
  try {
    await start(["prices", "fast", "even", "odd"]);
    trace.comparison = await compare();
    // A superseded signal names R and S. A fresh MCP read names S and T.
    // The fixture changes R and T after the signal and before the actual read.
    const now = Date.now();
    const r = watch("R", now, now + 60000),
      s = watch("S", now, now + 60000);
    const rows = [r, s];
    publish(rows);
    trace.race = await observe(now, 750, (i) => {
      if (i === 0) {
        r.state = "revoked";
        rows.push(watch("T", Date.now(), now + 60000));
        publish(rows);
      }
    });
    const before = fs.readFileSync(file);
    await start(["prices"]);
    trace.restart = await observe(Date.now(), 650);
    assert.deepEqual(fs.readFileSync(file), before);
    for (const row of rows.slice(1)) row.state = "checked";
    // No interval reader, file change or other host wake source in this arm.
    const startIdle = Date.now();
    const u = watch("U", startIdle + 550, startIdle + 2400);
    rows.push(u);
    const idle = publish(rows);
    const stamp = fs.statSync(file).mtimeMs;
    trace.idle = await observe(startIdle, 1150);
    assert.equal(fs.statSync(file).mtimeMs, stamp);
    assert.equal(fs.readFileSync(file, "utf8"), idle);
    u.state = "checked";
    r.hint.extra = 1;
    publish(rows);
    trace.hold = await observe(
      Date.now(),
      750,
      (count) => {
        assert.ok(count <= 1);
      },
      (count) => {
        if (count === 1) {
          delete r.hint.extra;
          rows.push(watch("V", Date.now(), now + 60000));
          publish(rows);
        }
      },
    );
    rows.at(-1).state = "checked";
    publish(rows);
    await start(["prices"]);
    trace.closed = await observe(Date.now(), 500);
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
