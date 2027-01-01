"use strict";
// One fixed loopback listener. Each seller gets its own h2c session and authority.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const http2 = require("node:http2");
const { setImmediate } = require("node:timers/promises");
const { gzipSync, gunzipSync } = require("node:zlib");

const host = "127.0.0.1";
const shared = "listing.invalid";
const authority = (seller) =>
  "shop" + String(seller).padStart(3, "0") + ".invalid";
const date = (tick) => new Date((1800000000 + tick * 60) * 1000).toUTCString();
const tag = (bytes) =>
  '"' +
  createHash("sha256").update(bytes).digest("base64url").slice(0, 16) +
  '"';

function page(content) {
  const bytes = gzipSync(JSON.stringify({ currency: "KRW", ...content }), {
    level: 6,
  });
  return { bytes, etag: tag(bytes) };
}

function delta(tick, rows, patch) {
  const full = page({ tick, rows });
  if (tick === 0) return full;
  const diff = page({ tick, base: tick - 1, patch });
  return diff.bytes.length <= full.bytes.length ? diff : full;
}

function prepare(path) {
  // Subscribers to a given bulletin see identical bytes regardless of their watches.
  return path.map((shops, tick) => {
    const pages = new Map();
    const labels = [],
      prices = [],
      changed = [],
      updated = [];
    shops.forEach((items, seller) => {
      const name = authority(seller);
      const price = page({ seller, items });
      pages.set(name + "/prices", price);
      pages.set(name + "/item/0", page({ seller, item: 0, price: items[0] }));
      prices.push([seller, items]);
      labels.push([seller, price.etag.slice(1, -1)]);
      if (!tick) return;
      const before = path[tick - 1][seller];
      if (items.some((value, sku) => value !== before[sku])) {
        updated.push(labels.at(-1));
        items.forEach((value, sku) => {
          if (value !== before[sku]) changed.push([seller, sku, value]);
        });
      }
    });
    pages.set(shared + "/directory", page({ rows: labels }));
    pages.set(shared + "/prices", page({ rows: prices }));
    pages.set(shared + "/updates/" + tick, delta(tick, labels, updated));
    pages.set(shared + "/changes/" + tick, delta(tick, prices, changed));
    return pages;
  });
}

function respond(stream, headers, pages, tick) {
  const doc = pages.get(headers[":authority"] + headers[":path"]);
  if (
    !doc ||
    headers[":method"] !== "GET" ||
    headers["accept-encoding"] !== "gzip" ||
    "authorization" in headers ||
    "cookie" in headers
  ) {
    stream.respond({ ":status": 403 });
    stream.end();
    return;
  }
  const match = headers["if-none-match"] === doc.etag;
  stream.respond({
    ":status": match ? 304 : 200,
    date: date(tick),
    "cache-control": "public, no-cache",
    vary: "accept-encoding",
    etag: doc.etag,
    ...(match
      ? {}
      : { "content-encoding": "gzip", "content-type": "application/json" }),
  });
  stream.end(match ? undefined : doc.bytes);
}

async function counters({ client, remote }) {
  for (let i = 0; i < 100; i++) {
    await setImmediate();
    const up = client.socket.bytesWritten;
    const down = client.socket.bytesRead;
    if (remote.socket.bytesRead === up && remote.socket.bytesWritten === down) {
      return { up, down };
    }
  }
  throw Error("Socket counters did not settle");
}

// Request handling is serialized. Read both session endpoints before closing them.
async function open(server, stats) {
  const peer = once(server, "session");
  const client = http2.connect("http://" + host + ":" + server.address().port);
  const installed = once(client, "localSettings");
  const [remote] = await peer;
  await Promise.all([installed, once(remote, "localSettings")]);
  const conn = { client, remote };
  const { up, down } = await counters(conn);
  stats.setup_bytes += up + down;
  stats.sessions++;
  return conn;
}

async function read(conn, name, path, tick, cached, stats) {
  const req = conn.client.request({
    ":authority": name,
    ":method": "GET",
    ":path": path,
    "accept-encoding": "gzip",
    ...(cached ? { "if-none-match": cached.etag } : {}),
  });
  const arrived = once(req, "response");
  req.end();
  const [headers] = await arrived;
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const bytes = Buffer.concat(chunks);
  assert.equal(headers.date, date(tick));
  assert.equal(headers["cache-control"], "public, no-cache");
  assert.equal(headers.vary, "accept-encoding");
  assert.equal(headers["set-cookie"], undefined);
  stats.requests++;
  if (name === shared) stats.shared_requests++;
  else stats.seller_requests++;
  const etag = headers.etag;
  if (headers[":status"] === 304) {
    assert.equal(etag, cached.etag);
    assert.equal(bytes.length, 0);
    stats.status304++;
    return cached;
  }
  assert.equal(headers[":status"], 200);
  assert.equal(headers["content-encoding"], "gzip");
  assert.equal(headers["content-type"], "application/json");
  assert.equal(etag, tag(bytes));
  assert.notEqual(etag, cached?.etag);
  const doc = JSON.parse(gunzipSync(bytes));
  assert.equal(doc.currency, "KRW");
  stats.body_bytes += bytes.length;
  stats.status200++;
  return { etag, doc };
}

