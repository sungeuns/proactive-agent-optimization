"use strict";
// Exercise a shared seller journal, local interests, and fresh MCP clients.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const { createRequire } = require("node:module");
const { setTimeout: delay } = require("node:timers/promises");
const { gunzipSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const sdkRoot = process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp");
const load = createRequire(path.resolve(sdkRoot, "package.json"));
const sdk = load(
  "./node_modules/@modelcontextprotocol/client/package.json",
).version;
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const URI = "offerwatch://local/board";
const kit = process.argv[2] && path.resolve(process.argv[2]);
const prefix = kit
  ? ["-I", "-B", "-S", kit]
  : ["-B", "-S", "-m", "tools.offerwatch_renew_firstrelay_link"];

function python(args, reject = false) {
  const out = spawnSync("python3", [...prefix, ...args], {
    timeout: 5000,
    encoding: "utf8",
    cwd: root,
  });
  assert.equal(out.status, reject ? 2 : 0, out.stderr || out.error?.message);
  if (reject) {
    assert.equal(out.stdout, "");
    assert.equal(JSON.parse(out.stderr).action, "hold");
  }
  return out.stdout;
}

function replace(file, text) {
  fs.writeFileSync(file + ".next", text, { mode: 0o600 });
  fs.renameSync(file + ".next", file);
}

async function session(version, file, verify) {
  const client = new Client(
    { name: "local-firstrelay-reader", version: "1" },
    {
      versionNegotiation: {
        mode: version === "2026-07-28" ? { pin: version } : "legacy",
      },
    },
  );
  let updates = 0;
  client.setNotificationHandler("notifications/resources/updated", (msg) => {
    assert.equal(msg.params.uri, URI);
    updates++;
  });
  const read = async (query = "") => {
    const uri = URI + query;
    const r = await client.readResource({ uri }, { timeout: 3500 });
    assert.equal(r.contents.length, 1);
    const [content] = r.contents;
    assert.equal(content.uri, uri);
    if (query.startsWith("?packed=")) {
      assert.equal(content.mimeType, "application/gzip");
      const raw = Buffer.from(content.blob, "base64");
      assert.equal(raw.toString("base64"), content.blob);
      return raw;
    }
    assert.equal(content.mimeType, "application/json");
    return content.text;
  };
  async function changed(count) {
    const until = Date.now() + 3500;
    while (updates < count && Date.now() < until) await delay(15);
    assert.equal(updates, count);
  }
  try {
    const transport = new StdioClientTransport({
      command: "python3",
      args: [...prefix, "mcp", "--board", file],
      cwd: root,
      stderr: "ignore",
      env: {},
      maxBufferSize: 65536,
    });
    await client.connect(transport, { timeout: 3500 });
    assert.equal(client.getNegotiatedProtocolVersion(), version);
    assert.deepEqual(
      (await client.listResources()).resources.map((r) => r.uri),
      [URI],
    );
    await assert.rejects(
      client.readResource(
        { uri: "offerwatch://local/private" },
        { timeout: 3500 },
      ),
      { code: -32002 },
    );
    const templates = (
      await client.listResourceTemplates({}, { timeout: 3500 })
    ).resourceTemplates;
    assert.deepEqual(
      templates.map((t) => [t.uriTemplate, t.mimeType]),
      [
        [URI + "?after={after}", "application/json"],
        [URI + "?packed={after}", "application/gzip"],
      ],
    );
    for (const field of ["?after=", "?packed="]) {
      await assert.rejects(read(field + "01"), { code: -32002 });
      await assert.rejects(read(field + "999"), { code: -32602 });
    }
    if (version === "2026-07-28") {
      const h = await client.listen(
        { resourceSubscriptions: [URI] },
        { timeout: 3500 },
      );
      assert.ok(h.honoredFilter.resourceSubscriptions.includes(URI));
    } else await client.subscribeResource({ uri: URI });
    await verify(read, changed);
    await delay(180);
    return updates;
  } finally {
    await client.close().catch(() => {});
  }
}

// The producer runs independently of the private DB. While the reader is idle,
// only public-resource updates may leave the merchant.
const deadline = 1900000120;
function publish(source, board, sample, seq) {
  const opts = [
    "publish",
    "--board",
    board,
    "--file",
    source,
    "--shop",
    "trial",
    "--series",
    "winter",
    "--fee",
    "5000",
    "--until",
    String(deadline),
  ];
  replace(source, sample);
  const result = JSON.parse(python(opts));
  const text = fs.readFileSync(board, "utf8");
  const doc = JSON.parse(text);
  assert.deepEqual(result, {
    edition: seq,
    changed: [8, 7, 6, 5][seq - 1],
    bytes: Buffer.byteLength(text),
  });
  assert.deepEqual(Object.keys(doc).sort(), [
    "format",
    "frames",
    "from",
    "series",
    "shop",
    "to",
    "until",
  ]);
  assert.equal(doc.from, 0);
  assert.equal(doc.to, seq);
  assert.equal(doc.frames.length, seq);
  assert.equal(doc.format, "offerwatch-relay/1");
  assert.equal(doc.shop, "trial");
  assert.equal(doc.series, "winter");
  assert.equal(doc.until, deadline);
  assert.doesNotMatch(
    text,
    /private|sqlite|recipient|limit|intent|ticket|prefix|cart|address|shipping|db/,
  );
  if (seq === 1) {
    replace(source, "[");
    python(opts, true);
    assert.equal(fs.readFileSync(board, "utf8"), text);
  }
  return text;
}

const candidates = {
  "ITEM-0": "discount",
  "ITEM-1": "restock",
  "ITEM-3": "both",
  "ITEM-8": "both",
};
function status(edition, choices = {}) {
  return { action: "observing", edition, pending: [], candidates: choices };
}
function command(args) {
  return JSON.parse(python(args));
}

async function trial(version, samples, folder) {
  const dir = path.join(folder, version);
  fs.mkdirSync(dir);
  const at = (name) => path.join(dir, name);
  const source = at("input.json"),
    file = at("board.json"),
    saved = at("anchor.json"),
    db = at("private.db"),
    gzip = at("suffix.gz"),
    delta = at("suffix.json");
  const pages = [publish(source, file, samples[0], 1)];
  const updates = await session(version, file, async (read, changed) => {
    const first = await read();
    assert.equal(first, pages[0]);
    replace(saved, first);
    assert.deepEqual(
      command([
        "start",
        "--db",
        db,
        "--file",
        saved,
        "--prefix",
        "ITEM-",
        "--limit",
        "100000",
      ]),
      status(1),
    );
    assert.equal(await read("?after=0"), first);
    for (let i = 1; i < 4; i++) {
      pages.push(publish(source, file, samples[i], i + 1));
      await changed(i);
    }
    // No intermediate reads before the MCP producer and reader both exit.
  });
  assert.equal(updates, 3);
  assert.deepEqual(command(["status", "--db", db]), status(1));
  const last = pages.at(-1),
    full = JSON.parse(last);
  const fork = structuredClone(full);
  // The fork is syntactically valid and keeps the same shop and current version.
  fork.frames[0][3][4][2] = 93999;
  const invalid = [
    pages[2],
    last.replace('"trial"', '"other"'),
    last.replace('"winter"', '"spring"'),
    last.replace('"from":0', '"from":1'),
    last.replace('"from":0', '"from":0,"from":0'),
    last.replace('"from":0', '"from":0,"private":true'),
    JSON.stringify(fork),
    "[",
  ];
  let packedBytes, deltaBytes;
  const repeats = await session(version, file, async (read) => {
    const raw = await read("?packed=1");
    const part = await read("?after=1");
    const doc = JSON.parse(part);
    assert.deepEqual(doc.frames, full.frames.slice(1));
    assert.deepEqual(doc, {
      ...full,
      from: 1,
      base: doc.base,
      frames: full.frames.slice(1),
    });
    assert.match(doc.base, /^[0-9a-f]{64}$/);
    assert.equal(python(["export", "--board", file, "--after", "1"]), part);
    const decoded = JSON.parse(gunzipSync(raw));
    assert.deepEqual(decoded.slice(0, 7), [
      "offerwatch-positions/1",
      "trial",
      "winter",
      deadline,
      1,
      4,
      doc.base,
    ]);
    assert.deepEqual(
      decoded[7].map((frame) => frame[0]),
      [2, 3, 4],
    );
    assert.match(decoded[8], /^[0-9a-f]{64}$/);
    deltaBytes = Buffer.byteLength(part);
    packedBytes = raw.length;
    const sync = ["sync", "--db", db, "--file", gzip];
    // Truncated, missing-prefix and divergent-prefix transfers must leave edition 1 intact.
    replace(gzip, raw.subarray(0, raw.length - 3));
    python(sync, true);
    replace(gzip, await read("?packed=2"));
    python(sync, true);
    const other = at("other.json");
    replace(other, JSON.stringify(fork));
    const packed = spawnSync(
      "python3",
      [...prefix, "pack", "--board", other, "--after", "1"],
      { cwd: root, timeout: 5000 },
    );
    assert.equal(packed.status, 0);
    replace(gzip, packed.stdout);
    python(sync, true);
    assert.deepEqual(command(["status", "--db", db]), status(1));
    replace(gzip, raw);
    assert.deepEqual(command(sync), status(4, candidates));
    assert.deepEqual(command(sync), status(4, candidates));
    replace(gzip, await read("?packed=4"));
    assert.deepEqual(command(sync), status(4, candidates));
    const second = at("json.db");
    assert.deepEqual(
      command([
        "start",
        "--db",
        second,
        "--file",
        saved,
        "--prefix",
        "ITEM-",
        "--limit",
        "100000",
      ]),
      status(1),
    );
    replace(delta, part);
    assert.deepEqual(
      command(["receive", "--db", second, "--file", delta]),
      status(4, candidates),
    );
    assert.equal(await read(), last);
    for (const bad of invalid) {
      assert.notEqual(bad, last);
      replace(file, bad);
      await assert.rejects(read, { code: -32603 });
      await assert.rejects(read("?packed=1"), { code: -32603 });
    }
    replace(file, last);
    assert.equal(await read(), last);
  });
  assert.equal(repeats, 0);
  assert.deepEqual(command(["status", "--db", db]), status(4, candidates));
  assert.deepEqual(command(["cancel", "--db", db]), { action: "cancelled" });
  assert.deepEqual(command(["sync", "--db", db, "--file", gzip]), {
    action: "cancelled",
  });
  return {
    version,
    updates,
    skippedReads: 2,
    reconnected: true,
    negativeBoards: invalid.length,
    negativeSyncs: 3,
    deltaBytes,
    packedBytes,
    candidates,
  };
}
(async () => {
  assert.equal(sdk, "2.6.0");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "firstrelay-"));
  try {
    const samples = Array.from({ length: 4 }, (_, i) =>
      python(["sample", "--edition", String(i + 1)]),
    );
    const checks = [];
    for (const version of ["2025-11-25", "2026-07-28"])
      checks.push(await trial(version, samples, folder));
    console.log(JSON.stringify({ sdk, checks }));
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
