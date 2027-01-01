"use strict";
// Synthetic merchant only. No arguments, host settings, service or model.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
assert.equal(__filename, "/lab/worker.cjs");
assert.equal(process.cwd(), "/tmp");
assert.equal(fs.existsSync("/home"), false);
const interfaces = fs
  .readFileSync("/proc/net/dev", "utf8")
  .trim()
  .split("\n")
  .slice(2)
  .map((line) => line.split(":")[0].trim());
assert.deepEqual(interfaces, ["lo"]);
const { Client } = require("@modelcontextprotocol/client");
const { StdioClientTransport } = require("@modelcontextprotocol/client/stdio");
const sdk = JSON.parse(
  fs.readFileSync(
    "/lab/node_modules/@modelcontextprotocol/client/package.json",
  ),
);
assert.equal(sdk.name, "@modelcontextprotocol/client");
assert.equal(sdk.version, "2.6.0");
const shop = "/tmp/shop";
const feed = shop + "/public.jsonl";
const latest = "offerwatch://local/latest";
const journal = "offerwatch://local/journal";
const card = {
  uri: latest,
  name: "Public journal metadata",
  mimeType: "application/json",
};
const pages = {
  uri: journal,
  name: "Public price observations",
  mimeType: "application/x-ndjson",
};
const row = (prior, at, values) =>
  JSON.stringify(["OfferWatch-Pages-1", "Store", prior, at, [[at, values]]]) +
  "\n";
const start = row(0, 100, [
  ["BOOK", 120000],
  ["PEN", 100],
]);
const full =
  start +
  row(100, 101, [["BOOK", 110000]]) +
  row(101, 102, [["BOOK", 105000]]) +
  row(102, 103, [["BOOK", 98000]]);
const stats = {
  sdk: sdk.version,
  protocol: "2025-11-25",
  interfaces,
  sessions: 0,
  verified_pairs: 0,
  reads: 0,
  refused: 0,
  reader_calls: 0,
  reviews: 0,
  waiting: 0,
  spent: 0,
};
const opts = { timeout: 5000 };
function replace(text) {
  fs.writeFileSync(feed + ".next", text, { flag: "wx" });
  fs.renameSync(feed + ".next", feed);
}
async function connect() {
  const transport = new StdioClientTransport({
    command: "/usr/bin/python3",
    args: ["-I", "-B", "-S", "/lab/seller.pyz", "mcp", "Store", "public.jsonl"],
    cwd: shop,
    env: {},
  });
  const send = transport.send.bind(transport);
  transport.send = (msg, ...args) => {
    assert.doesNotMatch(
      JSON.stringify(msg),
      /BOOK|PEN|100000|95000|\.db|watch\.json|public\.jsonl|\/tmp|budget|"sku"|"cap"/,
    );
    return send(msg, ...args);
  };
  const client = new Client(
    { name: "local-pages-check", version: "1.0.0" },
    { versionNegotiation: { mode: "legacy" } },
  );
  await client.connect(transport, opts);
  stats.sessions++;
  assert.equal(client.getNegotiatedProtocolVersion(), stats.protocol);
  assert.deepEqual(client.getServerCapabilities(), { resources: {} });
  assert.deepEqual(client.getServerVersion(), {
    name: "offerwatch-pages",
    version: "0.1.0",
  });
  assert.deepEqual(await client.listResources({}, opts), {
    resources: [card, pages],
  });
  assert.deepEqual(await client.listResourceTemplates({}, opts), {
    resourceTemplates: [],
  });
  return client;
}
async function read(client, resource, expected) {
  const { uri, mimeType } = resource;
  const actual = await client.readResource({ uri }, opts);
  assert.deepEqual(actual, { contents: [{ uri, mimeType, text: expected }] });
  stats.reads++;
  return actual.contents[0].text;
}
async function pair(client, raw, end) {
  const sha256 = createHash("sha256").update(raw).digest("hex");
  const text = JSON.stringify({
    bytes: Buffer.byteLength(raw),
    end,
    lines: raw.trimEnd().split("\n").length,
    series: "Store",
    sha256,
  });
  await read(client, card, text);
  const body = await read(client, pages, raw);
  stats.verified_pairs++;
  return body;
}
async function refuse(client, params, code) {
  await assert.rejects(
    client.readResource(params, opts),
    (err) => err.code === code,
  );
  stats.refused++;
}
function reader(id, raw, cap) {
  const cwd = "/tmp/watch" + id;
  fs.mkdirSync(cwd);
  fs.writeFileSync(
    cwd + "/watch.json",
    JSON.stringify({ series: "Store", sku: "BOOK", cap, stop: 300 }),
    { flag: "wx" },
  );
  function call(op, expected, input = "", extra = []) {
    const answer = JSON.parse(
      execFileSync(
        "/usr/bin/python3",
        ["-I", "-B", "-S", "/lab/reader.pyz", op, "local.db", ...extra],
        { env: {}, cwd, input, timeout: 5000, stdio: ["pipe", "pipe", "pipe"] },
      ),
    );
    const body = {
      status: expected,
      may_display: false,
      scheduled: false,
      sent: false,
    };
    if (expected === "review")
      Object.assign(body, { observed: 103, over_at: 102, total: 98000 });
    assert.deepEqual(answer, body);
    stats.reader_calls++;
    if (expected === "review") stats.reviews++;
    if (expected === "spent") stats.spent++;
  }
  const lines = raw.trimEnd().split("\n");
  call("init", "waiting", lines[0], ["watch.json", "100", "100"]);
  for (let i = 1; i < 4; i++)
    call("hint", i < 3 ? "gap" : id ? "waiting" : "ready", lines[i], [
      "103",
      "103",
    ]);
  call("claim", id ? "waiting" : "fetch", "", ["103", "103"]);
  if (id) {
    stats.waiting++;
    call("withdraw", "withdrawn");
  } else {
    call("check", "review", raw, ["103", "103"]);
    call("claim", "spent", "", ["103", "103"]);
  }
}
async function main() {
  process.umask(0o077);
  fs.mkdirSync(shop);
  replace(start);
  const first = await connect();
  const second = await connect();
  let copies;
  try {
    for (const client of [first, second]) await pair(client, start, 100);
    await read(first, pages, start);
    replace(full);
    await refuse(first, { uri: journal }, -32001);
    copies = await Promise.all([
      pair(first, full, 103),
      pair(second, full, 103),
    ]);
    assert.equal(copies[0], copies[1]);
    for (const changed of [
      full.replace('["PEN",100]', '["PEN",101]'),
      start,
      full.replaceAll('"Store"', '"Other"'),
    ]) {
      replace(changed);
      await refuse(first, { uri: latest }, -32001);
    }
    replace(full);
    await refuse(first, { uri: "offerwatch://local/unknown" }, -32002);
    await refuse(first, { uri: latest, unexpected: 1 }, -32602);
    await pair(first, full, 103);
  } finally {
    await Promise.all([first.close(), second.close()]);
  }
  assert.deepEqual(fs.readdirSync(shop), ["public.jsonl"]);
  assert.equal(fs.readFileSync(feed, "ascii"), full);
  reader(0, copies[0], 100000);
  reader(1, copies[1], 95000);
  process.stdout.write(JSON.stringify(stats) + "\n");
}
main().catch((err) => {
  const at = String(err.stack)
    .split("\n")
    .find((s) => s.includes("/lab/worker.cjs:"));
  process.stderr.write("MCP trial failed" + (at ? " " + at.trim() : "") + "\n");
  process.exit(1);
});
