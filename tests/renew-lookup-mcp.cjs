"use strict";
// Read recorded Woo prices over two real MCP stdio clients. No remote service, model or cart.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createRequire } = require("node:module");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const pkg = path.resolve(
  process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp"),
);
const local = createRequire(path.join(pkg, "package.json"));
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(pkg, "node_modules/@modelcontextprotocol/client/package.json"),
  ),
);
assert.equal(sdk.version, "2.6.0");
const { Client } = local("@modelcontextprotocol/client");
const { StdioClientTransport } = local("@modelcontextprotocol/client/stdio");
const kit = process.argv[2] && path.resolve(process.argv[2]);
const python = process.env.RENEW_PYTHON || "python3";
const dir = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-prices-")),
);
const file = path.join(dir, "observations.csv");
const uri = "offerwatch://local/regular-prices";
const opts = { timeout: 4500 };
const raw = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-delivery.json"),
  ),
);
const stats = {
  sdk: sdk.version,
  sessions: 0,
  subscriptionUpdates: 0,
  reconnections: 0,
  rejected: 0,
  exact: 0,
  privateChecks: 0,
};
function args(mcp) {
  return kit
    ? ["-I", "-B", "-S", kit, ...(mcp ? ["mcp"] : [])]
    : ["-B", "-S", "-m", "tools.offerwatch_renew_lookup" + (mcp ? "_mcp" : "")];
}
function csv(doc, phases) {
  const rows = ["sku,from_ms,to_ms,regular,unit"];
  for (const k of phases) {
    const { raw, start, end } = doc[k];
    for (const { sku, prices } of JSON.parse(raw))
      rows.push(
        [sku, start, end, prices.regular_price, prices.price].join(","),
      );
  }
  return rows.join("\n") + "\n";
}
function replace(text) {
  fs.writeFileSync(file + ".tmp", text, { flag: "wx" });
  fs.renameSync(file + ".tmp", file);
}
function inspect(packet, since, expected, watch = []) {
  const input = path.join(dir, "public.json");
  fs.writeFileSync(input, packet, { flag: "wx" });
  const fd = fs.openSync(input, "r");
  let p;
  try {
    p = spawnSync(
      python,
      [
        ...args(false),
        "--since-ms",
        String(since),
        ...watch.flatMap((x) => ["--watch", x]),
      ],
      { stdio: [fd, "pipe", "pipe"], cwd: kit ? dir : root, timeout: 5000 },
    );
  } finally {
    fs.closeSync(fd);
    fs.unlinkSync(input);
  }
  if (p.error) throw p.error;
  assert.equal(p.status, 0, p.stderr.toString());
  const obj = JSON.parse(p.stdout);
  assert.equal(obj.status, "candidates_only");
  assert.deepEqual(obj.check, expected);
  stats.privateChecks++;
}
async function run(doc, modern) {
  const v = modern ? "2026-07-28" : "2025-11-25";
  const base = ["initial", "early"];
  const first = csv(doc, base);
  const latest = csv(doc, [...base, "late", "first"]);
  replace(first);
  const events = [];
  async function open() {
    const channel = new StdioClientTransport({
      command: python,
      args: [...args(true), file],
      cwd: kit ? dir : root,
      env: {},
    });
    const send = channel.send.bind(channel);
    channel.send = (m, ...args) => {
      assert.doesNotMatch(
        JSON.stringify(m),
        /WX-|observations\.csv|registered|since|watchlist|100000|95000|\.db|\/tmp|private_ms/,
      );
      return send(m, ...args);
    };
    const c = new Client(
      { name: "public-history-reader", version: "0.1.0" },
      { versionNegotiation: { mode: modern ? { pin: v } : "legacy" } },
    );
    c.setNotificationHandler("notifications/resources/updated", ({ params }) =>
      events.push(params.uri),
    );
    await c.connect(channel, opts);
    assert.equal(c.getNegotiatedProtocolVersion(), v);
    assert.deepEqual(c.getServerCapabilities(), {
      resources: { subscribe: true },
    });
    assert.equal(c.getServerVersion().name, "offerwatch-price-history");
    const resources = await c.listResources({}, opts);
    assert.deepEqual(
      resources.resources.map((x) => x.uri),
      [uri],
    );
    stats.sessions++;
    return c;
  }
  async function read(c) {
    const { contents } = await c.readResource({ uri }, opts);
    assert.equal(contents.length, 1);
    assert.equal(contents[0].mimeType, "application/json");
    assert.equal(contents[0].uri, uri);
    assert.ok(!JSON.stringify(contents).includes(dir));
    return contents[0].text;
  }
  const old = await open();
  try {
    const earlier = await read(old);
    assert.equal(JSON.parse(earlier)[1], doc.early.end);
  } finally {
    await old.close();
  }
  // The client was disconnected throughout the other group's return to regular price.
  replace(latest);
  const c = await open();
  stats.reconnections++;
  try {
    const packet = await read(c);
    assert.equal(packet, doc.packet);
    stats.exact++;
    inspect(packet, doc.t - 12000, doc.selected.packet);
    inspect(
      packet,
      doc.t - 12000,
      [doc.selected.packet[0]],
      [doc.selected.packet[0]],
    );
    inspect(
      packet,
      doc.t - 5500,
      doc.selected.packet.filter((x) => !doc.selected.probe.includes(x)),
    );
    inspect(packet, doc.t - 3000, []);
    await assert.rejects(
      c.readResource({ uri: "offerwatch://local/board" }, opts),
      (e) => e.code === -32002,
    );
    stats.rejected++;
    const handle = modern
      ? await c.listen({ resourceSubscriptions: [uri] }, opts)
      : await c.subscribeResource({ uri }, opts);
    for (const bad of [
      first,
      latest.replace("WX-101", "OTHER"),
      latest.replace("95000", "93000"),
      latest + "broken\n",
    ]) {
      replace(bad);
      await assert.rejects(
        c.readResource({ uri }, opts),
        (e) => e.code === -32603,
      );
      stats.rejected++;
    }
    await delay(150);
    assert.deepEqual(events, []);
    replace(csv(doc, [...base, "late", "first", "last"]));
    const end = Date.now() + 4000;
    while (events.length === 0 && Date.now() < end) await delay(18);
    assert.deepEqual(events, [uri]);
    stats.subscriptionUpdates++;
    const fresh = await read(c);
    const posted = JSON.parse(fresh);
    assert.equal(posted[1], doc.last.end);
    // This record appends one extra discounted observation. The latest normal is unchanged.
    assert.equal(fresh, doc.packet2);
    stats.exact++;
    inspect(fresh, doc.t - 12000, doc.selected.packet);
    replace(csv(doc, [...base, "late", "first", "last"]));
    await delay(210);
    assert.deepEqual(events, [uri]);
    if (modern) await handle.close();
    else await c.unsubscribeResource({ uri }, opts);
  } finally {
    await c.close();
  }
}
(async () => {
  try {
    for (const doc of raw)
      for (const modern of [false, true]) await run(doc, modern);
    assert.deepEqual(fs.readdirSync(dir), ["observations.csv"]);
    console.log(JSON.stringify(stats));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
