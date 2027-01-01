"use strict";
// Generated public snapshots from optional.h2_prices only. No network arguments.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const http2 = require("node:http2");
const { setImmediate } = require("node:timers/promises");
const { gzipSync, gunzipSync } = require("node:zlib");

const host = "127.0.0.1";
const authority = "prices.invalid"; // Fixed header length. Connect only to host above.
const cacheControl = "public, no-cache";

function representation(snapshot, start, width) {
  const { currency, market, items } = snapshot;
  const body = { currency, market, items: items.slice(start, start + width) };
  const bytes = gzipSync(JSON.stringify(body), { level: 6 });
  const hash = createHash("sha256").update(bytes).digest("base64url");
  return { bytes, etag: '"' + hash.slice(0, 16) + '"' };
}

function respond(stream, headers, pages, snapshot) {
  const page = pages.get(headers[":path"]);
  if (
    !page ||
    headers[":method"] !== "GET" ||
    headers[":authority"] !== authority ||
    headers["accept-encoding"] !== "gzip" ||
    "authorization" in headers ||
    "cookie" in headers
  ) {
    stream.respond({ ":status": 403 });
    stream.end();
    return;
  }
  const match = headers["if-none-match"] === page.etag;
  stream.respond({
    ":status": match ? 304 : 200,
    date: new Date(snapshot.observed * 1000).toUTCString(),
    "cache-control": cacheControl,
    vary: "accept-encoding",
    "x-observed": String(snapshot.observed),
    etag: page.etag,
    ...(match
      ? {}
      : { "content-type": "application/json", "content-encoding": "gzip" }),
  });
  stream.end(match ? undefined : page.bytes);
}

async function readPage(session, path, cached, stats, snapshot) {
  const request = session.request({
    ":path": path,
    ":authority": authority,
    ":method": "GET",
    "accept-encoding": "gzip",
    ...(cached ? { "if-none-match": cached.etag } : {}),
  });
  const response = once(request, "response");
  request.end();
  const [headers] = await response;
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  const bytes = Buffer.concat(chunks);
  assert.equal(headers["x-observed"], String(snapshot.observed));
  assert.equal(Date.parse(headers.date), snapshot.observed * 1000);
  assert.equal(headers["cache-control"], cacheControl);
  assert.equal(headers.vary, "accept-encoding");
  assert.equal(headers["set-cookie"], undefined);
  const etag = headers.etag;
  assert.match(etag, /^"[a-zA-Z0-9_-]{16}"$/);
  stats.requests++;
  if (headers[":status"] === 304) {
    assert.equal(etag, cached.etag);
    assert.equal(bytes.length, 0);
    stats.status304++;
    return cached;
  }
  assert.equal(headers[":status"], 200);
  assert.notEqual(etag, cached?.etag);
  assert.equal(headers["content-encoding"], "gzip");
  assert.equal(headers["content-type"], "application/json");
  const doc = JSON.parse(gunzipSync(bytes));
  assert.equal(doc.currency, "KRW");
  assert.equal(doc.market, "kr-public");
  stats.status200++;
  stats.body_bytes += bytes.length;
  stats.rows_sent += doc.items.length;
  return { etag, doc };
}

async function counters(client, remote) {
  // Include SETTINGS, preface, headers, stream framing and flow control.
  // Cross-check the peer before sampling. Exclude session teardown.
  for (let i = 0; i < 100; i++) {
    await setImmediate();
    const up = client.socket.bytesWritten;
    const down = client.socket.bytesRead;
    if (remote.socket.bytesRead === up && remote.socket.bytesWritten === down) {
      return { sent_bytes: up, received_bytes: down, total_bytes: up + down };
    }
  }
  throw Error("Socket counters did not settle");
}

async function trial(snapshots, watch, width) {
  const starts = [...new Set(watch.map((i) => i - (i % width)))].sort(
    (a, b) => a - b,
  );
  const stats = {
    requests: 0,
    status200: 0,
    status304: 0,
    rows_sent: 0,
    prices_checked: 0,
    body_bytes: 0,
  };
  const cache = new Map();
  const pages = new Map();
  let snapshot, remote, client;
  const server = http2.createServer();
  server.on("stream", (stream, headers) =>
    respond(stream, headers, pages, snapshot),
  );
  try {
    server.listen(0, host);
    await once(server, "listening");
    const ready = new Promise((resolve) =>
      server.once("session", (s) => {
        remote = s;
        s.once("localSettings", resolve);
      }),
    );
    client = http2.connect("http://" + host + ":" + server.address().port);
    await Promise.all([ready, once(client, "localSettings")]);
    stats.setup_bytes = (await counters(client, remote)).total_bytes;
    for (const [tick, doc] of snapshots.entries()) {
      snapshot = doc;
      const restored = new Map();
      for (const start of starts) {
        const path = "/kr-public/KRW/" + width + "/" + start;
        pages.set(path, representation(snapshot, start, width));
        const page = await readPage(client, path, cache.get(path), stats, doc);
        cache.set(path, page);
        assert.deepEqual(page.doc.items, doc.items.slice(start, start + width));
        for (const [id, , price] of page.doc.items) restored.set(id, price);
      }
      for (const index of watch) {
        const [id, , price] = doc.items[index];
        assert.equal(restored.get(id), price);
        stats.prices_checked++;
      }
      if (!tick)
        stats.cold_bytes = (await counters(client, remote)).total_bytes;
    }
    return { ...stats, ...(await counters(client, remote)) };
  } finally {
    client?.destroy();
    remote?.destroy();
    server.close();
  }
}

async function main() {
  const { histories, portfolios, widths } = JSON.parse(readFileSync(0, "utf8"));
  const profiles = {};
  for (const [rate, history] of Object.entries(histories)) {
    for (const [name, watch] of Object.entries(portfolios)) {
      for (const width of widths) {
        profiles[name + ".c" + rate + ".w" + width] = await trial(
          history,
          watch,
          width,
        );
      }
    }
  }
  const { node, nghttp2, zlib } = process.versions;
  console.log(JSON.stringify({ node, nghttp2, zlib, profiles }));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
