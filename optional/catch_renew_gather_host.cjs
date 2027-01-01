"use strict";
// Synthetic staggered revisions. OpenClaw can only read pending items. Local CLI owns all writes.
const fs = require("node:fs"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const db = "/tmp/trial.db",
  py = "/usr/bin/python3",
  flags = ["-I", "-B", "-S"];
const watch = "/lab/watch.py",
  updates = "/lab/updates.py";
const uri = "offerwatch://local/check-price",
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
    revisions: [],
    rejected: [],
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
      sessionId: "gather-" + ++trace.sessions,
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

  const skus = ["OW-A", "OW-B", "OW-C", "OW-D", "OW-E", "OW-F"];
  const prefs = put(
    "prefs",
    skus.map((sku) => ({ sku, goal: "save", cap: 100000, minimum: 1000 })),
  );
  function write(filename, text) {
    const file = "/tmp/" + filename;
    fs.writeFileSync(file, text, { mode: 0o600 });
    return file;
  }
  function release(rev, prior) {
    const csv = ["shop,zone,revision,sku,unit,shipping,fee,stock,held"];
    for (const sku of skus) {
      const fee = Number(rev === 3 && sku === "OW-F");
      const held = Number(rev === 3 && sku === "OW-C");
      csv.push(
        [
          "demo",
          "04524",
          "r" + rev,
          sku,
          rev === 1 ? 99500 : 98500,
          500,
          fee,
          1,
          held,
        ].join(","),
      );
    }
    const raw = csv.join("\n") + "\n",
      source = write("source" + rev + ".csv", raw);
    const now = Date.now();
    const marker = put(
      "marker" + rev,
      run(
        updates,
        "head",
        source,
        "--issued-ms",
        String(now),
        "--until-ms",
        String(now + 45000),
      ),
    );
    let local = source,
      delta;
    if (prior) {
      const diff = run(updates, "diff", prior.local, source);
      delta = put("delta" + rev, diff);
      const merged = call(updates, "apply", prior.local, delta, marker).stdout;
      assert.equal(merged, raw);
      local = write("local" + rev + ".csv", merged);
      trace.revisions.push({ to: rev, changed: Object.keys(diff.changes) });
    }
    const offers = run(updates, "watch", local, marker);
    const snapshot = put("watch" + rev, offers);
    assert.equal(offers.length, 1);
    assert.equal(offers[0].at, now);
    assert.equal(offers[0].items.length, skus.length);
    if (rev === 3) {
      const [, , c, , , f] = offers[0].items;
      assert.deepEqual(c, { sku: "OW-C", price: 99000, available: false });
      assert.deepEqual(f, { sku: "OW-F", price: 99001, available: true });
      trace.hold = c;
      trace.fee = f;
    }
    return { local, delta, marker, snapshot };
  }
  function reject(name, ...args) {
    const r = exec(2, ...args);
    assert.equal(r.stdout, "");
    assert.match(r.stderr, /error:/);
    trace.rejected.push(name);
  }
  async function checkScan(revision, expected) {
    assert.equal(
      run(watch, "scan", db, revision.snapshot).count,
      expected.length,
    );
    const pending = await pull();
    assert.deepEqual(
      pending.map((c) => c.sku),
      expected,
    );
    assert.ok(pending.every((c) => c.price === 99000));
    return pending;
  }
  const r1 = release(1);
  assert.equal(
    run(watch, "enroll", db, r1.snapshot, prefs, "--consent").count,
    skus.length,
  );
  try {
    await start();
    assert.deepEqual(await pull(), []);
    const r2 = release(2, r1);
    const offers = await checkScan(r2, skus);
    const r3 = release(3, r2);
    const reduced = await checkScan(r3, ["OW-A", "OW-B", "OW-D", "OW-E"]);
    // Stop and dispose the native MCP runtime and create a second session.
    await start();
    assert.deepEqual(await pull(), reduced);
    reject("wrong_base", updates, "apply", r1.local, r3.delta, r3.marker);
    reject("old_marker", updates, "apply", r2.local, r3.delta, r2.marker);
    reject("stale_catalog", updates, "watch", r2.local, r3.marker);
    reject("old_snapshot", watch, "scan", db, r2.snapshot);
    assert.deepEqual(await pull(), reduced);
    assert.equal(run(watch, "revoke", db, "OW-E").revoked, true);
    assert.deepEqual(
      await pull(),
      reduced.filter((c) => c.sku !== "OW-E"),
    );
    const r4 = release(4, r3);
    const restored = await checkScan(
      r4,
      skus.filter((sku) => sku !== "OW-E"),
    );
    // C and F are eligible again but a quote from the earlier sale is stale.
    for (const candidate of offers.filter((c) =>
      ["OW-C", "OW-F"].includes(c.sku),
    )) {
      const { price, ...ref } = candidate;
      const quote = put("quote", {
        ...ref,
        total: price,
        observed_ms: Date.now(),
        available: true,
      });
      assert.deepEqual(run(watch, "confirm", db, quote), { confirmed: false });
      trace.rejected.push("stale_quote_" + candidate.sku);
    }
    assert.deepEqual(await pull(), restored);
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
