"use strict";
// A host consumes the real MCP resource, with no LLM, accounts or desktop.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { setTimeout: wait } = require("node:timers/promises");
const { execFileSync } = require("node:child_process");
const app = path.resolve(process.argv[2]);
const sdkHome = path.resolve(
  process.env.OW_MCP_DIR || path.join(__dirname, "../artifacts/mcp"),
);
const load = require("node:module").createRequire(
  path.join(sdkHome, "package.json"),
);
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(
      sdkHome,
      "node_modules/@modelcontextprotocol/client/package.json",
    ),
  ),
).version;
const py = process.env.RENEW_PYTHON || "python3";
const opts = { timeout: 5000 };
const uri = "offerwatch://local/cart-checks";
const sku = (n) => "A" + String(n).padStart(4, "0");
const versions = ["2025-11-25", "2026-07-28"];
const flags = ["-I", "-B", "-S"];
async function trial(mode, home) {
  const arms = [];
  const file = path.join(home, "public.csv");
  const limits = path.join(home, "limits.csv");
  const header =
    "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n";
  const t = Date.now() - 20;
  const all = Array.from({ length: 256 }, (_, i) => [
    sku(i + 1),
    1,
    t,
    99000,
    4000,
    true,
    t + 28000,
  ]);
  function publish() {
    const text =
      header +
      all
        .map(
          ([s, r, at, u, f, ok, e]) =>
            ["Test", s, "04524", r, at, u, f, +ok, e].join(",") + "\n",
        )
        .join("");
    fs.writeFileSync(file + ".next", text, { flag: "wx" });
    fs.renameSync(file + ".next", file);
    return Buffer.byteLength(text);
  }
  const bytes = [publish()];
  fs.writeFileSync(
    limits,
    "sku,budget_krw\n" +
      all
        .slice(0, 16)
        .map(([s]) => s + ",100000\n")
        .join(""),
    { mode: 0o600 },
  );
  let step = 0;
  async function start(version, kind) {
    const modern = version === versions[1];
    const id = kind + version,
      db = path.join(home, id + ".db"),
      log = db + ".txt";
    execFileSync(py, [...flags, app, "enroll", db, file, limits, "--consent"], {
      cwd: home,
      env: {},
      timeout: 6000,
    });
    const transport = new StdioClientTransport({
      command: py,
      args: [
        ...flags,
        path.join(__dirname, "catch_renew_roster_probe.py"),
        app,
        db,
        file,
        kind,
        log,
      ],
      cwd: home,
      env: {},
    });
    const c = new Client(
      { name: "ow-monitor", version: "1" },
      { versionNegotiation: { mode: modern ? { pin: version } : "legacy" } },
    );
    const a = {
      version,
      kind,
      events: [],
      reads: [],
      held: [],
      client: c,
      log,
      last: [],
    };
    arms.push(a);
    c.setNotificationHandler(
      "notifications/resources/updated",
      ({ params }) => {
        assert.equal(params.uri, uri);
        a.events.push(step);
      },
    );
    await c.connect(transport, opts);
    assert.equal(c.getNegotiatedProtocolVersion(), version);
    const list = await c.listResources({}, opts);
    assert.deepEqual(
      list.resources.map((x) => x.uri),
      [uri],
    );
    if (modern) {
      const filter = { resourceSubscriptions: [uri] };
      const listener = await c.listen(filter, opts);
      assert.deepEqual(listener.honoredFilter, filter);
    } else await c.subscribeResource({ uri }, opts);
  }
  async function pull(a) {
    const { contents } = await a.client.readResource(
      { uri },
      { ...opts, cacheMode: "refresh" },
    );
    assert.equal(contents.length, 1);
    assert.equal(contents[0].uri, uri);
    const text = contents[0].text;
    const q = JSON.parse(text);
    let items;
    if (a.kind === "checks") {
      items = all
        .slice(0, 16)
        .filter((x) => x[3] + x[4] <= 100000)
        .map(([s, r, at, u, f, ok, e]) => ({
          sku: s,
          revision: r,
          total: u + f,
          until: e,
        }));
      assert.deepEqual(q, { status: items.length ? "check" : "empty", items });
    } else {
      assert.deepEqual(q, all.slice(0, a.kind === "all" ? 256 : 16));
      // All 16 initial delivered prices were above the budget.
      items = q
        .slice(0, 16)
        .filter((x) => x[3] + x[4] <= 100000)
        .map(([s, r, at, u, f, ok, e]) => ({
          sku: s,
          revision: r,
          total: u + f,
          until: e,
        }));
    }
    a.last = items.map((x) => [x.sku, x.revision, x.total]);
    a.reads.push([step, Buffer.byteLength(text)]);
  }
  try {
    await Promise.all(
      versions.flatMap((v) =>
        ["all", "tracked", "checks"].map((k) => start(v, k)),
      ),
    );
    await Promise.all(arms.map(pull));
    const n = mode === "mixed" ? 48 : 24;
    for (step = 1; step <= n; step++) {
      const k =
        mode === "dense" || step === 48
          ? 0
          : step <= 24
            ? step + 16
            : (step % 15) + 1;
      const row = all[k];
      row[1]++;
      row[2] = Date.now();
      row[3] =
        mode === "dense"
          ? step % 2 === 1
            ? 96000
            : 99000
          : step === 48
            ? 96000
            : 99000 + step;
      bytes.push(publish());
      await wait(210);
      await Promise.all(
        arms.map(async (a) => {
          if (a.events.at(-1) === step) await pull(a);
          a.held.push(a.last);
        }),
      );
    }
    await wait(210);
    await Promise.all(arms.map(pull));
    assert(Date.now() + 1000 < t + 28000);
  } finally {
    await Promise.allSettled(arms.map((a) => a.client.close()));
  }
  return {
    mode,
    bytes,
    elapsed: Date.now() - t - 20,
    arms: arms.map(({ client, log, last, ...keep }) => {
      const trace = fs
        .readFileSync(log, "utf8")
        .trim()
        .split("\n")
        .map((x) => JSON.parse(x));
      const pids = trace.filter((x) => x.start).map((x) => x.start);
      return {
        ...keep,
        processes: pids.length,
        parses: trace
          .filter(Array.isArray)
          .map(([size, ns, pid]) => [size, ns, pids.indexOf(pid)]),
      };
    }),
  };
}
(async () => {
  const out = { sdk, tests: [] };
  for (const mode of ["mixed", "dense"]) {
    const home = fs.realpathSync(
      fs.mkdtempSync(path.join(os.tmpdir(), "ow-roster-")),
    );
    try {
      out.tests.push(await trial(mode, home));
    } finally {
      fs.rmSync(home, { recursive: true, force: true });
    }
  }
  console.log(JSON.stringify(out));
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
