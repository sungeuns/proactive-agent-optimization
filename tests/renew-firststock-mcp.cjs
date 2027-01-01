"use strict";
// Public proof only. One private reader keeps an enrollment file across reconnects.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const { createRequire } = require("node:module");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const sdkRoot = process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp");
const load = createRequire(path.join(sdkRoot, "package.json"));
const sdk = load(
  "./node_modules/@modelcontextprotocol/client/package.json",
).version;
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const URI = "offerwatch://local/board";
const kit = process.argv[2] && path.resolve(process.argv[2]);
const prefix = kit
  ? ["-I", "-B", "-S", kit]
  : ["-B", "-S", "-m", "tools.offerwatch_renew_firststock_trial"];
function python(args, input = "") {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "snapshot-"));
  const p = path.join(tmp, "response.json");
  fs.writeFileSync(p, input, { mode: 0o600 });
  const fd = fs.openSync(p, "r");
  try {
    const out = spawnSync("python3", [...prefix, ...args], {
      timeout: 5000,
      stdio: [fd, "pipe", "pipe"],
      encoding: "utf8",
      cwd: root,
    });
    assert.equal(out.status, 0, out.stderr || out.error?.message);
    return out.stdout;
  } finally {
    fs.closeSync(fd);
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}
async function trial(version) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "stock-"));
  const client = new Client(
    { name: "local-stock-reader", version: "1" },
    {
      versionNegotiation: {
        mode: version === "2026-07-28" ? { pin: version } : "legacy",
      },
    },
  );
  const file = path.join(folder, "board.json"),
    saved = path.join(folder, "anchor.json"),
    source = path.join(folder, "sample.csv");
  const put = (txt) => {
    fs.writeFileSync(file + ".next", txt);
    fs.renameSync(file + ".next", file);
  };
  const current = Math.floor(Date.now() / 1000) - 45;
  const csv = python(["--emit", "csv"]).replace(/1900000[0-9]{3}/g, (s) =>
    String(current + Number(s) - 1900000000),
  );
  fs.writeFileSync(source, csv);
  const pages = [1, 2, 3, 4].map((n) =>
    python(["--csv", source, "--emit", "proof", "--through", String(n)]),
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
    put(pages[0]);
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
    if (version === "2026-07-28") {
      const h = await client.listen(
        { resourceSubscriptions: [URI] },
        { timeout: 3500 },
      );
      assert.ok(h.honoredFilter.resourceSubscriptions.includes(URI));
    } else await client.subscribeResource({ uri: URI });
    const anchor = await read();
    assert.equal(anchor, pages[0]);
    fs.writeFileSync(saved, anchor);
    // The subscriber intentionally skips both intermediate reads.
    put(pages[1]);
    await changed(1);
    put(pages[2]);
    await changed(2);
    put(pages[3]);
    await changed(3);
    const latest = await read();
    assert.equal(latest, pages[3]);
    const check = (i, mode = "either") =>
      JSON.parse(
        python(
          ["--saved", saved, "--sku", "ITEM-" + i, "--intent", mode],
          latest,
        ),
      );
    const status = Array.from({ length: 8 }, (_, i) => {
      const r = check(i);
      if (r.reason)
        assert.ok(
          r.action === "check_cart" &&
            r.sku === "ITEM-" + i &&
            r.total === 100000 &&
            r.seq === 4,
        );
      return r.reason || r.action;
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
    assert.equal(check(0, "restock").action, "hold");
    assert.equal(check(1, "discount").action, "hold");
    assert.equal(check(3, "restock").reason, "restock");
    assert.equal(check(3, "discount").reason, "discount");
    assert.equal(check(1).reason, "restock");
    for (const bad of [
      pages[2],
      latest.replace('"trial"', '"elsewhere"'),
      latest.replace('"KRW"', '"USD"'),
      latest.replace('{"edition"', '{"private":true,"edition"'),
      latest.replace('"ITEM-0"', '"ITEM-9"'),
      latest + " ",
    ]) {
      put(bad);
      await assert.rejects(read);
    }
    put(latest);
    assert.equal(await read(), latest);
    await delay(180);
    assert.equal(updates, 3);
    return { version, updates, skippedReads: 2, negativeReads: 6, status };
  } finally {
    await client.close().catch(() => {});
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
(async () => {
  assert.equal(sdk, "2.6.0");
  const checks = [];
  for (const version of ["2025-11-25", "2026-07-28"])
    checks.push(await trial(version));
  console.log(JSON.stringify({ sdk, checks }));
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
