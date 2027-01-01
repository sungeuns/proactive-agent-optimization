"use strict";
// Exercise native catalog replacement, durable CLI state, and the public MCP resource.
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
  : ["-B", "-S", "-m", "tools.offerwatch_renew_firstdesk_cli"];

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

// Each command uses a new process. State must survive without a live producer.
function publish(folder) {
  const db = path.join(folder, "merchant.sqlite");
  const personal = path.join(folder, "private.sqlite");
  const source = path.join(folder, "merchant-private-source.json");
  const end = Math.floor(Date.now() / 1000) + 3600;
  const settings = [
    "--shop",
    "trial",
    "--file",
    source,
    "--fee",
    "5000",
    "--until",
    String(end),
  ];
  const proof = (file, reject) =>
    python(["export", "--db", file, "--mode", "proof"], reject);
  const pages = [];
  for (let i = 1; i <= 4; ++i) {
    const sample = python(["sample", "--edition", String(i)]);
    replace(source, sample);
    const observed = JSON.parse(
      python(
        i === 1 ? ["start", "--db", db, ...settings] : ["step", "--db", db],
      ),
    );
    assert.equal(observed.action, "observing");
    assert.equal(observed.products, 8);
    assert.equal(observed.edition, i);
    const text = proof(db);
    const page = JSON.parse(text);
    assert.deepEqual(Object.keys(page).sort(), [
      "edition",
      "items",
      "lane",
      "shop",
    ]);
    assert.equal(page.shop, "trial");
    assert.equal(page.lane, "KR-04524");
    assert.deepEqual(page.edition, [
      i,
      Math.floor(observed.observed_ms / 1000),
    ]);
    assert.equal(page.items.length, 8);
    for (const [j, row] of page.items.entries()) {
      assert.deepEqual(Object.keys(row).sort(), [
        "above",
        "currency",
        "lastOut",
        "now",
        "sku",
        "stock",
      ]);
      assert.equal(row.sku, "ITEM-" + j);
      assert.equal(row.currency, "KRW");
      assert.deepEqual(row.now.slice(0, 2), page.edition);
      assert.equal(row.now.length, 5);
      assert.equal(row.now[4], end);
    }
    assert.ok(!text.includes(folder));
    pages.push(text);
    if (i === 1) {
      python([
        "start",
        "--db",
        personal,
        ...settings,
        "--sku",
        "ITEM-1",
        "--limit",
        "100003",
        "--intent",
        "restock",
      ]);
      proof(personal, true);
      // A malformed replacement cannot advance the saved edition.
      replace(source, "[");
      python(["step", "--db", db], true);
      assert.equal(proof(db), text);
    }
  }
  assert.deepEqual(
    JSON.parse(pages[1])
      .items.slice(0, 4)
      .map((h) => h.stock),
    ["in", "out", "unknown", "out"],
  );
  assert.equal(proof(db), pages[3]);
  return pages;
}

// Derive reasons on the reader using only the saved and current public boards.
function reasons(anchor, latest) {
  const first = JSON.parse(anchor);
  const last = JSON.parse(latest);
  assert.equal(first.edition[0], 1);
  assert.equal(last.edition[0], 4);
  assert.ok(last.edition[1] >= first.edition[1]);
  assert.deepEqual(
    last.items.slice(0, 4).map((h) => [h.above, h.lastOut]),
    [
      [
        [
          [2, 100001],
          [4, 100000],
        ],
        0,
      ],
      [[[4, 100000]], 2],
      [[[4, 100000]], 0],
      [
        [
          [3, 100001],
          [4, 100000],
        ],
        2,
      ],
    ],
  );
  const status = last.items.map((row, i) => {
    const prior = first.items[i];
    assert.equal(row.sku, prior.sku);
    assert.equal(prior.stock, "in");
    const limit = prior.now[2] + prior.now[3];
    assert.equal(limit, 100000);
    assert.ok(Date.now() < row.now[4] * 1000);
    if (row.stock !== "in" || row.now[2] + row.now[3] > limit) return "hold";
    const discount = row.above.some(
      ([seq, total]) => seq > prior.now[0] && total > limit,
    );
    const restock = row.lastOut > prior.now[0];
    return discount
      ? restock
        ? "both"
        : "discount"
      : restock
        ? "restock"
        : "hold";
  });
  assert.deepEqual(status, [
    "discount",
    "restock",
    "hold",
    "both",
    "hold",
    "hold",
    "hold",
    "hold",
  ]);
  return status;
}

async function session(version, file, verify) {
  const client = new Client(
    { name: "local-firstdesk-reader", version: "1" },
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
  const read = async () => {
    const r = await client.readResource({ uri: URI }, { timeout: 3500 });
    assert.equal(r.contents.length, 1);
    assert.equal(r.contents[0].mimeType, "application/json");
    assert.equal(r.contents[0].uri, URI);
    return r.contents[0].text;
  };
  async function changed(count) {
    const until = Date.now() + 3500;
    while (updates < count && Date.now() < until) await delay(15);
    assert.equal(updates, count);
  }
  try {
    const transport = new StdioClientTransport({
      command: "python3",
      args: [...prefix, "mcp", file],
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

async function trial(version, pages, folder) {
  const file = path.join(folder, "board.json");
  const saved = path.join(folder, "anchor.json");
  replace(file, pages[0]);
  const updates = await session(version, file, async (read, changed) => {
    const first = await read();
    assert.equal(first, pages[0]);
    replace(saved, first);
    for (let i = 1; i < pages.length; i++) {
      replace(file, pages[i]);
      await changed(i);
    }
    // The reader takes no intermediate snapshots and restarts before reading.
  });
  assert.equal(updates, 3);
  let status;
  const latest = pages[3];
  const invalid = [
    pages[2],
    latest.replace('"trial"', '"elsewhere"'),
    latest.replace('"KRW"', '"USD"'),
    latest.replace('{"edition"', '{"private":true,"edition"'),
    latest.replace('"ITEM-0"', '"ITEM-9"'),
    latest + " ",
  ];
  const repeats = await session(version, file, async (read) => {
    const result = await read();
    assert.equal(result, latest);
    status = reasons(fs.readFileSync(saved, "utf8"), result);
    for (const bad of invalid) {
      assert.notEqual(bad, latest);
      replace(file, bad);
      await assert.rejects(read, { code: -32603 });
    }
    replace(file, latest);
    assert.equal(await read(), latest);
  });
  assert.equal(repeats, 0);
  return {
    version,
    updates,
    skippedReads: 2,
    reconnected: true,
    negativeReads: invalid.length,
    status,
  };
}

(async () => {
  assert.equal(sdk, "2.6.0");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "firstdesk-"));
  try {
    const pages = publish(folder);
    const checks = [];
    for (const version of ["2025-11-25", "2026-07-28"])
      checks.push(await trial(version, pages, folder));
    console.log(JSON.stringify({ sdk, checks }));
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
