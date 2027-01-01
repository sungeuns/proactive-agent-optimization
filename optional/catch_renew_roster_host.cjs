"use strict";
// Isolated OpenClaw session runtime only. Never set the real user's configuration.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const { setTimeout: wait } = require("node:timers/promises");
const app = "/lab/roster.pyz",
  root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const uri = "offerwatch://local/cart-checks",
  cwd = "/tmp/workspace";
const arms = ["current", "history", "observed"];
const flags = ["-I", "-B", "-S", app],
  py = "/usr/bin/python3";
const db = (a) => "/tmp/device/" + a + ".db";
const file = (a) => "/tmp/" + a + ".csv";
const read = (p) => fs.readFileSync(p, "utf8");
const local = (...args) =>
  JSON.parse(
    execFileSync(py, [...flags, ...args], {
      encoding: "utf8",
      env: {},
      timeout: 8000,
    }),
  );
const sku = (n) => "R" + String(n).padStart(4, "0");
const names = Array.from({ length: 1000 }, (_, i) => sku(i));
const digest = (p) =>
  createHash("sha256").update(fs.readFileSync(p)).digest("hex");
const observer = String.raw`
import subprocess,sys,json
with subprocess.Popen(sys.argv[2:],env={},stdin=subprocess.PIPE) as p:
    with open(sys.argv[1],"x") as f:
        for line in sys.stdin.buffer:
            msg=json.loads(line)
            method=msg.get("method","reply")
            if method=="resources/read":
                assert msg["params"]["uri"]=="offerwatch://local/cart-checks"
            assert not any(x in line for x in [b"100000",b"R000",b"budget"])
            print(method,file=f,flush=True)
            p.stdin.write(line)
            p.stdin.flush()
    p.stdin.close()
    p.wait(timeout=3)
`;
function publicCSV(start, versions) {
  let text =
    "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
  for (const r of versions) {
    for (const [i, s] of names.entries()) {
      const k = i % 10;
      let u = 96000,
        f = 4000,
        ok = 1;
      if (r === 1 && k === 0) u = 97000;
      if (r === 2) {
        if ([1, 3, 4, 5, 6, 8].includes(k)) u = 97000;
        if (k === 2) f++;
        if (k === 4) ok = 0;
        if (k === 9) {
          u = 99000;
          f = 1000;
        }
      }
      if (r === 3) {
        if (k === 1 || k === 2) u = 97000;
        if (k === 9) {
          u = 94000;
          f = 6000;
        }
      }
      if (r === 4) {
        if (k === 5) f++;
        if (k === 6) ok = 0;
      }
      text +=
        [
          "Demo",
          s,
          "04524",
          r,
          start - 5000 + r * 1000,
          u,
          f,
          ok,
          start + 27000,
        ].join(",") + "\n";
    }
  }
  return text;
}
function checkEnv() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert(!fs.existsSync("/home"));
  for (const f of [cwd, app, __filename, root, "/lab/node"])
    assert.throws(() => fs.accessSync(f, fs.constants.W_OK), { code: "EROFS" });
  const net = read("/proc/net/dev")
    .trim()
    .split("\n")
    .slice(2)
    .map((l) => l.split(":")[0].trim());
  assert.deepEqual(net, ["lo"]);
  process.umask(0o077);
}
async function session(stage) {
  const servers = {},
    logs = {};
  for (const a of arms) {
    logs[a] = "/tmp/log-" + a + stage;
    servers[a] = {
      command: py,
      args: [
        "-I",
        "-B",
        "-S",
        "-c",
        observer,
        logs[a],
        py,
        ...flags,
        "mcp",
        db(a),
        file(a),
      ],
      enabled: true,
    };
  }
  const cfg = { mcp: { servers } };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const { createSessionMcpRuntime } = await import(entry);
  const rt = await createSessionMcpRuntime({
    sessionId: "roster-" + stage,
    cfg,
    workspaceDir: cwd,
    manifestRegistry: { plugins: [] },
  });
  const out = {};
  try {
    const catalog = await rt.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers).sort(), arms.slice().sort());
    assert.deepEqual(catalog.tools, []);
    for (const a of arms) {
      assert.equal(catalog.servers[a].title, "offerwatch-roster");
      const resources = await rt.listResources(a, {});
      assert.deepEqual(
        resources.map((x) => x.uri),
        [uri],
      );
    }
    for (const a of arms) {
      const response = await rt.readResource(a, uri);
      const text = response.contents[0].text;
      const result = JSON.parse(text);
      assert.deepEqual(response, {
        contents: [{ uri, mimeType: "application/json", text }],
      });
      const ids = result.items.map((x) => x.sku);
      const t = Number(read("/tmp/start"));
      for (const x of result.items)
        assert.deepEqual(x, {
          sku: x.sku,
          revision: stage === "resume" ? 4 : 3,
          total: 100000,
          until: t + 27000,
        });
      assert.deepEqual(Object.keys(result).sort(), ["items", "status"]);
      out[a] = { ids, status: result.status, bytes: Buffer.byteLength(text) };
    }
    if (stage === "resume") {
      for (const a of arms)
        assert.equal(local("revoke", db(a), "R0000").status, "revoked");
      await wait(650);
      for (const a of arms) {
        const methods = read(logs[a]).trim().split("\n");
        out[a].idleReads =
          methods.filter((x) => x === "resources/read").length - 1;
        const after = JSON.parse(
          (await rt.readResource(a, uri)).contents[0].text,
        );
        out[a].after = after.items.map((x) => x.sku);
      }
    }
  } finally {
    await rt.dispose();
    await rt.joinCleanup?.();
  }
  for (const a of arms) out[a].methods = read(logs[a]).trim().split("\n");
  return out;
}
function lab() {
  const t = Date.now();
  const limits = "/tmp/device/preferences.csv";
  fs.mkdirSync("/tmp/device", { mode: 0o700 });
  fs.writeFileSync("/tmp/start", String(t));
  fs.writeFileSync(
    limits,
    "sku,budget_krw\n" +
      names
        .slice(0, 80)
        .map((s) => s + ",100000\n")
        .join(""),
    { mode: 0o600 },
  );
  const byteCounts = {};
  for (const a of arms) {
    byteCounts[a] = [];
    const put = (versions) => {
      const body = publicCSV(t, versions);
      fs.writeFileSync(file(a), body);
      byteCounts[a].push(Buffer.byteLength(body));
    };
    put([1]);
    assert.deepEqual(local("enroll", db(a), file(a), limits, "--consent"), {
      status: "watching",
      count: 80,
    });
    for (let i = 8; i < 80; i += 10)
      assert.equal(local("revoke", db(a), sku(i)).status, "revoked");
    if (a === "observed") {
      put([2]);
      assert.deepEqual(
        local("inspect", db(a), file(a)).items.map((x) => x.sku),
        names.slice(0, 80).filter((_, i) => i % 10 === 0),
      );
    }
    put([3]);
  }
  const visit = (stage) =>
    JSON.parse(
      execFileSync("/lab/node", [__filename, stage], {
        encoding: "utf8",
        timeout: 26000,
      }),
    );
  const first = visit("first");
  for (const a of arms) {
    const body = publicCSV(t, a === "history" ? [1, 2, 3, 4] : [4]);
    fs.writeFileSync(file(a), body);
    byteCounts[a].push(Buffer.byteLength(body));
  }
  const resume = visit("resume");
  const elapsed = Date.now() - t;
  assert(elapsed < 25000);
  return {
    openclaw: JSON.parse(read(root + "/package.json")).version,
    sdk: JSON.parse(
      read(root + "/node_modules/@modelcontextprotocol/client/package.json"),
    ).version,
    entry: digest(entry),
    app: digest(app),
    node: process.versions.node,
    elapsed,
    byteCounts,
    first,
    resume,
  };
}
(async () => {
  checkEnv();
  const out =
    process.argv.length === 2 ? lab() : await session(process.argv[2]);
  process.stdout.write(JSON.stringify(out) + "\n");
})()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
