"use strict";
// Disposable synthetic catalog. Exercise the same stdio child across replacements.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { product } = require("../../docs/offer.js");
const { connect } = require("./catalog-client.cjs");

const name = "offerwatch_get";
const keys = [
  "currency",
  "observed_at",
  "sku",
  "status",
  "total",
  "valid_until",
  "version",
];
const canary = "PrivateFixtureMarker";
const iso = (seconds) =>
  new Date(seconds * 1000).toISOString().replace(".000Z", "Z");
let stage = "startup";

function publish(file, doc) {
  fs.writeFileSync(file + ".new", JSON.stringify(doc), { mode: 0o600 });
  fs.renameSync(file + ".new", file);
}

function dollars(now) {
  return {
    version: 7,
    observedAt: iso(now),
    scope: "USD-US-all-in",
    blocks: [
      product(
        "Q",
        { price: "39.99", shipping: "2.99", stock: true, until: iso(now + 45) },
        "USD",
      ),
    ],
  };
}

function checkArgs(file) {
  const script = path.join(__dirname, "catalog-server.cjs");
  for (const args of [
    [],
    ["--catalog", canary],
    ["--url", file],
    ["--catalog", file, canary],
  ]) {
    const run = spawnSync(process.execPath, [script, ...args], {
      encoding: "utf8",
      timeout: 5000,
    });
    assert.equal(run.status, 2);
    assert.equal(run.stdout, "");
    assert.equal(
      run.stderr,
      "Catalog server unavailable. Expected --catalog ABSOLUTE_PATH and local SDKs.\n",
    );
  }
}

async function exercise(file, legacy) {
  const now = Math.floor(Date.now() / 1000);
  const until = iso(now + 900);
  const terms = { price: 680000, shipping: 20000, stock: true, until };
  const item = { ...product("Q", terms), name: canary, description: canary };
  const sibling = product("S", { ...terms, price: 123456 });
  const snapshot = (version, blocks, at = now) => ({
    version,
    observedAt: iso(at),
    scope: "KRW-KR-all-in",
    blocks,
  });
  const replace = (doc) => publish(file, doc);
  replace(snapshot(1, [item], now - 60));
  stage = "connect";
  const client = await connect(file, { legacy });
  let stderr = 0;
  client.transport.stderr.on("data", (chunk) => {
    stderr += chunk.length;
  });
  const version = client.getNegotiatedProtocolVersion();
  const request = { sku: "Q", currency: "KRW" };
  function privateCheck(result) {
    const json = JSON.stringify(result);
    assert(!json.includes(canary) && !json.includes(file));
  }
  async function read(expected, total = null, args = request) {
    stage = "lookup " + expected;
    const result = await client.callTool({ name, arguments: args });
    privateCheck(result);
    assert(!result.isError);
    const q = result.structuredContent;
    assert.deepEqual(Object.keys(q).sort(), keys);
    assert.deepEqual(result.content, [
      { type: "text", text: JSON.stringify(q) },
    ]);
    assert.equal(q.sku, args.sku);
    assert.equal(q.currency, args.currency);
    assert.equal(q.status, expected);
    assert.equal(q.total, total);
    return q;
  }
  try {
    stage = "discovery";
    assert.equal(client.getProtocolEra(), legacy ? "legacy" : "modern");
    assert.equal(version, legacy ? "2025-11-25" : "2026-07-28");
    const list = await client.listTools();
    privateCheck([list, client.getServerVersion(), client.getDiscoverResult()]);
    assert.deepEqual(
      list.tools.map((t) => t.name),
      [name],
    );
    const [{ inputSchema, outputSchema, annotations }] = list.tools;
    assert.equal(annotations.readOnlyHint, true);
    assert.equal(annotations.openWorldHint, false);
    for (const [schema, fields] of [
      [inputSchema, ["currency", "sku"]],
      [outputSchema, keys],
    ]) {
      assert.equal(schema.additionalProperties, false);
      assert.deepEqual(Object.keys(schema.properties).sort(), fields);
      assert.deepEqual([...schema.required].sort(), fields);
    }
    const rejects = [
      {},
      { sku: "Q" },
      { ...request, sku: ".." },
      { ...request, sku: file },
      { ...request, sku: "A".repeat(65) },
      { ...request, currency: "EUR" },
      { ...request, url: "https://example.invalid" },
      { ...request, path: file },
      { ...request, watch: true },
      { ...request, authorize: true },
      { ...request, [canary]: true },
    ];
    for (const [i, args] of rejects.entries()) {
      stage = "rejection " + i;
      const result = await client.callTool({ name, arguments: args });
      stage += " result";
      privateCheck(result);
      assert.equal(result.isError, true);
      assert.equal(result.structuredContent, undefined);
      assert.deepEqual(result.content, [
        { type: "text", text: "Request rejected" },
      ]);
    }
    stage = "unknown tool";
    await assert.rejects(
      client.callTool({ name: canary, arguments: request }),
      (e) =>
        e.message.includes("Request rejected") &&
        !e.message.includes(canary) &&
        e.data === undefined,
    );
    await read("stale");
    const current = snapshot(2, [item, sibling]);
    replace(current);
    const q = await read("ready", 700000);
    assert.deepEqual(
      [q.version, q.observed_at, q.valid_until],
      [2, now, now + 60],
    );
    await read("ready", 143456, { sku: "S", currency: "KRW" });
    await read("unknown", null, { sku: "K", currency: "KRW" });
    await read("invalid", null, { sku: "Q", currency: "USD" });
    replace(snapshot(1, [sibling]));
    await read("invalid");
    replace(snapshot(2, [sibling]));
    await read("invalid");
    replace(current);
    await read("invalid"); // Same revision conflict stays latched.
    replace(snapshot(3, [product("Q", { ...terms, stock: false })]));
    await read("sold_out");
    replace(snapshot(4, [product("Q", { ...terms, until: iso(now) })]));
    await read("expired");
    replace(snapshot(5, [sibling]));
    await read("unknown");
    replace(snapshot(6, [product("Q", { ...terms, price: 650000 })]));
    assert.equal((await read("ready", 670000)).version, 6);
    replace(dollars(now));
    await read("invalid", null, { sku: "Q", currency: "USD" });
    replace({ ...snapshot(7, [item]), scope: undefined });
    await read("invalid");
    fs.unlinkSync(file);
    await read("invalid");
    stage = "future observation";
    replace(snapshot(7, [item], now + 500));
    await read("stale");
  } finally {
    await client.close();
  }
  stage = "stderr";
  assert.equal(stderr, 0);
  console.log(
    "PASS",
    version,
    "stdio discovery, schema, privacy, isolation, freshness and replacement",
  );
}

async function checkDollars(file) {
  stage = "USD scope";
  const now = Math.floor(Date.now() / 1000);
  publish(file, dollars(now));
  const client = await connect(file);
  try {
    await client.listTools();
    const result = await client.callTool({
      name,
      arguments: { sku: "Q", currency: "USD" },
    });
    assert.deepEqual(result.structuredContent, {
      status: "ready",
      sku: "Q",
      currency: "USD",
      total: 4298,
      observed_at: now,
      valid_until: now + 45,
      version: 7,
    });
    console.log(
      "PASS separate USD catalog, integer cents and earlier price expiry",
    );
  } finally {
    await client.close();
  }
}

async function run() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-stdio-"));
  const file = path.resolve(dir, canary + ".json");
  try {
    checkArgs(file);
    for (const legacy of [false, true]) await exercise(file, legacy);
    await checkDollars(file);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

run().catch(() => {
  console.error("Catalog stdio check failed during " + stage);
  process.exitCode = 1;
});
