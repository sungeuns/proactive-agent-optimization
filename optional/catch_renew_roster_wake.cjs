"use strict";
// Stdio fixture in a disposable, disconnected OpenClaw runtime.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { spawn, execFileSync } = require("node:child_process");
const { setTimeout: wait } = require("node:timers/promises");
const { createHash } = require("node:crypto");
const app = "/lab/roster.pyz",
  root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js";
const uri = "offerwatch://local/cart-checks",
  py = "/usr/bin/python3",
  cwd = "/tmp/workspace";
const retry = process.argv[2] === "retry";
const arms = retry ? ["tight", "loss", "signal"] : ["tick", "slow", "signal"];
const flags = ["-I", "-B", "-S"];
const read = (p) => fs.readFileSync(p, "utf8");
const digest = (p) =>
  createHash("sha256").update(fs.readFileSync(p)).digest("hex");
const sku = (i) => "P" + String(i).padStart(3, "0");
const observer = String.raw`
import sys,runpy,os
app,mode,db,csv,log=sys.argv[1:]
sys.path.insert(0,app)
from tools import offerwatch_renew_roster as kit
load=kit.stable
def meter(path):
    text,stamp=load(path)
    with open(log,'a') as f: print(stamp[2],file=f)
    return text,stamp
kit.stable=meter
if mode=='watch' and os.path.isfile('/lab/relay.py'):
    sys.path.insert(1,'/lab')
    runpy.run_path('/lab/relay.py')['follow'](kit,db,csv)
elif mode=='watch':
    runpy.run_path('/lab/watch.py')['follow'](kit,db,csv)
else:
    import importlib.util
    if importlib.util.find_spec('tools.offerwatch_renew_cartchecks'):
        from tools.offerwatch_renew_cartchecks import main
    else:
        main=kit.main
    raise SystemExit(main(['mcp',db,csv]))
`;
async function run(rep) {
  const home = "/tmp/ledger" + rep;
  fs.mkdirSync(home, { mode: 0o700 });
  const csv = home + "/public.csv",
    caps = home + "/preferences.csv";
  const db = (a) => home + "/" + a + ".db",
    log = (a) => home + "/" + a + ".log";
  const local = (...args) =>
    JSON.parse(
      execFileSync(py, [...flags, app, ...args], {
        encoding: "utf8",
        env: {},
        timeout: 6000,
      }),
    );
  const names = Array.from({ length: 256 }, (_, i) => sku(i));
  fs.writeFileSync(
    caps,
    "sku,budget_krw\n" +
      names
        .slice(0, 16)
        .map((s) => s + ",100000\n")
        .join(""),
    { mode: 0o600 },
  );
  const epoch = Date.now();
  let text =
    "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
  function add(i, r, at, u, fee, ok, end) {
    text += ["Demo", sku(i), "04524", r, at, u, fee, ok, end].join(",") + "\n";
  }
  for (let i = 0; i < 256; i++)
    add(i, 1, epoch - 1000, 95000, 4000, 1, epoch + 25000);
  function put() {
    fs.writeFileSync(csv + ".tmp", text, { flag: "wx" });
    fs.renameSync(csv + ".tmp", csv);
    return Buffer.byteLength(text);
  }
  const initial = put();
  const args = (a) => [
    ...flags,
    "-c",
    observer,
    app,
    a,
    db(a === "watch" ? "signal" : a),
    csv,
    log(a),
  ];
  const servers = {};
  for (const a of arms) {
    assert.equal(local("enroll", db(a), csv, caps, "--consent").count, 16);
    servers[a] = { command: py, args: args(a), enabled: true };
  }
  const cfg = { mcp: { servers } };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const { createSessionMcpRuntime } = await import(entry);
  const rt = await createSessionMcpRuntime({
    sessionId: "cart-" + rep,
    cfg,
    workspaceDir: cwd,
    manifestRegistry: { plugins: [] },
  });
  let watcher = null,
    base = Date.now(),
    chain = Promise.resolve();
  const samples = Object.fromEntries(arms.map((a) => [a, []])),
    edits = [],
    wakes = [];
  const clock = () => Date.now() - base;
  const sleep = async (at) => {
    while (clock() < at) await wait(at - clock());
  };
  const holds = [];
  async function pull(a, again = false) {
    const at = Date.now();
    let ans;
    try {
      ans = await rt.readResource(a, uri);
    } catch (error) {
      if (again || error.code !== -32603) throw error;
      holds.push([a, at, Date.now(), error.code]);
      await wait(10);
      return pull(a, true);
    }
    const done = Date.now();
    const body = JSON.parse(ans.contents[0].text);
    assert.equal(body.status, body.items.length ? "check" : "empty");
    samples[a].push([
      at,
      done,
      body.items.map((x) => [x.sku, x.revision, x.total, x.until]),
    ]);
  }
  try {
    const catalog = await rt.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers).sort(), arms.slice().sort());
    for (const a of arms)
      assert.equal((await rt.listResources(a, {}))[0].uri, uri);
    const dropped = [],
      tokens = [];
    watcher = spawn(py, args("watch"), {
      env: {},
      stdio: [retry ? "pipe" : "ignore", "pipe", "inherit"],
    });
    createInterface({ input: watcher.stdout }).on("line", (line) => {
      wakes.push(Date.now());
      if (retry) {
        assert.match(line, /^[1-9][0-9]{0,15}$/);
        const id = Number(line);
        const again = tokens.includes(id);
        tokens.push(id);
        const miss = edits.find(
          ([, i, at]) =>
            [0, 3].includes(i) &&
            at <= Date.now() &&
            Date.now() < at + 200 &&
            !dropped.includes(i),
        );
        if (!again && miss) {
          dropped.push(miss[1]);
          return;
        }
        chain = chain.then(async () => {
          await Promise.all([pull("signal"), ...(again ? [] : [pull("loss")])]);
          watcher.stdin.write(line + "\n");
        });
        return;
      }
      assert.equal(line, "check");
      chain = chain.then(() => pull("signal"));
    });
    const limit = Date.now() + 2500;
    while (!wakes.length && Date.now() < limit) await wait(5);
    assert(wakes.length);
    await chain;
    base = Date.now() + 80;
    const schedule = [220, 1060, 1920, 2690, 3810, 4590].map((t, i) => [
      t + rep * 250,
      i,
      [400, 410, 460, 480, 510, 480][i],
    ]);
    for (let k = 0; k < 12; k++) schedule.push([70 + 465 * k, 20 + k, 0]);
    schedule.push([650, 6, 0], [3350, 7, 0]);
    async function seller() {
      for (const [t, i, slack] of schedule.sort((a, b) => a[0] - b[0])) {
        await sleep(t);
        const at = Date.now(),
          end = at + 1000 + (slack || 3000);
        add(i, 2, at - 1, 97000, 4000, 1, end);
        add(i, 3, at, 96000, i === 6 ? 4001 : 4000, i === 7 ? 0 : 1, end);
        const bytes = put();
        edits.push([t, i, at, Date.now(), end, bytes]);
      }
    }
    async function poll(a, step) {
      for (let t = 0; t <= 6000; t += step) {
        await sleep(t);
        await pull(a);
      }
    }
    if (retry) {
      samples.tokens = tokens;
      samples.dropped = dropped;
      await Promise.all([seller(), poll("tight", 300)]);
    } else await Promise.all([seller(), poll("tick", 100), poll("slow", 1000)]);
    await sleep(6200);
    assert.equal(watcher.exitCode, null);
    assert(Date.now() - epoch < 20000);
  } finally {
    if (watcher && watcher.exitCode === null) {
      const end = once(watcher, "exit");
      watcher.kill();
      await end;
    }
    await chain;
    await rt.dispose();
    await rt.joinCleanup?.();
  }
  const reads = {};
  for (const a of [...arms, "watch"])
    reads[a] = read(log(a)).trim().split("\n").map(Number);
  return { rep, base, initial, samples, wakes, edits, reads, holds };
}
(async () => {
  assert.equal(process.cwd(), cwd);
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert(!fs.existsSync("/home"));
  assert.deepEqual(
    read("/proc/net/dev")
      .trim()
      .split("\n")
      .slice(2)
      .map((x) => x.split(":")[0].trim()),
    ["lo"],
  );
  process.umask(0o077);
  const out = {
    app: digest(app),
    watch: digest("/lab/watch.py"),
    ...(retry ? { relay: digest("/lab/relay.py") } : {}),
    entry: digest(entry),
    openclaw: JSON.parse(read(root + "/package.json")).version,
    tests: [],
  };
  for (let rep = 0; rep < 2; rep++) out.tests.push(await run(rep));
  process.stdout.write(JSON.stringify(out) + "\n");
})()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
