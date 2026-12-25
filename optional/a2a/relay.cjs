"use strict";
// Loopback A2A relay. The host alone supplies the watch policy and quote reader.
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const http = require("node:http");
const { once } = require("node:events");
const { createRequire } = require("node:module");
const path = require("node:path");
const load = createRequire(path.resolve(__dirname, "../../artifacts/a2a/package.json"));
const { A2A_PROTOCOL_VERSION, AgentCard, Message, SendMessageRequest } = load("@a2a-js/sdk");
const { ClientFactory, DefaultAgentCardResolver, JsonRpcTransportFactory } = load("@a2a-js/sdk/client");
const {
  AgentEvent,
  DefaultRequestHandler,
  InMemoryTaskStore,
  JsonRpcTransportHandler,
  ServerCallContext,
  validateVersion,
} = load("@a2a-js/sdk/server");
const { fromA2A, toA2A } = require("../../docs/bindings.js");
const cardFixture = require("../../examples/agent-card.json");
const version = require("./package-lock.json").packages["node_modules/@a2a-js/sdk"].version;
const installed = load("./node_modules/@a2a-js/sdk/package.json");
assert.equal(installed.name, "@a2a-js/sdk");
assert.equal(installed.version, version);
const replyPart = { mediaType: "application/json", data: { received: true } };

