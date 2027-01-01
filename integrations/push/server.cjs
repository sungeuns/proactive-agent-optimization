"use strict";
const { createServer } = require("node:http");
const { createHash } = require("node:crypto");
const { once } = require("node:events");
const { z } = require("zod");
const { McpServer } = require("@modelcontextprotocol/server");
const { serveStdio } = require("@modelcontextprotocol/server/stdio");
const { EventsExtension } = require("@modelcontextprotocol/server/ext/events");
const { makeQuote, makeHint } = require("@sungeuns/offerwatch");
const {
  now,
  requireValue,
  number,
  scope,
  token,
  atomic,
  openState,
  feed,
} = require("./state.cjs");
const { binding } = require("./binding.cjs");

// The binding is fixed by the operator. No destination ever comes from MCP or a webhook.
function bridge(env, db, fetchImpl) {
  const source = env.OW_SOURCE;
  const { resource, subject } = binding(env);
  const { merchant, sku, fee } = resource ? {} : scope(env);
  const shop = resource
    ? require("./resource.cjs").resource(env, fetchImpl)
    : source === "woocommerce"
      ? require("./woocommerce.cjs").woocommerce(env, fetchImpl)
      : require("./shopify.cjs").shopify(env, fetchImpl);
  const identity = JSON.stringify([
    source,
    shop.identity,
    subject,
    merchant,
    sku,
    fee,
  ]);
  db.prepare(
    "INSERT OR IGNORE INTO feed(id,binding,rev,priced) VALUES(1,?,1,0)",
  ).run(identity);
  requireValue(feed(db).binding === identity);
  function accept(headers, raw) {
    const clock = now();
    const key = shop.accept(headers, raw, clock);
    if (key === null) return null;
    const digest = createHash("sha256").update(raw).digest("hex");
    return atomic(db, () => {
      if (resource && shop.latest() <= feed(db).minimum) return null;
      db.prepare("DELETE FROM deliveries WHERE until<=?").run(clock);
      const old = db
        .prepare("SELECT digest FROM deliveries WHERE key=?")
        .get(key);
      if (old) {
        requireValue(old.digest === digest);
        return null;
      }
      requireValue(
        db.prepare("SELECT count(*) AS n FROM deliveries").get().n < 4096,
      );
      db.prepare("INSERT INTO deliveries VALUES(?,?,?)").run(
        key,
        digest,
        clock + 300,
      );
      const { rev } = db
        .prepare(
          "UPDATE feed SET rev=rev+1, minimum=max(minimum,?) WHERE id=1 RETURNING rev",
        )
        .get(shop.latest?.() ?? 0);
      const timestamp = new Date(clock * 1000)
        .toISOString()
        .replace(".000Z", "Z");
      if (resource)
        return {
          name: "resource.changed",
          eventId: "resource-" + rev,
          timestamp,
          data: { subject, version: rev },
        };
      return JSON.parse(
        makeHint({
          merchant,
          sku,
          version: rev,
          eventId: "ow-" + rev,
          timestamp,
        }),
      );
    });
  }
  async function read() {
    const start = feed(db);
    const snapshot = await shop.read(start.minimum);
    if (resource)
      return atomic(db, () => {
        const current = feed(db);
        const { revision, status } = snapshot;
        requireValue(current.rev === start.rev && revision >= current.minimum);
        requireValue(
          revision !== current.upstream || status === current.status,
        );
        const version =
          current.rev +
          Number(
            current.priced === current.rev && revision !== current.upstream,
          );
        db.prepare(
          "UPDATE feed SET rev=?,priced=?,minimum=?,upstream=?,status=? WHERE id=1",
        ).run(version, version, revision, revision, token(status));
        return JSON.stringify({
          subject,
          revision,
          status,
          version,
          valid_until: now() + 30,
        });
      });
    const { price, stock } = snapshot;
    const total = price + fee;
    return atomic(db, () => {
      // Refuse an in-flight response crossed by another signed invalidation.
      const current = feed(db);
      requireValue(current.rev === start.rev);
      const changed =
        current.priced === current.rev &&
        (current.total !== total || current.stock !== Number(stock));
      const version = current.rev + Number(changed);
      const quote = makeQuote({
        merchant,
        sku,
        stock,
        version,
        total,
        valid_until: now() + 30,
      });
      db.prepare(
        "UPDATE feed SET rev=?,priced=?,total=?,stock=? WHERE id=1",
      ).run(version, version, total, Number(stock));
      return quote;
    });
  }
  return { accept, read };
}

