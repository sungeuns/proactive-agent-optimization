"use strict";
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { setTimeout: delay } = require("node:timers/promises");
const { Client } = require("@modelcontextprotocol/client");
const { StdioClientTransport } = require("@modelcontextprotocol/client/stdio");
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
const sdk = JSON.parse(
  fs.readFileSync(
    "/lab/node_modules/@modelcontextprotocol/client/package.json",
  ),
);
assert.equal(sdk.name, "@modelcontextprotocol/client");
assert.equal(sdk.version, "2.6.0");
const latest = "offerwatch://local/latest";
const journal = "offerwatch://local/journal";
const updated = "notifications/resources/updated";
const tag = "io.modelcontextprotocol/subscriptionId";
const opts = { timeout: 4000 };
const file = "/tmp/shop/public.jsonl";
const clients = [];
const readings = new Map();
function replace(raw) {
  if (raw === null) {
    fs.unlinkSync(file);
    return;
  }
  fs.writeFileSync(file + ".tmp", raw, { flag: "wx" });
  fs.renameSync(file + ".tmp", file);
}
function fixture(n) {
  return [120000, 101000, 98000, 99000, 120000, 99000, 102000]
    .slice(0, n)
    .map(
      (p, i) =>
        JSON.stringify([
          "OfferWatch-Pages-1",
          "Store",
          i ? 99 + i : 0,
          100 + i,
          [[100 + i, [["BOOK", p]]]],
        ]) + "\n",
    )
    .join("");
}
async function connect(current) {
  const version = current ? "2026-07-28" : "2025-11-25";
  const transport = new StdioClientTransport({
    command: "/usr/bin/python3",
    args: ["-I", "-B", "-S", "/lab/seller.pyz", "mcp", "Store", "public.jsonl"],
    cwd: "/tmp/shop",
    env: {},
  });
  const client = new Client(
    { name: "local-wake-check", version: "1.0.0" },
    { versionNegotiation: { mode: current ? { pin: version } : "legacy" } },
  );
  const opened = new Map();
  const state = {
    version,
    subscriptions: 0,
    cancellations: 0,
    notices: 0,
    pairs: 0,
    refused: 0,
    quiet: 0,
    first_us: [],
  };
  const arrivals = [];
  const sent = transport.send.bind(transport);
  const ids = new Map();
  transport.send = (msg, ...args) => {
    assert.doesNotMatch(
      JSON.stringify(msg),
      /BOOK|PEN|100000|95000|\.db|watch\.json|public\.jsonl|\/tmp|budget|"sku"|"cap"/,
    );
    if (msg.method === "subscriptions/listen")
      ids.set(msg.params.notifications.resourceSubscriptions[0], msg.id);
    return sent(msg, ...args);
  };
  client.setNotificationHandler(updated, (notification) => {
    arrivals.push({
      params: notification.params,
      when: process.hrtime.bigint(),
    });
  });
  clients.push(client);
  await client.connect(transport, opts);
  assert.equal(client.getNegotiatedProtocolVersion(), version);
  assert.deepEqual(client.getServerCapabilities(), {
    resources: { subscribe: true },
  });
  const list = await client.listResources({}, opts);
  assert.deepEqual(
    list.resources.map((r) => r.uri),
    [latest, journal],
  );
  async function subscribe(uri) {
    if (current) {
      const filter = { resourceSubscriptions: [uri] };
      const connection = await client.listen(filter, opts);
      assert.deepEqual(connection.honoredFilter, filter);
      assert.ok(ids.has(uri));
      opened.set(uri, connection);
    } else {
      await client.subscribeResource({ uri }, opts);
    }
    state.subscriptions++;
  }
  async function stop(uri) {
    if (current) {
      const openedStream = opened.get(uri);
      await openedStream.close();
      assert.equal(await openedStream.closed, "local");
      opened.delete(uri);
    } else {
      await client.unsubscribeResource({ uri }, opts);
    }
    state.cancellations++;
  }
  async function pair(n) {
    const raw = fixture(n);
    const sha256 = createHash("sha256").update(raw).digest("hex");
    const card = JSON.stringify({
      bytes: Buffer.byteLength(raw),
      end: 99 + n,
      lines: n,
      series: "Store",
      sha256,
    });
    for (const [uri, text, mimeType] of [
      [latest, card, "application/json"],
      [journal, raw, "application/x-ndjson"],
    ]) {
      const result = await client.readResource({ uri }, opts);
      assert.deepEqual(result.contents, [{ uri, text, mimeType }]);
    }
    state.pairs++;
  }
  async function broken() {
    for (const uri of [latest, journal]) {
      await assert.rejects(
        client.readResource({ uri }, opts),
        (err) => err.code === (current ? -32603 : -32001),
      );
      state.refused++;
    }
  }
  async function wait(since, wanted) {
    const until = Date.now() + 3000;
    while (arrivals.length < wanted.length && Date.now() < until)
      await delay(10);
    assert.equal(arrivals.length, wanted.length);
    const us = Number((arrivals[0].when - since) / 1000n);
    assert.ok(us > 0 && us <= 3000000);
    state.first_us.push(us);
    for (const uri of wanted) {
      const params = current
        ? { uri, _meta: { [tag]: ids.get(uri) } }
        : { uri };
      assert.deepEqual(arrivals.shift().params, params);
      state.notices++;
    }
  }
  function quiet() {
    assert.deepEqual(arrivals, []);
    state.quiet++;
  }
  readings.set(version, state);
  return { subscribe, stop, pair, broken, quiet, wait };
}
async function main() {
  process.umask(0o077);
  fs.mkdirSync("/tmp/shop");
  replace(fixture(1));
  const peers = [await connect(false), await connect(true)];
  const both = async (method, ...args) =>
    Promise.all(peers.map((p) => p[method](...args)));
  async function quiet() {
    await delay(320);
    await both("quiet");
  }
  async function publish(n, wanted) {
    const raw = fixture(n);
    const since = process.hrtime.bigint();
    replace(raw);
    await both("wait", since, wanted);
    await both("pair", n);
  }
  await both("subscribe", latest);
  await both("subscribe", journal);
  await both("pair", 1);
  await quiet();
  await publish(3, [latest, journal]);
  replace(fixture(3));
  await quiet();
  for (const broken of [
    fixture(4).slice(0, -1),
    fixture(4).replace("120000", "120001"),
    null,
  ]) {
    replace(broken);
    await quiet();
    await both("broken");
  }
  await publish(4, [latest, journal]);
  await both("stop", journal);
  await publish(5, [latest]);
  await both("stop", latest);
  replace(fixture(6));
  await quiet();
  await both("subscribe", latest);
  await both("pair", 6);
  await quiet();
  await publish(7, [latest]);
  await both("stop", latest);
  assert.equal(fs.readFileSync(file, "ascii"), fixture(7));
  assert.deepEqual(fs.readdirSync("/tmp/shop"), ["public.jsonl"]);
  await Promise.all(clients.map((c) => c.close()));
  process.stdout.write(
    JSON.stringify({
      sdk: sdk.version,
      interfaces,
      clients: [...readings.values()],
    }) + "\n",
  );
}
main().catch((err) => {
  const at = String(err.stack)
    .split("\n")
    .find((s) => s.includes("/lab/worker.cjs:"));
  process.stderr.write(
    "Isolated MCP wake test failed" + (at ? " " + at.trim() : "") + "\n",
  );
  process.exit(1);
});
