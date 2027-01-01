"use strict";
// Synthetic seller and native OpenClaw MCP host in an empty network namespace.
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  { execFileSync } = require("node:child_process"),
  { setTimeout: wait } = require("node:timers/promises"),
  { createHash } = require("node:crypto");
const core = require("/lab/encore.js");
const root = "/lab/openclaw",
  entry = root + "/dist/agents/agent-bundle-mcp-runtime.js",
  owner = root + "/dist/agent-bundle-mcp-runtime-owner-wz1okGcI.mjs";
const txt = (p) => fs.readFileSync(p, "utf8"),
  sha = (x) => createHash("sha256").update(x).digest("hex");
const here = "/tmp/workspace",
  config = "/tmp/config.json";
if (process.argv[2] !== "server") {
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, config);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
}
if (process.argv[2] !== "server") assert.equal(process.cwd(), here);
assert(!fs.existsSync("/home"));
assert.deepEqual(
  txt("/proc/net/dev")
    .trim()
    .split("\n")
    .slice(2)
    .map((x) => x.split(":")[0].trim()),
  ["lo"],
);
for (const f of [here, root, "/lab/encore.js", "/lab/worker.cjs", "/lab/node"])
  assert.throws(() => fs.accessSync(f, fs.constants.W_OK), { code: "EROFS" });
process.umask(0o077);
function put(name, d) {
  fs.writeFileSync(name + ".next", JSON.stringify(d));
  fs.renameSync(name + ".next", name);
}
const get = (p) => JSON.parse(txt(p)),
  uri = "offerwatch://lab/latest",
  bill = "offerwatch://lab/quote";
const stage = process.argv[2],
  path = "/tmp/publish",
  names = [
    "offer",
    "ongoing",
    "cancel",
    "short",
    "sold",
    "shift",
    "later",
    "offline",
    "closed",
  ];