async function listen(env, handler, publish) {
  const path = "/webhooks/" + env.OW_SOURCE;
  const http = createServer(
    { requestTimeout: 10000, headersTimeout: 8000 },
    async (req, res) => {
      const reply = (status) =>
        res.writeHead(status, { "Cache-Control": "no-store" }).end();
      if (req.method !== "POST" || req.url !== path) return reply(404);
      if (
        req.headers.origin ||
        !/^application\/json(?:\s*;|$)/i.test(req.headers["content-type"] || "")
      )
        return reply(415);
      let hint;
      try {
        const chunks = [];
        let len = 0;
        for await (const chunk of req) {
          len += chunk.length;
          if (len > 16384) return reply(413);
          chunks.push(chunk);
        }
        hint = handler(req.headers, Buffer.concat(chunks));
      } catch {
        return reply(401);
      }
      // Receipt acknowledges the durable floor, independently of the private decision.
      reply(202);
      if (hint) {
        try {
          await publish(hint);
        } catch {
          console.error("Push failed. Restart the agent to reconcile.");
          process.exit(1);
        }
      }
    },
  );
  http.listen(number(env.OW_PORT, 1024, 65535), "127.0.0.1");
  await once(http, "listening");
  return http;
}

async function start(env, fetchImpl) {
  const db = openState(env.OW_STATE_DIR);
  const store = bridge(env, db, fetchImpl);
  const { resource, event, tool, args } = binding(env);
  const events = new EventsExtension();
  const server = new McpServer(
    { name: "offerwatch-push", version: "0.1.0" },
    { extensions: [events] },
  );
  const inputSchema = resource
    ? z.strictObject({ subject: z.literal(args.subject) })
    : z.strictObject({ sku: z.literal(args.sku) });
  const stream = events.registerEvent(event, {
    description:
      "A verified change invalidated the last observation. Read current state.",
    emitOnly: true,
    delivery: { poll: false, webhook: false },
    inputSchema,
    payloadSchema: inputSchema.extend({
      ...(resource ? {} : { merchant: z.literal(env.OW_MERCHANT) }),
      version: z.int().positive(),
    }),
    match: (_ctx, notice, filter) =>
      resource
        ? notice.data.subject === filter.subject
        : notice.data.sku === filter.sku,
  });
  const listener = await listen(
    env,
    store.accept,
    ({ eventId, timestamp, data }) => stream.emit({ eventId, timestamp, data }),
  );
  listener.unref();
  process.stdin.once("end", () => listener.close());
  server.registerTool(
    tool,
    {
      description: resource
        ? "Read the current status of the configured subject."
        : "Read the current KRW delivered total and stock for the configured variant. Never authorizes an order.",
      inputSchema,
      annotations: { readOnlyHint: true },
    },
    async () => {
      try {
        const text = await store.read();
        return {
          content: [{ type: "text", text }],
          structuredContent: JSON.parse(text),
        };
      } catch {
        return {
          isError: true,
          content: [{ type: "text", text: "Current state unavailable" }],
        };
      }
    },
  );
  serveStdio(() => server, {
    legacy: "serve",
    onerror: () => console.error("MCP request failed"),
  });
}
if (require.main === module)
  start(process.env).catch(() => {
    console.error(
      "Check the merchant configuration, private state directory and callback port.",
    );
    process.exitCode = 1;
  });
module.exports = { bridge, listen, start };
