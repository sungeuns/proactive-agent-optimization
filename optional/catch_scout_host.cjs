"use strict";
// Isolated test driver. Session subprocesses receive a public catalog only.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { setTimeout: wait } = require("node:timers/promises");
const app = "/lab/wake.pyz";
const py = "/usr/bin/python3";
const flags = ["-I", "-B", "-S"];
const root = "/lab/openclaw";
const entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const cwd = "/tmp/workspace";
const feed = "/tmp/catalog.jsonl";
const latest = "offerwatch://local/latest";
const journal = "offerwatch://local/journal";
const hash = (data) => createHash("sha256").update(data).digest("hex");
const read = (path) => fs.readFileSync(path, "utf8");
const opt = { encoding: "utf8", timeout: 12000 };
const stages = ["first", "resume", "rewrite", "trace"];
const source = [
  [100, { BOOK: 99000 }],
  [101, { BOOK: 120000, NEW: 120000 }],
  [102, { BOOK: 99000, NEW: 99000 }],
];
function fixture(n, rewrite = false) {
  const tables = source.slice(0, n);
  if (rewrite) tables[0] = [100, { BOOK: 98000 }];
  return execFileSync(py, [...flags, app, "publish", "Store"], {
    ...opt,
    env: {},
    input: JSON.stringify(tables),
  });
}
function replace(text) {
  fs.writeFileSync(feed + ".new", text, { flag: "wx" });
  fs.renameSync(feed + ".new", feed);
}
// Trace only the method, never the request body or response. The MCP client
// and the actual stdio server still control framing, replies and shutdown.
const relay = `
import json,subprocess,sys
with subprocess.Popen(sys.argv[1:],env={},stdin=subprocess.PIPE) as p:
    with open('/tmp/methods.log','x') as log:
        for line in sys.stdin.buffer:
            packet=json.loads(line)
            method=packet.get('method','response')
            print(method,file=log,flush=True)
            p.stdin.write(line)
            p.stdin.flush()
    p.stdin.close()
    p.wait(timeout=3)
`;
async function session(stage) {
  assert(stages.includes(stage));
  const traced = stage === "trace";
  const args = [...flags, app, "mcp", "Store", feed];
  const cfg = {
    mcp: {
      servers: {
        shop: {
          command: py,
          args: traced ? [...flags, "-c", relay, py, ...args] : args,
          enabled: true,
        },
      },
    },
  };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const { createSessionMcpRuntime } = await import(entry);
  const runtime = await createSessionMcpRuntime({
    sessionId: "scout-" + stage,
    workspaceDir: cwd,
    cfg,
    manifestRegistry: { plugins: [] },
  });
  const result = {
    reads: 0,
    lengths: [],
    subscription_methods: [
      "subscribeResource",
      "subscribeResources",
      "listen",
      "listenForResourceChanges",
    ].filter((k) => typeof runtime[k] === "function"),
  };
  async function pair() {
    const fields = [];
    for (const [uri, mimeType] of [
      [latest, "application/json"],
      [journal, "application/x-ndjson"],
      [latest, "application/json"],
    ]) {
      const response = await runtime.readResource("shop", uri);
      const text = response.contents[0].text;
      assert.equal(typeof text, "string");
      assert.deepEqual(response, { contents: [{ uri, mimeType, text }] });
      result.reads++;
      fields.push(text);
    }
    const [card, body, again] = fields;
    assert.equal(again, card);
    const n = body.split("\n").length - 1;
    assert.ok(body.endsWith("\n"));
    assert.deepEqual(JSON.parse(card), {
      bytes: Buffer.byteLength(body),
      end: 99 + n,
      lines: n,
      series: "Store",
      sha256: hash(body),
    });
    result.lengths.push(n);
    return body;
  }
  try {
    const catalog = await runtime.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers), ["shop"]);
    assert.equal(catalog.servers.shop.title, "offerwatch-pages");
    assert.equal(catalog.servers.shop.toolCount, 0);
    assert.deepEqual(catalog.tools, []);
    assert.deepEqual(
      (await runtime.listResources("shop", {})).map((r) => r.uri),
      [latest, journal],
    );
    result.body = await pair();
    if (traced) {
      for (const n of [2, 3]) {
        replace(fixture(n));
        await wait(300);
      }
      result.before_read = read("/tmp/methods.log")
        .trim()
        .split("\n")
        .filter((m) => m === "resources/read").length;
      result.body = await pair();
    }
  } finally {
    await runtime.dispose();
    await runtime.joinCleanup?.();
  }
  if (traced) {
    const logs = read("/tmp/methods.log").trim().split("\n");
    result.traced_reads = logs.filter((m) => m === "resources/read").length;
    result.traced_subscribe = logs.filter(
      (m) => m === "resources/subscribe",
    ).length;
    result.traced_listen = logs.filter(
      (m) => m === "subscriptions/listen",
    ).length;
  }
  return result;
}
// A fresh private Python process for every transition. Only verified bytes
// from the session's readResource call go to the decision maker.
const privateStep = `
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tools import offerwatch_catch_wake as wake
key,operation,time=sys.argv[2:]
now=int(time)
db=Path('/tmp/device')/(key+'.db')
if operation=='arm':
    watch=dict(series='Store',sku='NEW' if key=='unlisted' else 'BOOK',cap=100000,stop=500)
    result=wake.device.handle(db,['arm',now],watch)
elif operation=='withdraw':
    result=wake.device.handle(db,['withdraw'])
else:
    raw=sys.stdin.buffer.read()
    end=wake.source.metadata(raw,'Store')['end']
    result=wake.consume(db,wake.Snapshot('Store',end,raw),lambda:now)
print(json.dumps(result))
`;
function step(key, op, ms, body = "") {
  const result = JSON.parse(
    execFileSync(py, [...flags, "-c", privateStep, app, key, op, String(ms)], {
      ...opt,
      input: body,
      env: {},
    }),
  );
  assert.deepEqual(
    [result.sent, result.scheduled, result.may_display],
    [false, false, false],
  );
  if (result.status === "fetch") {
    assert.equal(result.end, 102);
    assert.equal(result.claimed_ms, ms);
  }
  return result.status;
}
function main() {
  assert.deepEqual(process.argv.slice(2), []);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const path of ["/home", "/tmp/config.json", "/tmp/state", feed])
    assert.equal(fs.existsSync(path), false);
  for (const path of [root, cwd, app, __filename, "/lab/node"])
    assert.throws(() => fs.accessSync(path, fs.constants.W_OK), {
      code: "EROFS",
    });
  const interfaces = read("/proc/net/dev")
    .trim()
    .split("\n")
    .slice(2)
    .map((s) => s.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  const pkg = JSON.parse(read(root + "/package.json"));
  const sdk = JSON.parse(
    read(root + "/node_modules/@modelcontextprotocol/client/package.json"),
  );
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, "2026.12.12");
  assert.equal(sdk.name, "@modelcontextprotocol/client");
  const proof = {
    openclaw: pkg.version,
    sdk: sdk.version,
    node: process.versions.node,
    python: execFileSync(py, [...flags, "--version"], opt)
      .trim()
      .split(" ")[1],
    runtime_entry: hash(fs.readFileSync(entry)),
    bundle: hash(fs.readFileSync(app)),
    interfaces,
    temporary_config: true,
    readonly_inputs: true,
    live_gateway: false,
    model_calls: 0,
    synthetic_clock: true,
    tools: 0,
    resources: 2,
    sessions: {},
    device: {},
  };
  function visit(stage, n, rewrite = false) {
    const { body, ...audit } = JSON.parse(
      execFileSync("/lab/node", [__filename, stage], {
        ...opt,
        timeout: 25000,
      }),
    );
    assert.equal(body, fixture(n, rewrite));
    proof.sessions[stage] = audit;
    return body;
  }
  const keys = ["existing", "unlisted", "optout", "late", "history"];
  fs.mkdirSync("/tmp/device");
  for (const k of keys) assert.equal(step(k, "arm", 99900), "armed");
  replace(fixture(1));
  const first = visit("first", 1);
  const outcomes = proof.device;
  outcomes.initial = keys.map((k) => step(k, "read", 100060, first));
  assert.equal(step("optout", "withdraw", 101010), "withdrawn");
  replace(fixture(2));
  replace(fixture(3));
  const resumed = visit("resume", 3);
  outcomes.existing = step("existing", "read", 102060, resumed);
  outcomes.repeat = step("existing", "read", 102061, resumed);
  outcomes.unlisted = step("unlisted", "read", 102060, resumed);
  outcomes.optout = step("optout", "read", 102060, resumed);
  outcomes.late = step("late", "read", 103370, resumed);
  assert.equal(step("new", "arm", 102010), "armed");
  outcomes.new = step("new", "read", 103010, resumed);
  replace(fixture(3, true));
  const changed = visit("rewrite", 3, true);
  assert.equal(
    changed.split("\n").slice(1).join("\n"),
    resumed.split("\n").slice(1).join("\n"),
  );
  outcomes.history = step("history", "read", 102060, changed);
  outcomes.restored = step("history", "read", 102061, resumed);
  replace(first);
  visit("trace", 3);
  return proof;
}
async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  process.umask(0o077);
  const result =
    process.argv.length === 2 ? main() : await session(process.argv[2]);
  process.stdout.write(JSON.stringify(result) + "\n");
}
run()
  .then(() => process.exit(0))
  .catch((err) => {
    const lines = String(err.stack)
      .split("\n")
      .filter((s) => s.includes("/lab/worker.cjs:"))
      .join(" ");
    process.stderr.write(
      "Isolated Scout host check failed " +
        (Number.isInteger(err.code) ? err.code : "") +
        " " +
        lines.trim() +
        "\n",
    );
    process.exit(1);
  });
