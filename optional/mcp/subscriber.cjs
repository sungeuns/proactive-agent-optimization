"use strict";
// Isolated official SDK client. The Python parent alone owns the product feed.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { createServer } = require("node:http");
const { createRequire } = require("node:module");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { checkOffer } = require("../../docs/bindings.js");
const { openRelay } = require("../a2a/relay.cjs");
const load = createRequire(path.resolve(__dirname, "../../artifacts/mcp/package.json"));
const { Client, StreamableHTTPClientTransport } = load("@modelcontextprotocol/client");
const { EventsClientExtension } = load("@modelcontextprotocol/client/ext/events");

const { UnsubscribeEventsResultSchema } = load("@modelcontextprotocol/core/ext/events");

const lines = createInterface({ input: process.stdin });
const commands = lines[Symbol.asyncIterator]();
const emit = (msg) => console.log(JSON.stringify(msg));
async function receive() {
  const line = await commands.next();
  assert.equal(line.done, false);
  return JSON.parse(line.value);
}
const seconds = () => Math.floor(Date.now() / 1000);

async function run() {
  const errors = [],
    methods = [],
    stops = [];
  let handler, url, relay;
  const receiver = createServer(async (req, res) => {
    try {
      if (req.headers.host !== "127.0.0.1:" + localPort || req.headers.origin)
        return res.writeHead(403).end();
      if (req.method !== "POST" || req.url !== "/events" || !handler)
        return res.writeHead(404).end();
      const chunks = [];
      let length = 0;
      for await (const part of req) {
        length += part.length;
        if (length > 16384) return res.writeHead(413).end();
        chunks.push(part);
      }
      // Let the official SDK authenticate the unmodified POST body.
      const response = await handler(
        new Request(url, {
          method: req.method,
          headers: req.headers,
          body: Buffer.concat(chunks),
        }),
      );
      res.writeHead(response.status, Object.fromEntries(response.headers));
      res.end(Buffer.from(await response.arrayBuffer()));
    } catch {
      errors.push("receiver");
      res.writeHead(500).end();
    }
  });
  receiver.listen(0, "127.0.0.1");
  await once(receiver, "listening");
  const localPort = receiver.address().port;
  url = "http://127.0.0.1:" + localPort + "/events";
  const events = new EventsClientExtension({ webhook: { url } });
  handler = events.createWebhookHandler();
  const client = new Client(
    { name: "pao-subscriber", version: "0.4.1" },
    {
      versionNegotiation: { mode: { pin: "2026-07-28" } },
      extensions: [events],
    },
  );
  client.onerror = (err) => errors.push(err.code || "client");
  try {
    emit({ localPort });
    const { port, key, fault } = await receive();
    assert.ok(Number.isInteger(port) && port > 0 && port <= 65535);
    const endpoint = new URL("http://127.0.0.1:" + port + "/mcp");
    const transport = new StreamableHTTPClientTransport(endpoint, {
      requestInit: { headers: { Authorization: "Bearer " + key }, redirect: "error" },
      fetch: async (input, init) => {
        assert.equal(input instanceof Request ? input.url : String(input), endpoint.href);
        const method = new Headers(init?.headers ?? input.headers).get("Mcp-Method");
        assert.ok(method);
        methods.push(method);
        const response = await fetch(input, init);
        if (method === "events/unsubscribe") {
          const reply = await response
            .clone()
            .json()
            .catch(() => null);
          stops.push(response.ok && reply?.result?.resultType === "complete" && !reply.error);
        }
        return response;
      },
    });
    await client.connect(transport);
    assert.equal(events.supported, true);
    const catalog = (await events.list()).events;
    assert.deepEqual(
      catalog.map((e) => [e.name, e.delivery]),
      [["offer.changed", ["webhook"]]],
    );
    const scope = { merchant: "demo", sku: "Q", peer: "local-adapter" };
    async function read() {
      const result = await client.callTool({ name: "get_offer", arguments: { sku: scope.sku } });
      assert.equal(result.isError, false);
      return checkOffer(result.structuredContent, scope, seconds());
    }
    const initial = await read();
    assert.equal(initial.version, 1);
    assert.equal(initial.total, 1000000);
    const watch = { active: true, ceiling: 700000, end: seconds() + 60, last: 1 };
    const subscribe = (grant) =>
      events.subscribe({
        name: catalog[0].name,
        arguments: { sku: scope.sku, grant },
        delivery: "webhook",
        onGap: () => errors.push("gap"),
      });
    const first = await subscribe("first");
    const iterator = first[Symbol.asyncIterator]();
    assert.equal(first.deliveryMode, "webhook");
    const inbox = [],
      revisions = [];
    // Only the recipient decides whether to read a quote or display a result.
    async function review({ data }) {
      revisions.push(data.version);
      if (!watch.active || seconds() >= watch.end || data.version <= watch.last) return;
      const quote = await read();
      assert.ok(quote.version >= data.version);
      watch.last = quote.version;
      if (watch.active && seconds() < watch.end && quote.stock && quote.total <= watch.ceiling) {
        inbox.push({ version: quote.version, total: quote.total });
        watch.active = false;
      }
    }
    relay = await openRelay({ scope, now: seconds, review, budget: watch.ceiling });
    if (!fault) {
      const other = await subscribe("second");
      await other.cancel();
      assert.deepEqual(stops, [true]);
      // The second read closes the baseline-to-subscribe gap for this fixed fixture.
      assert.deepEqual(await read(), initial);
      emit({ phase: "active" });
      assert.equal(await receive(), "updated");
      for (const expected of [2, 3, 4, 5]) {
        const { done, value } = await iterator.next();
        assert.equal(done, false);
        await relay.send(value, "notice-" + expected);
        assert.equal(revisions.at(-1), expected);
        if (expected === 2) {
          assert.equal(watch.last, 3);
          assert.deepEqual(inbox, []);
          emit({ phase: "correction" });
          assert.equal(await receive(), "eligible");
        }
        if (expected === 4) {
          assert.deepEqual(inbox, [{ version: 4, total: 680000 }]);
          emit({ phase: "received" });
          assert.equal(await receive(), "further");
        }
      }
    }
    watch.active = false;
    await first.cancel();
    assert.equal((await iterator.next()).done, true);
    assert.deepEqual(stops, fault ? [false] : [true, true]);
    emit({ phase: "stopped" });
    if (stops.at(-1) === false) {
      // A resolved cancel() ended the local loop. Confirm server cleanup separately.
      assert.equal(await receive(), "retry");
      await client.request(
        {
          method: "events/unsubscribe",
          params: {
            name: catalog[0].name,
            arguments: { sku: scope.sku, grant: "first" },
            delivery: { url },
          },
        },
        UnsubscribeEventsResultSchema,
        { timeout: 3000 },
      );
      assert.deepEqual(stops, [false, true]);
      emit({ phase: "retried" });
    }
    assert.equal(await receive(), "confirmed");
    const count = (name) => methods.filter((method) => method === name).length;
    assert.equal(count("events/subscribe"), fault ? 1 : 2);
    assert.equal(count("events/poll") + count("events/stream"), 0);
    assert.equal(count("tools/call"), fault ? 1 : 4);
    assert.deepEqual(errors, fault ? ["CLIENT_HTTP_NOT_IMPLEMENTED"] : []);
    assert.equal(relay.executions, fault ? 0 : 4);
    assert.deepEqual(relay.statusCodes, fault ? [] : [200, 200, 200, 200]);
    emit({
      transport: "MCP webhook + A2A HTTP",
      delivery: first.deliveryMode,
      a2a_calls: relay.executions,
      revisions,
      inbox,
      reads: count("tools/call"),
      polls: count("events/poll"),
      stops,
      errors,
    });
  } finally {
    if (relay) await relay.close();
    await client.close();
    receiver.close();
    receiver.closeAllConnections();
    lines.close();
  }
}
const timeout = setTimeout(() => process.exit(2), 18000);
run()
  .catch((error) => {
    // SDK errors can carry private HTTP context. Keep only the failure location.
    console.error(
      error.name,
      error.code || "failed",
      error.stack
        ?.split("\n")
        .find((s) => s.includes("subscriber.cjs:"))
        ?.match(/:\d+:\d+/)?.[0],
    );
    process.exitCode = 1;
  })
  .finally(() => {
    clearTimeout(timeout);
    process.stdin.destroy();
  });