function respond(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

async function listen(fn) {
  const server = http.createServer((req, res) => {
    if (req.headers.host !== "127.0.0.1:" + server.address().port || req.headers.origin)
      return respond(res, 403, {});
    fn(req, res).catch(() => respond(res, 500, {}));
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return server;
}

async function openRelay({ scope, now, review, budget }) {
  assert.equal(A2A_PROTOCOL_VERSION, "1.0");
  assert.equal(typeof now, "function");
  assert.equal(typeof review, "function");
  assert.ok(Number.isSafeInteger(budget) && budget > 0);
  const token = "Bearer " + crypto.randomBytes(32).toString("hex");
  let cards = 0,
    executions = 0;
  const statusCodes = [];
  async function close() {
    if (!receiver?.listening) return;
    const closed = once(receiver, "close");
    receiver.close();
    receiver.closeAllConnections();
    await closed;
  }
  // The SDK owns the numeric transport ID and adds empty configuration.
  // Reject extra fields before SDK decoding can silently drop them.
  function canonical(packet, peer) {
    assert.ok(Number.isSafeInteger(packet.id) && packet.id > 0);
    const { configuration, ...params } = packet.params;
    assert.deepEqual(configuration, {});
    const view = { ...packet, params, id: params.message.messageId };
    return fromA2A(view, scope, peer, now());
  }

  const executor = {
    async execute(ctx, bus) {
      executions++;
      assert.equal(ctx.context.user.isAuthenticated, true);
      const { contextId, taskId, ...message } = Message.toJSON(ctx.userMessage);
      assert.equal(contextId, ctx.contextId);
      assert.equal(taskId, ctx.taskId);
      const packet = ctx.context.state.get("wire");
      assert.deepEqual(message, packet.params.message);
      const hint = canonical(packet, ctx.context.user.userName);
      await review(hint);
      // Acknowledge the reference only. Never disclose matching or watch state.
      bus.publish(
        AgentEvent.message(
          Message.fromJSON({
            messageId: "ack-" + message.messageId,
            role: "ROLE_AGENT",
            parts: [replyPart],
          }),
        ),
      );
    },
    async cancelTask() {
      throw new Error("No A2A tasks");
    },
  };

  let card, handler, receiver;
  try {
    receiver = await listen(async (req, res) => {
      if (req.method === "GET" && req.url === "/.well-known/agent-card.json") {
        assert.equal(req.headers.authorization, undefined);
        cards++;
        return respond(res, 200, AgentCard.toJSON(card));
      }
      if (req.method !== "POST" || req.url !== "/a2a") return respond(res, 404, {});
      if (req.headers.authorization !== token) return respond(res, 401, {});
      const requestedVersion = req.headers["a2a-version"];
      try {
        validateVersion(requestedVersion, card, "JSONRPC");
      } catch {
        return respond(res, 400, {});
      }
      const user = { isAuthenticated: true, userName: scope.peer };
      if (!(Number(req.headers["content-length"]) <= 8192)) return respond(res, 413, {});
      let body = "";
      req.setEncoding("utf8");
      for await (const chunk of req) body += chunk;
      const packet = JSON.parse(body);
      try {
        canonical(packet, user.userName);
      } catch {
        return respond(res, 422, {});
      }
      const context = new ServerCallContext({
        user,
        requestedVersion,
        state: new Map([["wire", structuredClone(packet)]]),
      });
      const reply = await handler.handle(packet, context);
      assert.equal(reply.id, packet.id);
      respond(res, 200, reply);
    });
    const origin = "http://127.0.0.1:" + receiver.address().port;
    const endpoint = origin + "/a2a";
    const manifest = structuredClone(cardFixture);
    assert.equal(manifest.supportedInterfaces.length, 1);
    manifest.supportedInterfaces[0].url = endpoint;
    manifest.securitySchemes = { relay: { httpAuthSecurityScheme: { scheme: "bearer" } } };
    manifest.securityRequirements = [{ schemes: { relay: {} } }];
    card = AgentCard.fromJSON(manifest);
    handler = new JsonRpcTransportHandler(
      new DefaultRequestHandler(card, new InMemoryTaskStore(), executor),
    );
    const pinned = async (url, init) => {
      const discovery = String(url) === origin + "/.well-known/agent-card.json";
      assert.ok(discovery || String(url) === endpoint);
      const response = await fetch(url, {
        ...init,
        redirect: "error",
        signal: AbortSignal.timeout(3000),
      });
      if (!discovery) {
        statusCodes.push(response.status);
        for (const text of [init.body, await response.clone().text()]) {
          // Opaque IDs may contain the ceiling digits by chance. Their identity
          // is checked separately from the remaining application payload.
          const body = JSON.parse(text);
          const event = body.params?.message?.parts?.[0]?.data;
          if (event && /^evt_[a-f0-9]{32}$/.test(event.eventId)) delete event.eventId;
          assert.ok(!JSON.stringify(body).includes(String(budget)) && !text.includes("private-cursor"));
          assert.equal(event?.cursor, undefined);
        }
      }
      return response;
    };
    const factory = new ClientFactory({
      cardResolver: new DefaultAgentCardResolver({ fetchImpl: pinned }),
      transports: [new JsonRpcTransportFactory({ fetchImpl: pinned })],
    });
    const client = await factory.createFromUrl(origin);
    assert.equal(client.protocolVersion, "1.0");
    assert.equal(cards, 1);

    async function send(event, messageId, options = {}) {
      const packet = toA2A(event, scope, messageId);
      if (options.mutate) options.mutate(packet.params.message);
      const result = await client.sendMessage(SendMessageRequest.fromJSON(packet.params), {
        serviceParameters: options.anonymous ? {} : { Authorization: token },
      });
      const reply = Message.toJSON(result);
      assert.equal(reply.messageId, "ack-" + messageId);
      assert.equal(reply.role, "ROLE_AGENT");
      assert.deepEqual(reply.parts, [replyPart]);
    }
    async function checkMismatch() {
      // v0.3 is not advertised. Check a mismatched header independently of the v1 SDK client.
      const unsupported = toA2A(
        {
          eventId: "test-version",
          name: "offer.changed",
          timestamp: new Date(now() * 1000).toISOString().replace(".000Z", "Z"),
          data: { merchant: scope.merchant, sku: scope.sku, version: 2 },
        },
        scope,
        "old-version",
      );
      unsupported.id = 1;
      unsupported.params.configuration = {};
      const mismatch = await fetch(endpoint, {
        method: "POST",
        redirect: "error",
        headers: { Authorization: token, "A2A-Version": "0.3", "Content-Type": "application/json" },
        body: JSON.stringify(unsupported),
      });
      assert.equal(mismatch.status, 400);

      return mismatch.status;
    }
    return {
      send,
      close,
      checkMismatch,
      statusCodes,
      get executions() {
        return executions;
      },
      cards,
      sdk: installed.version,
      protocol: client.protocolVersion,
    };
  } catch (error) {
    await close();
    throw error;
  }
}
module.exports = { openRelay, listen, respond };
