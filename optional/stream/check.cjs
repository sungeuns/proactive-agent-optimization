"use strict";
// The SDK is responsible for event discovery, active stream, matching and cancellation.
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const path = require("node:path");
const load = createRequire(
  path.resolve(__dirname, "../../artifacts/stream/package.json"),
);
const { z } = load("zod");
const { Client, InMemoryTransport } = load("@modelcontextprotocol/client");
const { EventsClientExtension } = load(
  "@modelcontextprotocol/client/ext/events",
);
const { serveStdio } = load("@modelcontextprotocol/server/stdio");
const { McpServer } = load("@modelcontextprotocol/server");
const { EventsExtension } = load("@modelcontextprotocol/server/ext/events");
const { checkOffer, toA2A, fromA2A } = require("../../docs/bindings.js");

const scope = { merchant: "demo", sku: "Q", peer: "shop-adapter" };
const seconds = () => Math.floor(Date.now() / 1000);
const eventName = "offer.changed";

async function run() {
  const source = new EventsExtension();
  const sink = new EventsClientExtension();
  const server = new McpServer(
    { name: "pao-merchant", version: "0.2.1" },
    { extensions: [source] },
  );
  const client = new Client(
    { name: "pao-receiver", version: "0.2.1" },
    {
      versionNegotiation: { mode: { pin: "2026-07-28" } },
      extensions: [sink],
    },
  );
  const errors = [];
  server.server.onerror = client.onerror = (err) =>
    errors.push(err.code || err.message);
  const [tx, rx] = InMemoryTransport.createLinkedPair();
  const methods = [];
  const send = tx.send.bind(tx);
  tx.send = async (message, ...rest) => {
    if (message.method) methods.push(message.method);
    return send(message, ...rest);
  };
  const watch = {
    active: true,
    ceiling: 700000,
    expires: seconds() + 600,
    lastVersion: 1,
  };
  const inbox = [];
  let reads = 0,
    mismatched = 0;
  let quote = {
    merchant: "demo",
    sku: "Q",
    currency: "KRW",
    total: 1000000,
    version: 1,
    stock: true,
    valid_until: seconds() + 600,
  };
  const schema = z.strictObject({ sku: z.enum(["Q", "S"]) });
  const change = source.registerEvent(eventName, {
    description: "A committed offer revision is available.",
    emitOnly: true,
    delivery: { poll: false, webhook: false },
    inputSchema: schema,
    payloadSchema: schema.extend({
      merchant: z.literal("demo"),
      version: z.int().positive(),
    }),
    match: (_ctx, event, args) => {
      const keep = event.data.sku === args.sku;
      if (!keep) mismatched++;
      return keep;
    },
  });
  server.registerTool(
    "get_offer",
    {
      description: "Read current delivered total for the Q variant",
      inputSchema: z.strictObject({ sku: z.literal("Q") }),
      annotations: { readOnlyHint: true },
    },
    async () => {
      reads++;
      return {
        content: [{ type: "text", text: JSON.stringify(quote) }],
        structuredContent: { ...quote },
      };
    },
  );
  const publish = async (sku, version, total) => {
    if (sku === "Q") quote = { ...quote, version, total };
    return change.emit({
      eventId: "event-" + sku + "-" + version,
      timestamp: new Date(seconds() * 1000).toISOString().replace(".000Z", "Z"),
      data: { merchant: "demo", sku, version },
    });
  };
  const host = serveStdio(() => server, {
    transport: rx,
    legacy: "reject",
    onerror: (err) => errors.push(err.message),
  });
  let subscription;
  try {
    await client.connect(tx);
    assert.equal(sink.supported, true);
    const catalog = await sink.list();
    assert.deepEqual(
      catalog.events.map((entry) => entry.name),
      [eventName],
    );
    assert.deepEqual(catalog.events[0].delivery, ["push"]);
    subscription = await sink.subscribe({
      name: eventName,
      arguments: { sku: scope.sku },
      delivery: "push",
    });
    assert.equal(subscription.deliveryMode, "push");
    const iterator = subscription[Symbol.asyncIterator]();

    async function processNext(expected) {
      const { done, value } = await iterator.next();
      assert.ok(!done);
      assert.equal(value.data.version, expected);
      // Exercise the structured A2A shape with an independently selected test peer.
      const packet = toA2A(value, scope, "hop-" + expected);
      const hint = fromA2A(packet, scope, scope.peer, seconds());
      if (
        !watch.active ||
        seconds() >= watch.expires ||
        watch.lastVersion >= hint.data.version
      )
        return;
      const result = await client.callTool({
        name: "get_offer",
        arguments: { sku: scope.sku },
      });
      assert.ok(!result.isError);
      const current = checkOffer(result.structuredContent, scope, seconds());
      if (
        current.version < hint.data.version ||
        current.version <= watch.lastVersion
      )
        return;
      watch.lastVersion = current.version;
      if (
        watch.active &&
        seconds() < watch.expires &&
        current.stock &&
        current.total <= watch.ceiling
      ) {
        inbox.push({ revision: current.version, total: current.total });
        watch.active = false;
      }
    }
    assert.equal(reads, 0);
    await publish("S", 2, 500000);
    await publish("Q", 2, 650000);
    await publish("Q", 3, 900000); // withdraw before the consumer makes its first read
    await processNext(2);
    await processNext(3);
    assert.equal(mismatched, 1);
    assert.equal(reads, 1);
    assert.deepEqual(inbox, []);
    await publish("Q", 4, 680000);
    await processNext(4);
    await publish("Q", 5, 620000);
    await processNext(5);
    assert.deepEqual(inbox, [{ revision: 4, total: 680000 }]);
    assert.equal(reads, 2);
    await subscription.cancel();
    assert.ok((await iterator.next()).done);
    subscription = null;
    await publish("Q", 6, 600000);
    assert.equal(reads, 2);
    assert.equal(methods.filter((x) => x === "events/stream").length, 1);
    assert.equal(methods.filter((x) => x === "events/poll").length, 0);
    assert.deepEqual(errors, []);
    return {
      transport: "official in-memory MCP pair",
      delivery: "push",
      streams: 1,
      event_polls: 0,
      different_variant_filtered: mismatched,
      current_offer_calls: reads,
      withdrawn_sale_receipts: 0,
      inbox,
      cancelled: true,
    };
  } finally {
    if (subscription) await subscription.cancel();
    await client.close();
    await host.close();
  }
}

const timer = setTimeout(() => {
  console.error("MCP push check timed out");
  process.exit(1);
}, 10000);
run()
  .then((result) => console.log(JSON.stringify(result, null, 2)))
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  })
  .finally(() => clearTimeout(timer));