function apply(doc, mode, state) {
  const isPatchRoute = mode === "updates" || mode === "changes";
  if (isPatchRoute) assert.equal(doc.tick, state.tick + 1);
  if (doc.rows) {
    state.table = new Map(doc.rows);
  } else {
    assert(isPatchRoute && doc.base === state.tick);
    for (const [id, index, price] of doc.patch) {
      assert(state.table.has(id));
      if (mode === "updates") state.table.set(id, index);
      else state.table.get(id)[index] = price;
    }
  }
  state.tick++;
}

async function trial(path, pages, watch, reconnect, mode) {
  const stats = {
    sessions: 0,
    setup_bytes: 0,
    sent_bytes: 0,
    received_bytes: 0,
    seller_bytes: 0,
    shared_bytes: 0,
    body_bytes: 0,
    requests: 0,
    seller_requests: 0,
    shared_requests: 0,
    status200: 0,
    status304: 0,
    prices_checked: 0,
  };
  const trace = createHash("sha256");
  const cache = new Map(),
    sessions = new Map();
  const state = { tick: -1 };
  const aggregate = mode === "prices" || mode === "changes";
  const directory = mode === "directory" || mode === "updates";
  const patch = mode === "updates" || mode === "changes";
  const server = http2.createServer();
  let tick;
  server.on("stream", (stream, headers) =>
    respond(stream, headers, pages[tick], tick),
  );
  async function get(name, route, cached) {
    if (!sessions.has(name)) sessions.set(name, await open(server, stats));
    return read(sessions.get(name), name, route, tick, cached, stats);
  }
  function closeAll() {
    for (const { client, remote } of sessions.values()) {
      client.destroy();
      remote.destroy();
    }
    sessions.clear();
  }
  try {
    server.listen(0, host);
    await once(server, "listening");
    for (tick = 0; tick < path.length; tick++) {
      const shops = path[tick];
      if (directory || aggregate) {
        const route = "/" + mode + (patch ? "/" + tick : "");
        const result = await get(
          shared,
          route,
          patch ? null : cache.get(shared),
        );
        apply(result.doc, mode, state);
        if (!patch) cache.set(shared, result);
        assert.equal(state.table.size, shops.length);
        if (aggregate) {
          for (const [id, items] of state.table)
            assert.deepEqual(items, shops[id]);
        }
      }
      for (const seller of watch) {
        let price;
        if (aggregate) {
          price = state.table.get(seller)[0];
        } else {
          const name = authority(seller);
          let stored = cache.get(name);
          const label = directory ? '"' + state.table.get(seller) + '"' : null;
          if (!directory || stored?.etag !== label) {
            stored = await get(
              name,
              mode === "item" ? "/item/0" : "/prices",
              stored,
            );
            cache.set(name, stored);
          }
          assert.equal(stored.doc.seller, seller);
          if (directory) assert.equal(stored.etag, label);
          if (mode === "item") {
            assert.equal(stored.doc.item, 0);
            price = stored.doc.price;
          } else {
            assert.deepEqual(stored.doc.items, shops[seller]);
            price = stored.doc.items[0];
          }
        }
        assert.equal(price, shops[seller][0]);
        trace.update(tick + "/" + seller + "/" + price + "\n");
        stats.prices_checked++;
      }
      const close = (tick + 1) % reconnect === 0 || tick + 1 === path.length;
      if (!tick || close) {
        for (const [name, conn] of sessions) {
          const { up, down } = await counters(conn);
          if (!tick) stats.cold_bytes = (stats.cold_bytes || 0) + up + down;
          if (close) {
            stats.sent_bytes += up;
            stats.received_bytes += down;
            stats[name === shared ? "shared_bytes" : "seller_bytes"] +=
              up + down;
          }
        }
        if (close) closeAll();
      }
    }
    stats.total_bytes = stats.sent_bytes + stats.received_bytes;
    stats.price_trace_sha256 = trace.digest("hex");
    return stats;
  } finally {
    closeAll();
    server.close();
  }
}

async function main() {
  const { cases, reconnect, modes } = JSON.parse(readFileSync(0, "utf8"));
  const profiles = {};
  for (const { name, path, watches } of cases) {
    const pages = prepare(path);
    for (const watch of watches) {
      for (const interval of reconnect) {
        for (const mode of modes) {
          const key = [name, watch.length, interval, mode].join(".");
          profiles[key] = await trial(path, pages, watch, interval, mode);
        }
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
