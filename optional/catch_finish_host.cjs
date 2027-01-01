"use strict";
// Only the isolated verifier may invoke this private OpenClaw runtime API.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const app = "/lab/finish.pyz";
const root = "/lab/openclaw";
const cwd = "/tmp/workspace";
const feed = "/tmp/catalog.jsonl";
const latest = "offerwatch://local/latest";
const journal = "offerwatch://local/journal";
const hash = (data) => createHash("sha256").update(data).digest("hex");
function fixture(count) {
  let raw = "";
  for (let i = 0; i < count; i++) {
    const end = 100 + i;
    const changes = i < 2 ? [[end, [["BOOK", i === 0 ? 120000 : 98000]]]] : [];
    raw +=
      JSON.stringify([
        "OfferWatch-Pages-1",
        "Store",
        i ? end - 1 : 0,
        end,
        changes,
      ]) + "\n";
  }
  return raw;
}
function replace(raw) {
  fs.writeFileSync(feed + ".new", raw, { flag: "wx" });
  fs.renameSync(feed + ".new", feed);
}
async function main() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), cwd);
  assert.deepEqual(process.argv.slice(2), []);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  for (const path of ["/home", "/tmp/config.json", "/tmp/state", feed])
    assert.equal(fs.existsSync(path), false);
  for (const path of [root, cwd, app, __filename, "/lab/node"]) {
    assert.throws(() => fs.accessSync(path, fs.constants.W_OK), {
      code: "EROFS",
    });
  }
  const interfaces = fs
    .readFileSync("/proc/net/dev", "utf8")
    .trim()
    .split("\n")
    .slice(2)
    .map((s) => s.split(":")[0].trim());
  assert.deepEqual(interfaces, ["lo"]);
  const pkg = JSON.parse(fs.readFileSync(root + "/package.json"));
  const client = JSON.parse(
    fs.readFileSync(
      root + "/node_modules/@modelcontextprotocol/client/package.json",
    ),
  );
  assert.equal(pkg.name, "openclaw");
  assert.equal(pkg.version, "2026.12.12");
  assert.equal(client.name, "@modelcontextprotocol/client");
  const file = root + "/dist/agents/agent-bundle-mcp-runtime.js";
  const result = {
    openclaw: pkg.version,
    sdk: client.version,
    node: process.versions.node,
    python: execFileSync("/usr/bin/python3", ["-I", "-B", "-S", "--version"], {
      encoding: "utf8",
    })
      .trim()
      .split(" ")[1],
    runtime_entry: hash(fs.readFileSync(file)),
    bundle: hash(fs.readFileSync(app)),
    interfaces,
    temporary_config: true,
    readonly_inputs: true,
    model_calls: 0,
    live_gateway: false,
    sessions: 0,
    tools: 0,
    resources: 0,
    successes: 0,
    verified_lengths: [],
    refusals: [],
  };
  process.umask(0o077);
  replace(fixture(1));
  const cfg = {
    mcp: {
      servers: {
        shop: {
          command: "/usr/bin/python3",
          args: ["-I", "-B", "-S", app, "mcp", "Store", feed],
          enabled: true,
        },
      },
    },
  };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg), { flag: "wx" });
  const { createSessionMcpRuntime } = await import(file);
  const runtime = await createSessionMcpRuntime({
    sessionId: "isolated-finish",
    workspaceDir: cwd,
    cfg,
    manifestRegistry: { plugins: [] },
  });
  result.sessions++;
  async function pair(n) {
    const text = fixture(n);
    const card = JSON.stringify({
      bytes: Buffer.byteLength(text),
      end: 99 + n,
      lines: n,
      series: "Store",
      sha256: hash(text),
    });
    for (const [uri, mimeType, expected] of [
      [latest, "application/json", card],
      [journal, "application/x-ndjson", text],
    ]) {
      // The OpenClaw runtime takes the URI string, unlike the SDK request object.
      assert.deepEqual(await runtime.readResource("shop", uri), {
        contents: [{ uri, mimeType, text: expected }],
      });
      result.successes++;
    }
    result.verified_lengths.push(n);
  }
  async function refuse(test, uri, code) {
    await assert.rejects(
      runtime.readResource("shop", uri),
      (e) => e.code === code,
    );
    result.refusals.push([test, code]);
  }
  try {
    const catalog = await runtime.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers), ["shop"]);
    assert.equal(catalog.servers.shop.title, "offerwatch-pages");
    assert.equal(catalog.servers.shop.toolCount, 0);
    assert.deepEqual(catalog.tools, []);
    result.tools = catalog.tools.length;
    const resources = await runtime.listResources("shop", {});
    assert.deepEqual(
      resources.map((r) => r.uri),
      [latest, journal],
    );
    result.resources = resources.length;
    await pair(1);
    replace(fixture(2));
    await refuse("append", journal, -32001);
    await pair(2);
    replace(fixture(168));
    await pair(168);
    await refuse("filter", journal + "?sku=EXAMPLE", -32002);
    replace(fixture(168).replace("120000", "120001"));
    await refuse("changed_prefix", latest, -32001);
    replace(fixture(1));
    await refuse("rewind", latest, -32001);
    replace(fixture(168));
    // Additional finding from the first run. A valid file does not clear
    // the host's backoff after three consecutive resource errors.
    await assert.rejects(
      runtime.readResource("shop", latest),
      /paused after repeated tool failures; retry after/,
    );
    result.host_paused_after_three_failures = true;
    assert.equal(fs.readFileSync(feed, "utf8"), fixture(168));
  } finally {
    await runtime.dispose();
    await runtime.joinCleanup?.();
  }
  process.stdout.write(JSON.stringify(result) + "\n");
}
main()
  .then(() => process.exit(0))
  .catch((err) => {
    const at = String(err.stack)
      .split("\n")
      .filter((s) => s.includes("/lab/worker.cjs:"))
      .join(" ");
    process.stderr.write(
      "Isolated OpenClaw resource check failed" +
        (Number.isInteger(err.code) ? " " + err.code : "") +
        (at ? " " + at.trim() : "") +
        "\n",
    );
    process.exit(1);
  });
