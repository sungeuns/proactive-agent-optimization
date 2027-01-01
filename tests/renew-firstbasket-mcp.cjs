"use strict";
// Exercise a shared seller journal, local interests, and fresh MCP clients.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const { createRequire } = require("node:module");
const { setTimeout: delay } = require("node:timers/promises");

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
  : ["-B", "-S", "-m", "tools.offerwatch_renew_firstbasket_cli"];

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
    { name: "local-firstbasket-reader", version: "1" },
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
    // Capture outgoing SDK calls, including both subscription mechanisms.
    const write = transport.send.bind(transport);
    const sent = [];
    transport.send = (msg, ...other) => {
      sent.push(JSON.stringify(msg));
      return write(msg, ...other);
    };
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
      [[URI + "?after={after}", "application/json"]],
    );
    for (const query of ["?packed=1", "?after=01", "?after=+1"])
      await assert.rejects(read(query), { code: -32002 });
    await assert.rejects(read("?after=999"), { code: -32602 });
    if (version === "2026-07-28") {
      const h = await client.listen(
        { resourceSubscriptions: [URI] },
        { timeout: 3500 },
      );
      assert.ok(h.honoredFilter.resourceSubscriptions.includes(URI));
    } else await client.subscribeResource({ uri: URI });
    await verify(read, changed);
    await delay(180);
    assert.ok(sent.some((s) => s.includes("resources/read")));
    for (const message of sent) {
      assert.doesNotMatch(
        message,
        /ITEM-|110000|114999|59999|60000|50000|discount|restock|either|ticket|\.db|private\.db|cart|skus|intent|limit/,
      );
    }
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
    "--free-at",
    "110000",
    "--until",
    String(deadline),
  ];
  replace(source, sample);
  const result = JSON.parse(python(opts));
  const text = fs.readFileSync(board, "utf8");
  const doc = JSON.parse(text);
  assert.deepEqual(result, {
    edition: seq,
    changed: [10, 5, 6, 2][seq - 1],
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
  assert.equal(doc.format, "offerwatch-basket/1");
  assert.equal(doc.shop, "trial");
  assert.equal(doc.series, "winter");
  assert.equal(doc.until, deadline);
  assert.deepEqual(doc.frames.at(-1).slice(2, 4), [5000, 110000]);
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

const initial = { action: "observing", edition: 1, state: "in" };
const result = {
  action: "check_cart",
  edition: 4,
  state: "in",
  reason: "both",
  subtotal: 110000,
  shipping: 0,
  total: 110000,
};
const cancelled = { action: "cancelled" };
function command(args) {
  return JSON.parse(python(args));
}

function checkDefaultRequest(db, rows) {
  // Supply a local public response, then deliberately fail the cart read.
  // The first request should contain only common catalog fields.
  const proc = spawnSync("python3", [...prefix, "review", "--db", db], {
    input: rows + "\n{}\n",
    encoding: "utf8",
    cwd: root,
    timeout: 5000,
  });
  assert.equal(proc.status, 2);
  assert.equal(JSON.parse(proc.stderr).action, "hold");
  const messages = proc.stdout
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  assert.equal(messages.length, 2);
  const [products, cart] = messages;
  const resource =
    "/wp-json/wc/store/v1/products?orderby=id&order=asc&per_page=100&page=1&_fields=id,sku,type,has_options,is_purchasable,is_password_protected,is_on_backorder,is_in_stock,prices.price,prices.currency_code,prices.currency_minor_unit";
  const expected = (path) => ({ shop: "trial", series: "winter", path });
  assert.deepEqual(products, { request: "products", data: expected(resource) });
  assert.deepEqual(cart, {
    request: "cart",
    data: expected("/wp-json/wc/store/v1/cart"),
  });
  return products;
}
async function trial(version, samples, folder) {
  const dir = path.join(folder, version);
  fs.mkdirSync(dir);
  const at = (name) => path.join(dir, name);
  const source = at("input.json"),
    file = at("board.json"),
    saved = at("anchor.json"),
    db = at("private.db"),
    other = at("follow.db"),
    delta = at("suffix.json");
  const pages = [publish(source, file, samples[0], 1)];
  const start = (database, skus, limit) => [
    "start",
    "--db",
    database,
    "--file",
    saved,
    "--skus",
    ...skus,
    "--limit",
    String(limit),
  ];
  const follow = (database) =>
    command(["follow", "--db", database, "--board", file, "--rounds", "1"]);
  const status = () => command(["status", "--db", db]);
  const updates = await session(version, file, async (read, changed) => {
    const first = await read();
    assert.equal(first, pages[0]);
    replace(saved, first);
    assert.deepEqual(command(start(db, ["ITEM-0", "ITEM-1"], 110000)), initial);
    assert.deepEqual(
      command(start(other, ["ITEM-4", "ITEM-5"], 110000)),
      initial,
    );
    assert.equal(await read("?after=0"), first);
    for (let i = 1; i < 4; i++) {
      pages.push(publish(source, file, samples[i], i + 1));
      await changed(i);
    }
  });
  assert.equal(updates, 3);
  assert.deepEqual(status(), initial);
  const last = pages.at(-1),
    full = JSON.parse(last);
  const fork = structuredClone(full);
  fork.frames[0][3] = 110001;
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
  const receive = ["receive", "--db", db, "--file", delta];
  let deltaBytes, negativeReceives;
  const repeats = await session(version, file, async (read) => {
    const part = await read("?after=1");
    const doc = JSON.parse(part);
    assert.deepEqual(doc, {
      ...full,
      from: 1,
      base: doc.base,
      frames: full.frames.slice(1),
    });
    assert.match(doc.base, /^[0-9a-f]{64}$/);
    assert.equal(python(["export", "--board", file, "--after", "1"]), part);
    deltaBytes = Buffer.byteLength(part);
    const rejects = [
      part.slice(0, -2),
      await read("?after=2"),
      JSON.stringify(fork),
      JSON.stringify({ ...doc, base: "0".repeat(64) }),
      JSON.stringify({ ...doc, frames: doc.frames.slice(1) }),
    ];
    negativeReceives = rejects.length;
    for (const bad of rejects) {
      replace(delta, bad);
      python(receive, true);
      assert.deepEqual(status(), initial);
    }
    replace(delta, part);
    assert.deepEqual(command(receive), result);
    assert.deepEqual(command(receive), result);
    replace(delta, await read("?after=4"));
    assert.deepEqual(command(receive), result);
    assert.equal(await read(), last);
    for (const bad of invalid) {
      assert.notEqual(bad, last);
      replace(file, bad);
      await assert.rejects(read, { code: -32603 });
      await assert.rejects(read("?after=1"), { code: -32603 });
    }
    replace(file, last);
    assert.equal(await read(), last);
  });
  assert.equal(repeats, 0);
  assert.deepEqual(status(), result);
  const paid = {
    ...result,
    reason: "discount",
    subtotal: 105000,
    shipping: 5000,
  };
  assert.deepEqual(follow(other), paid);
  assert.deepEqual(follow(db), result);
  assert.deepEqual(
    checkDefaultRequest(db, samples[3]),
    checkDefaultRequest(other, samples[3]),
  );
  assert.deepEqual(status(), result);
  replace(file, pages[1]);
  assert.equal(follow(db).action, "hold");
  assert.deepEqual(status(), result);
  replace(file, last);
  assert.deepEqual(command(["cancel", "--db", db]), cancelled);
  assert.deepEqual(command(receive), cancelled);
  assert.deepEqual(follow(db), cancelled);
  assert.deepEqual(status(), cancelled);
  assert.equal(command(["demo", "--delay", "89"]).reason, "both");
  assert.equal(command(["demo", "--delay", "90"]).reason, null);
  const expired = JSON.parse(pages[0]);
  expired.until = expired.frames[0][1];
  expired.frames[0][1]--;
  replace(saved, JSON.stringify(expired));
  python(start(at("expired.db"), ["ITEM-0", "ITEM-1"], 110000), true);
  return {
    version,
    updates,
    skippedReads: 2,
    reconnected: true,
    negativeBoards: invalid.length,
    negativeReceives,
    deltaBytes,
    reason: result.reason,
    followReason: paid.reason,
    privateSelections: 2,
    cancelled: true,
    deadline: true,
  };
}
(async () => {
  assert.equal(sdk, "2.6.0");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "firstbasket-"));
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
