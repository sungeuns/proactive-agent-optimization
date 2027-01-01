"use strict";

// Isolate header-table and reconnect costs for the synthetic stable revisits.
// No remote address, file, caller-supplied headers or store needed.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const http2 = require("node:http2");
const { join } = require("node:path");
const { gzipSync, gunzipSync } = require("node:zlib");
const { digest, presets } = require("./markup-live-browser.cjs");

const plan = join(__dirname, "../research/markup-origin-h2-plan.ko.md");
const host = "127.0.0.1";
const common = {
  ":method": "GET",
  ":scheme": "http",
  ":authority": "prices.invalid",
  ":path":
    "/00000000-0000-4000-8000-000000000000/watch/e/notice-0123456789abcdef.json",
  accept: "*/*",
  "accept-encoding": "gzip",
  "cache-control": "no-cache",
};

function offer(visit) {
  const [unit, shipping] = visit === 24 ? presets.P : presets.H;
  return JSON.stringify({ sku: "LEAD-B", unit, shipping });
}

function transfer(visit, conditional, request) {
  const raw = offer(visit);
  const tag = 'W/"' + digest(raw) + '"';
  const same = conditional && request["if-none-match"] === tag;
  const payload = same ? null : gzipSync(raw);
  const headers = {
    ":status": same ? 304 : 200,
    "cache-control": "no-cache",
    "content-security-policy":
      "default-src 'none'; frame-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; base-uri 'none'",
    vary: "Accept-Encoding",
    date: new Date(Date.UTC(2027, 0, 1, 0, visit)).toUTCString(),
    ...(conditional ? { etag: tag } : {}),
    ...(payload
      ? {
          "content-type": "application/json; charset=utf-8",
          "content-encoding": "gzip",
          "content-length": String(payload.length),
        }
      : {}),
  };
  return { headers, payload };
}

// Both settings acks or both stream ends must have arrived before sampling.
function counters(client, peer) {
  const up = client.socket.bytesWritten;
  const down = client.socket.bytesRead;
  assert.equal(peer.socket.bytesRead, up);
  assert.equal(peer.socket.bytesWritten, down);
  return [up, down];
}

async function session(table, conditional, start, end, cache, stats) {
  const options =
    table === "default" ? {} : { settings: { headerTableSize: 0 } };
  const server = http2.createServer(options);
  let client, peer, sent, arrived, completed;
  let index = start;
  server.on("stream", (stream, request) => {
    assert(index <= end);
    arrived = Object.fromEntries(Object.entries(request));
    const { headers, payload } = transfer(index++, conditional, arrived);
    sent = headers;
    completed = once(stream, "close");
    stream.respond(headers, { endStream: !payload });
    if (payload) stream.end(payload);
  });
  try {
    server.listen(0, host);
    await once(server, "listening");
    const ready = new Promise((resolve) => {
      server.once("session", (remote) => {
        peer = remote;
        resolve(once(peer, "localSettings"));
      });
    });
    client = http2.connect(
      "http://" + host + ":" + server.address().port,
      options,
    );
    await Promise.all([ready, once(client, "localSettings")]);
    for (const side of [client, peer])
      assert.equal(
        side.remoteSettings.headerTableSize,
        table === "default" ? 4096 : 0,
      );
    let before = counters(client, peer);
    stats.setup.push(before);
    for (let i = start; i <= end; i++) {
      const headers = { ...common };
      if (conditional && cache.etag) headers["if-none-match"] = cache.etag;
      const stream = client.request(headers);
      const response = once(stream, "response");
      stream.end();
      const [result] = await response;
      const chunks = [];
      for await (const chunk of stream) chunks.push(chunk);
      await completed;
      const after = counters(client, peer);
      const delta = after.map((value, j) => value - before[j]);
      const data = Buffer.concat(chunks);
      assert.equal(index, i + 1);
      assert.deepEqual(arrived, headers);
      assert.deepEqual(Object.fromEntries(Object.entries(result)), sent);
      assert(delta[0] > 0 && delta[1] > data.length);
      stats.visits.push(delta);
      stats.gzip += data.length;
      before = after;
      if (conditional && i > 1 && i < 24) {
        assert.equal(result[":status"], 304);
        assert.equal(data.length, 0);
        assert.equal(result.etag, cache.etag);
        stats.notModified++;
      } else {
        assert.equal(result[":status"], 200);
        assert.equal(Number(result["content-length"]), data.length);
        cache.raw = gunzipSync(data).toString("utf8");
        if (conditional) {
          cache.etag = result.etag;
          assert.equal(cache.etag, 'W/"' + digest(cache.raw) + '"');
        }
      }
      assert.equal(cache.raw, offer(i));
    }
  } finally {
    client?.destroy();
    peer?.destroy();
    server.close();
  }
}

async function trial(table, connection, method) {
  const cache = {};
  const stats = { setup: [], visits: [], gzip: 0, notModified: 0 };
  for (const [start, end] of connection === "restart"
    ? [
        [1, 23],
        [24, 24],
      ]
    : [[1, 24]])
    await session(table, method === "source", start, end, cache, stats);
  const request = stats.visits.reduce((sum, r) => sum + r[0], 0);
  const response = stats.visits.reduce((sum, r) => sum + r[1], 0);
  const total = request + response;
  const connected = stats.setup.reduce(
    (sum, [up, down]) => sum + up + down,
    total,
  );
  return { ...stats, request, response, total, connected };
}

async function measure() {
  const plan_sha256 = digest(readFileSync(plan));
  const profiles = {};
  const matrix = [];
  for (const table of ["default", "zero"]) {
    profiles[table] = {};
    for (const connection of ["continuous", "restart"]) {
      const pair = (profiles[table][connection] = {});
      for (const method of ["direct", "source"])
        matrix.push({ table, connection, method, pair });
    }
  }
  for (const { table, connection, method, pair } of matrix)
    pair[method] = await trial(table, connection, method);
  for (const { table, connection, method, pair } of matrix.reverse())
    assert.deepEqual(await trial(table, connection, method), pair[method]);
  const { node, nghttp2, zlib } = process.versions;
  assert.equal(digest(readFileSync(plan)), plan_sha256);
  return { plan_sha256, node, nghttp2, zlib, runs: 2, profiles };
}

if (require.main === module) {
  assert.equal(process.argv.length, 2);
  measure()
    .then((data) => console.log(JSON.stringify(data)))
    .catch((error) => {
      console.error(error);
      process.exitCode = 1;
    });
}
module.exports = { measure, transfer };