const cases = ["drop", "cross", "finish"];
const modes = ["html", "json", "idle"];
const logFile = (s, m) => "/tmp/" + s + "-" + m;
function server(s, m) {
  const log = (...d) =>
    fs.appendFileSync(logFile(s, m), JSON.stringify([Date.now(), ...d]) + "\n");
  const send = (d) =>
    process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...d }) + "\n");
  let state = get(path);
  const content = () => (m === "html" ? "text/html" : "application/json");
  let ready = false;
  const list = () => [
    { uri, name: "Latest", mimeType: content() },
    { uri: bill, name: "Quote", mimeType: "application/json" },
    ...Array.from({ length: state.index }, (_, i) => ({
      uri: "offerwatch://lab/change/" + (i + 1),
      name: "Revision " + (i + 1),
      mimeType: content(),
    })),
  ];
  fs.watchFile(path, { interval: 5 }, () => {
    const next = get(path);
    if (state.index === next.index) return;
    state = next;
    if (ready) {
      log("sent", state.index, state.kind);
      send({ method: "notifications/resources/list_changed" });
    }
  });
  require("node:readline")
    .createInterface({ input: process.stdin })
    .on("line", (line) => {
      const { id, method, params } = JSON.parse(line);
      const reply = (result) => send({ id, result });
      log(method, state.index, params?.uri || null);
      if (method === "initialize")
        reply({
          protocolVersion: "2025-11-25",
          capabilities: { resources: { listChanged: true } },
          serverInfo: { name: "offerwatch-local", version: "0.1" },
        });
      else if (method === "notifications/initialized") ready = true;
      else if (method === "resources/list") reply({ resources: list() });
      else if (method === "resources/read") {
        const u = params.uri;
        assert(list().some((x) => x.uri === u));
        const src =
          u === uri || u === bill
            ? state
            : get("/tmp/snapshot-" + u.split("/").at(-1));
        const raw =
          u === bill
            ? JSON.stringify(src.quote)
            : m === "html"
              ? src.html
              : src.json;
        reply({
          contents: [
            {
              uri: u,
              mimeType: u === bill ? "application/json" : content(),
              text: raw,
            },
          ],
        });
      } else if (method === "resources/templates/list")
        reply({ resourceTemplates: [] });
      else if (method === "tools/list") reply({ tools: [] });
      else if (id !== undefined)
        send({ id, error: { code: -32601, message: "Unknown method" } });
    })
    .on("close", () => process.exit(0));
}
function fixture(kind, index) {
  const previous = fs.existsSync(path) ? get(path) : null;
  const round = {
    first: 2,
    bait: 3,
    sale: 5,
    repeat: 5,
    conflict: 5,
    second: 6,
    old: 5,
    resume: 8,
  }[kind];
  const t = Date.now(),
    history = previous?.times || {};
  if (kind === "first") {
    history[1] = t - 100;
    history[2] = t;
  }
  if (kind === "bait") history[3] = t;
  if (kind === "sale") {
    history[4] = t - 25;
    history[5] = t;
  }
  if (kind === "second") history[6] = t;
  if (kind === "resume") {
    history[7] = t - 25;
    history[8] = t;
  }
  const quote = { round, prices: {} },
    csv = [core.header];
  for (const sku of names) {
    const high = !["ongoing", "offline", "later"].includes(sku);
    const totals = [
      102000,
      100000,
      99000,
      high ? 102000 : 99000,
      sku === "later" ? 102000 : 100000,
      sku === "closed" ? 102000 : 100000,
      sku === "offline" ? 102000 : 100000,
      sku === "closed" ? 102000 : 100000,
    ];
    for (let r = 1; r <= round; r++) {
      const at = history[r],
        value =
          totals[r - 1] +
          Number(kind === "conflict" && r === 5 && sku === "offer"),
        ok = !(sku === "sold" && r >= 5);
      const end = at + (sku === "short" && r >= 5 ? 1001 : 25000);
      csv.push(
        ["Demo", sku, "04524", r, at, value - 4000, 4000, Number(ok), end].join(
          ",",
        ),
      );
      if (r === round)
        quote.prices[sku] = ok
          ? totals[r - 1] + Number(sku === "shift" && r >= 5)
          : null;
    }
  }
  const doc = core.publish(core.series(csv.join("\n")));
  const state = {
    index,
    kind,
    times: history,
    quote,
    json: core.serialize(doc),
    html: core.serialize(doc, true),
    created: t,
  };
  put("/tmp/snapshot-" + index, state);
  put(path, state);
  return state;
}
const logs = (s, m) =>
  txt(logFile(s, m))
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
const bookPath = (m) => "/tmp/device-" + m;
async function host() {
  const { createSessionMcpRuntime } = await import(entry);
  const { r: acquire } = await import(owner);
  const before = Date.now();
  const cfg = {
    mcp: {
      servers: Object.fromEntries(
        modes.map((m) => [
          m,
          {
            command: "/lab/node",
            args: ["/lab/worker.cjs", "server", stage, m],
            enabled: true,
          },
        ]),
      ),
    },
  };
  put(config, cfg);
  const rt = await createSessionMcpRuntime({
    sessionId: "session-" + stage,
    cfg,
    workspaceDir: here,
    manifestRegistry: { plugins: [] },
  });
  const leases = [],
    reads = [],
    notices = [],
    errors = [],
    phases = [];
  let chain = Promise.resolve();
  try {
    const lean = process.argv[3] === "lean";
    if (!lean) {
      const catalog = await rt.getCatalog();
      assert.deepEqual(
        Object.keys(catalog.servers).sort(),
        modes.slice().sort(),
      );
      for (const m of modes) await rt.listResources(m, {});
    } else await rt.listResources("idle", {});
    const native = {},
      req = { signal: new AbortController().signal, assertCurrent() {} };
    for (const m of ["html", "json"]) {
      const client = await acquire(rt, m, {
        capabilities: {},
        roots: { roots: [] },
        assertCurrent() {},
      });
      native[m] = client;
      leases.push(client);
      if (lean) await client.listResources({}, req);
      client.subscribe((ev) => {
        if (
          ev.kind !== "notification" ||
          ev.notification.method !== "notifications/resources/list_changed"
        )
          return;
        const at = Date.now(),
          seq = notices.filter((x) => x[0] === m).length + 2;
        notices.push([m, seq, at]);
        chain = chain
          .then(() => read(m, "signal", at))
          .catch((e) => errors.push(String(e)));
      });
    }
    async function fetch(m, u) {
      if (m === "idle") return (await rt.readResource(m, u)).contents[0].text;
      const out = await native[m].readResource({ uri: u }, req);
      assert.equal(out.kind, "complete");
      return out.result.contents[0].text;
    }
    async function read(m, source, at = Date.now()) {
      const raw = await fetch(m, uri),
        d = core.read(raw),
        loaded = Date.now();
      const record = {
        m,
        source,
        at,
        loaded,
        round: d.round,
        bytes: raw.length,
        hash: sha(raw),
        actions: [],
      };
      if (source === "resume")
        record.unspentReview = core
          .review(d, get(bookPath(m)).book)
          .filter((x) => x.one)
          .map((x) => x.sku);
      reads.push(record);
      if (m === "idle") return;
      if (source === "initial") {
        const book = core.remember(
          d,
          ["sku,budget_krw", ...names.map((x) => x + ",100000")].join("\n"),
        );
        put(bookPath(m), {
          book,
          spent: Object.fromEntries(cases.map((k) => [k, []])),
          round: d.round,
          hash: sha(raw),
        });
        return;
      }
      const state = get(bookPath(m));
      if (d.round < state.round) {
        record.reject = "rewind";
        return;
      }
      if (d.round === state.round && state.hash !== sha(raw)) {
        record.reject = "conflict";
        return;
      }
      if (d.round === state.round && source !== "finish") {
        record.reject = "duplicate";
        return;
      }
      state.round = d.round;
      state.hash = sha(raw);
      for (const method of cases) {
        if ((source === "finish") !== (method === "finish")) continue;
        const rows = core.review(d, state.book);
        const selected = rows.filter((x) => {
          const p = d.items.get(x.sku);
          if (
            x.sku === "cancel" ||
            state.spent[method].includes(x.sku) ||
            x.status !== "within" ||
            p.t > loaded ||
            p.e <= loaded + 1000
          )
            return false;
          return method === "drop" || method === "finish" || x.one;
        });
        if (!selected.length) continue;
        const ids = selected.map((x) => x.sku);
        state.spent[method].push(...ids);
        const q = JSON.parse(await fetch(m, bill)),
          done = Date.now();
        const matches = selected
          .filter(
            (x) =>
              x.one &&
              q.round === d.round &&
              q.prices[x.sku] === x.total &&
              done + 1000 < d.items.get(x.sku).e,
          )
          .map((x) => x.sku);
        record.actions.push({ method, ids, done, matches });
      }
      put(bookPath(m), state);
    }
    if (stage === "live") {
      for (const m of modes) await read(m, "initial");
      await wait(80);
      for (const [i, kind] of [
        "bait",
        "sale",
        "repeat",
        "conflict",
        "second",
        "old",
      ].entries()) {
        const x = fixture(kind, i + 2);
        await wait(110);
        await chain;
        if (errors.length) throw Error(errors.join(","));
        phases.push([kind, x.created, Date.now()]);
        assert.equal(notices.length, 2 * (i + 1));
        if (kind === "second")
          for (const m of ["html", "json"]) await read(m, "finish");
      }
      for (const m of ["html", "json"]) {
        const d = core.read(get("/tmp/snapshot-3")[m]),
          state = get(bookPath(m));
        state.book = core.confirm(d, state.book, "offer", 1);
        put(bookPath(m), state);
      }
    } else {
      const idle = Date.now();
      await wait(250);
      phases.push(["quiet", idle, Date.now()]);
      for (const m of ["html", "json"]) await read(m, "resume");
    }
    assert.equal(errors.length, 0);
    return {
      stage,
      before,
      phases,
      notices,
      reads,
      logs: Object.fromEntries(modes.map((m) => [m, logs(stage, m)])),
      finished: Date.now(),
      pid: process.pid,
    };
  } finally {
    for (const lease of leases) await lease.release();
    await rt.dispose();
    await rt.joinCleanup?.();
  }
}
if (stage === "server") server(process.argv[3], process.argv[4]);
else if (stage === "live" || stage === "cold")
  host()
    .then((d) => {
      put("/tmp/report-" + stage, d);
      process.exit(0);
    })
    .catch((e) => {
      console.error(e);
      process.exit(1);
    });
else {
  const run = (mode) => {
    execFileSync("/lab/node", ["/lab/worker.cjs", mode, stage || "all"], {
      stdio: ["ignore", "ignore", "inherit"],
      timeout: 30000,
    });
    return get("/tmp/report-" + mode);
  };
  fixture("first", 1);
  const live = run("live");
  fixture("resume", 8);
  const cold = run("cold");
  const snaps = Array.from({ length: 8 }, (_, i) =>
    get("/tmp/snapshot-" + (i + 1)),
  );
  const d = {
    path: stage || "all",
    version: get(root + "/package.json").version,
    node: process.version,
    entry: sha(fs.readFileSync(entry)),
    owner: sha(fs.readFileSync(owner)),
    live,
    cold,
    snaps,
  };
  process.stdout.write(JSON.stringify(d) + "\n");
}
