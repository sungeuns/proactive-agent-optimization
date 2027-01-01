"use strict";
// Only the throwaway, network-isolated runtime created by the Python harness.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { setTimeout: wait } = require("node:timers/promises");
const app = "/lab/delta.zip";
const py = "/usr/bin/python3";
const flags = ["-I", "-B", "-S"];
const root = "/lab/openclaw";
const entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const cwd = "/tmp/workspace";
const head = "offerwatch://local/head";
const updates = "offerwatch://local/updates";
const hash = (data) => createHash("sha256").update(data).digest("hex");
const read = (path) => fs.readFileSync(path, "utf8");
const opt = { encoding: "utf8", timeout: 12000 };
const stages = [
  "enroll",
  "resume",
  "evicted",
  "wait",
  "each",
  "timer",
  "large",
];
const sku = (i) => "S" + String(i).padStart(4, "0");
function board(tick, n = 100) {
  const at = 1000 + 10 * tick;
  const offers = [];
  for (let i = 1; i <= n; i++) {
    if ((i === 2 && tick >= 2) || (i === 7 && tick >= 6)) continue;
    const b =
      (i === 1 && tick >= 1) ||
      (i === 3 && tick === 1 && n === 100) ||
      (i === 4 && tick >= 2) ||
      ([5, 6].includes(i) && tick >= 3) ||
      ([7, 8].includes(i) && tick >= 5) ||
      ([9, 10].includes(i) && tick >= 6);
    const end = b && i === 6 ? 1040 : b && i === 10 ? 1070 : 1300;
    offers.push({
      sku: sku(i),
      start: 900,
      end,
      price: 95000,
      episode: hash(String(i) + ":" + b).slice(0, 32),
      active: at < end && !(i === 8 && tick >= 6),
    });
  }
  return {
    version: 1,
    store: "test",
    channel: "mobile",
    currency: "KRW",
    at,
    offers,
  };
}
const dcode = String.raw`
import sys,json,pathlib
sys.path.insert(0,sys.argv[1])
from tools import offerwatch_catch_delta as api
op,kind=sys.argv[2:]
db="/tmp/"+kind
x=json.load(sys.stdin)
if op=="publish":
    result=[api.publish(db,b,keep=3) for b in x]
elif op=="cursor":
    result=api.cursor(db)
elif op=="enroll":
    result=api.initialize(db,x)
    for i in range(1,11):
        assert api.device(db,"arm",dict(sku=f"S{i:04}",limit=100000,now=x["at"]*1000))["status"]=="watching"
elif op=="cancel":
    result=api.device(db,"cancel",dict(sku="S0004"))["status"]
else:
    api.install(db,x)
    b=api.local(db)
    now=b["at"]*1000
    if x["kind"]=="same":
        now+=500
    held=pathlib.Path("/tmp/"+kind+".quote")
    stale=None
    if held.exists():
        request=json.loads(held.read_text())
        request["now"]=now+1
        stale=api.device(db,"confirm",request)["status"]
        held.unlink()
    checked=api.device(db,"inspect",dict(now=now+20))["requests"]
    replies={}
    for event in checked:
        s=event["sku"]
        item=api.rows(b)[s]
        q={key:b[key] for key in ("store","currency","channel")}
        q.update({key:item[key] for key in ("sku","price","end","active","episode")})
        q.update(stock=True,checked_ms=now+50,fee=6000 if s=="S0008" else 4000)
        request=dict(sku=s,ticket=event["ticket"],quote=q,now=now+70)
        if s=="S0007":
            held.write_text(json.dumps(request))
            replies[s]="pending"
        else:
            reply=api.device(db,"confirm",request)
            replies[s]=reply["status"]
            if reply["status"]=="local_card":
                assert reply["total"]==99000
            assert api.device(db,"confirm",request)["status"]=="spent"
    result=dict(board=b,replies=replies,stale=stale)
print(json.dumps(result))
`;
function step(op, key, data = null) {
  return JSON.parse(
    execFileSync(py, [...flags, "-c", dcode, app, op, key], {
      ...opt,
      env: {},
      input: JSON.stringify(data),
    }),
  );
}
// Count methods only. No packet, query strings or bodies retained.
const relay = String.raw`
import json,re,subprocess,sys
with subprocess.Popen(sys.argv[2:],env={},stdin=subprocess.PIPE) as p:
    with open(sys.argv[1],"x") as f:
        for line in sys.stdin.buffer:
            obj=json.loads(line)
            method=obj.get("method","response")
            if method=="resources/read":
                uri=obj["params"]["uri"]
                assert re.fullmatch("offerwatch://local/(head|updates(/[0-9a-f]{64})?)",uri)
                assert set(obj["params"])<={"uri","_meta"}
                assert not re.search(rb'"(sku|price|limit|ticket|quote|reviewed)"|S[0-9]{4}',line)
            print(method,file=f,flush=True)
            p.stdin.write(line)
            p.stdin.flush()
    p.stdin.close()
    p.wait(timeout=3)
`;
async function session(stage) {
  assert(stages.includes(stage));
  const logged = ["each", "wait", "timer"].includes(stage);
  const large = stage === "large";
  const shop = logged || large ? stage + ".public" : "store.public";
  const device = logged || large ? stage + ".personal" : "client.personal";
  const log = "/tmp/" + stage + ".log";
  const args = [...flags, app, "mcp", "/tmp/" + shop];
  const cfg = {
    mcp: {
      servers: {
        shop: {
          command: py,
          args: logged ? [...flags, "-c", relay, log, py, ...args] : args,
          enabled: true,
        },
      },
    },
  };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const { createSessionMcpRuntime } = await import(entry);
  const runtime = await createSessionMcpRuntime({
    sessionId: "field-" + stage,
    workspaceDir: cwd,
    cfg,
    manifestRegistry: { plugins: [] },
  });
  const result = {
    reads: 0,
    subscription_methods: [
      "subscribeResource",
      "subscribeResources",
      "listen",
      "listenForResourceChanges",
    ].filter((k) => typeof runtime[k] === "function"),
    operations: [],
  };
  const expected = (i) => board(i, large ? 1000 : 100);
  async function pull(uri) {
    const response = await runtime.readResource("shop", uri);
    const text = response.contents[0].text;
    assert.equal(typeof text, "string");
    assert.deepEqual(response, {
      contents: [{ uri, mimeType: "application/json", text }],
    });
    result.reads++;
    return [JSON.parse(text), Buffer.byteLength(text)];
  }
  async function update(i, kind) {
    const saved = step("cursor", device);
    const [packet, bytes] = await pull(updates + "/" + saved);
    assert.equal(packet.kind, kind);
    if (kind === "delta") assert.equal(packet.base, saved);
    const info = step("apply", device, packet);
    assert.deepEqual(info.board, expected(i));
    assert.equal(step("cursor", device), packet.token);
    result.operations.push({
      tick: i,
      kind,
      bytes,
      changed: packet.upsert?.length || 0,
      removed: packet.remove || [],
      replies: info.replies,
      stale: info.stale,
    });
  }
  async function compare() {
    const [all, bytes] = await pull(updates);
    assert.equal(all.kind, "full");
    assert.equal(all.token, step("cursor", device));
    result.full_bytes = bytes;
  }
  const trace = () => read(log).trim().split("\n");
  const count = (name) => trace().filter((x) => x === name).length;
  try {
    const catalog = await runtime.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers), ["shop"]);
    assert.equal(catalog.servers.shop.title, "offerwatch-delta");
    assert.deepEqual(catalog.tools, []);
    assert.deepEqual(
      (await runtime.listResources("shop", {})).map((r) => r.uri),
      [head, updates],
    );
    const templates = await runtime.listResourceTemplates("shop", {});
    assert.deepEqual(
      (templates.resourceTemplates ?? templates).map((r) => r.uriTemplate),
      [updates + "/{base}"],
    );
    if (stage === "enroll" || large) {
      const [first, bytes] = await pull(updates);
      assert.equal(first.kind, "full");
      assert.deepEqual(first.offers, expected(0).offers);
      assert.equal(step("enroll", device, first), first.token);
      result.first_bytes = bytes;
      if (large) {
        step("publish", shop, [expected(1)]);
        await update(1, "delta");
        await compare();
      }
    } else if (stage === "resume") {
      await update(2, "delta");
      await compare();
      await update(2, "same");
    } else if (stage === "evicted") {
      await update(5, "full");
    } else {
      const [tip] = await pull(head);
      assert.equal(tip.token, step("cursor", device));
      if (stage === "timer") {
        // Publish independently of host reads. Do not pass wake-ups to the consumer.
        const start = performance.now();
        const due = (target) =>
          wait(Math.max(0, start + target - performance.now()));
        await Promise.all([
          (async () => {
            for (const [ms, tick] of [
              [250, 6],
              [2250, 7],
            ]) {
              await due(ms);
              step("publish", shop, [expected(tick)]);
            }
          })(),
          (async () => {
            for (let n = 1; n <= 4; n++) {
              await due(n * 1000);
              await update(n <= 2 ? 6 : 7, n % 2 ? "delta" : "same");
            }
          })(),
        ]);
      } else {
        result.idle_reads = [];
        for (const i of [6, 7]) {
          const before = count("resources/read");
          step("publish", shop, [expected(i)]);
          await wait(1200);
          result.idle_reads.push(count("resources/read") - before);
          if (i === 7 || stage === "each") await update(i, "delta");
        }
      }
      result.subscribe = count("resources/subscribe");
      result.listen = count("subscriptions/listen");
      result.traced_reads = count("resources/read");
    }
  } finally {
    await runtime.dispose();
    await runtime.joinCleanup?.();
  }
  return result;
}
function main() {
  assert.deepEqual(process.argv.slice(2), []);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const path of [
    "/home",
    "/tmp/config.json",
    "/tmp/state",
    "/tmp/store.public",
  ])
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
    templates: 1,
    sessions: {},
  };
  function visit(stage) {
    proof.sessions[stage] = JSON.parse(
      execFileSync("/lab/node", [__filename, stage], {
        ...opt,
        timeout: 30000,
      }),
    );
  }
  step("publish", "store.public", [board(0)]);
  visit("enroll");
  assert.equal(step("cancel", "client.personal"), "withdrawn");
  step("publish", "store.public", [board(1), board(2)]);
  visit("resume");
  step("publish", "store.public", [board(3), board(4), board(5)]);
  visit("evicted");
  for (const name of ["each", "wait", "timer"]) {
    for (const [file, suffix] of [
      ["store.public", ".public"],
      ["client.personal", ".personal"],
      ["client.personal.quote", ".personal.quote"],
    ])
      fs.copyFileSync(
        "/tmp/" + file,
        "/tmp/" + name + suffix,
        fs.constants.COPYFILE_EXCL,
      );
    visit(name);
  }
  step("publish", "large.public", [board(0, 1000)]);
  visit("large");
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
      "Isolated Delta host check failed " +
        (Number.isInteger(err.code) ? err.code : "") +
        " " +
        lines.trim() +
        "\n",
    );
    process.exit(1);
  });
