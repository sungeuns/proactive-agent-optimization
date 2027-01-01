"use strict";
// Loopback-only HTTP/2. Both endpoints use the same generated, frozen store clock.
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const http2 = require("node:http2");
const { setImmediate } = require("node:timers/promises");
const { gzipSync, gunzipSync } = require("node:zlib");

const host = "127.0.0.1",
  authority = "rules.invalid";
const grouped = (method) => method === "groups" || method === "blocks";
const methods =
  process.argv[2] === "large"
    ? ["runs", "blocks"]
    : process.argv[2] === "follow"
      ? ["column", "runs", "groups", "blocks"]
      : ["flat", "table", "split", "affected", "column", "groups"];
const gzip = (x) => gzipSync(JSON.stringify(x), { level: 6 });
const stamp = (t) => new Date((1800000000 + t * 60) * 1000).toUTCString();
const empty = Buffer.alloc(0);

function* snapshots(trace) {
  // Fixed identities for the duration of the trial. Replacing a SKU requires a reset.
  let { items, rules } = trace;
  for (let tick = 0; tick <= trace.ticks.length; tick++) {
    if (tick) {
      const event = trace.ticks[tick - 1];
      items = items.slice();
      rules = rules.slice();
      for (const [i, price, g] of event.items)
        items[i] = [items[i][0], price, g];
      for (const [g, state] of event.rules) rules[g] = state;
      if (!event.observe) continue;
    }
    const effective = items.map(([, , g]) => (g === null ? null : rules[g]));
    const flat = items.map((item, i) => [...item, effective[i]]);
    yield { tick, items, rules, effective, flat };
  }
}

// Per-position patches include no SKU strings after enrollment. A packed
// vector can be cheaper than the list of edits even under gzip.
function changed(old, next, skip = 0) {
  assert.equal(old.length, next.length);
  const out = [];
  next.forEach((row, i) => {
    if (row !== old[i] && JSON.stringify(old[i]) !== JSON.stringify(row))
      out.push([i, ...(skip ? row.slice(skip) : [row])]);
  });
  return out;
}
function patch(prev, doc, method) {
  if (method === "affected") return gzip(changed(prev.flat, doc.flat, 1));
  const k = grouped(method) ? "rules" : "effective";
  const items = changed(prev.items, doc.items, 1);
  const slots = gzip([items, 0, changed(prev[k], doc[k])]);
  const vector = gzip([items, 1, doc[k]]);
  let sent = vector.length < slots.length ? vector : slots;
  if (method === "runs" || method === "blocks") {
    const choose = (packet) => {
      const trial = gzip(packet);
      if (trial.length < sent.length) sent = trial;
    };
    const runs = [];
    const flip = Buffer.alloc(Math.ceil(doc[k].length / 8));
    let possible = true;
    doc[k].forEach((v, i) => {
      const old = prev[k][i];
      if (
        !v ||
        !old ||
        v[0] !== old[0] ||
        v[1] !== old[1] ||
        typeof v[2] !== "boolean" ||
        typeof old[2] !== "boolean"
      )
        possible = false;
      else if (v[2] !== old[2]) flip[i >> 3] |= 1 << (i % 8);
      if (
        v !== doc[k][i + 1] &&
        JSON.stringify(v) !== JSON.stringify(doc[k][i + 1])
      )
        runs.push([i + 1, v]);
    });
    if (runs.length === 1) choose([items, 3, runs[0][1]]);
    else choose([items, 2, runs]);
    if (possible) choose([items, 4, flip.toString("hex")]);
  }
  return sent;
}

function send(headers, method, prev, doc, validators) {
  assert.equal(headers[":authority"], authority);
  assert.equal(headers[":method"], "GET");
  assert.equal(headers["accept-encoding"], "gzip");
  const p = headers[":path"];
  const status = { date: stamp(doc.tick), "x-observed": String(doc.tick) };
  if (["flat", "table", "split"].includes(method)) {
    assert.ok(method === "split" ? p === "/p" || p === "/r" : p === "/z");
    const body = gzip(
      p === "/p"
        ? doc.items
        : p === "/r"
          ? doc.rules
          : method === "flat"
            ? doc.flat
            : [doc.items, doc.rules],
    );
    const prior = validators.get(p);
    const etag = prior?.body.equals(body) ? prior.etag : '"' + doc.tick + '"';
    validators.set(p, { etag, body });
    Object.assign(status, {
      "cache-control": "public, no-cache",
      vary: "accept-encoding",
      etag,
    });
    if (headers["if-none-match"] === etag) return [status, 304, empty];
    return [status, 200, body];
  }
  status["cache-control"] = "no-store";
  const base = Number(p.slice("/z?since=".length));
  assert.ok(p === "/z" || p.startsWith("/z?since="));
  // Publisher retains exactly one step, whether or not a reader polled.
  if (prev && p !== "/z" && base === doc.tick - 1 && prev.tick === base) {
    status["x-base"] = String(base);
    if (
      !changed(prev.items, doc.items, 1).length &&
      !changed(prev.rules, doc.rules).length
    )
      return [status, 204, empty];
    return [status, 200, patch(prev, doc, method)];
  }
  return [
    status,
    200,
    gzip(grouped(method) ? [doc.items, doc.rules] : doc.flat),
  ];
}

function expanded(items, rules) {
  return items.map((x) => {
    const g = x[2];
    if (g === null) return [...x, null];
    assert.ok(
      Number.isInteger(g) &&
        g >= 0 &&
        g < rules.length &&
        Array.isArray(rules[g]),
    );
    return [...x, rules[g]];
  });
}

function reconstruct(method, replies, prior, tick) {
  for (const r of replies)
    assert.equal(r.tick, tick, "split response has a different generation");
  const [{ body, base }] = replies;
  if (method === "split") return expanded(body, replies[1].body);
  if (method === "table") return expanded(...body);
  if (base === undefined) {
    if (grouped(method)) return expanded(...body);
    return body;
  }
  assert.equal(base, tick - 1);
  assert.equal(prior.tick, base);
  if (body === undefined) return prior.flat;
  if (method === "affected") {
    const flat = prior.flat.slice();
    for (const [i, price, g, rule] of body)
      flat[i] = [prior.flat[i][0], price, g, rule];
    return flat;
  }
  const [edits, vector, changes] = body;
  const items = prior.flat.map((x) => x.slice(0, 3));
  for (const [i, p, g] of edits) items[i] = [items[i][0], p, g];
  const byGroup = grouped(method);
  // Every group has at least one known member at all times in these trials.
  let terms = [];
  prior.flat.forEach(([, , g, v], i) => {
    if (!byGroup || g !== null) terms[byGroup ? g : i] = v;
  });
  const n = terms.length;
  if (vector === 0) {
    for (const [i, v] of changes) terms[i] = v;
  } else if (vector === 1) terms = changes;
  else if (vector === 2) {
    let previous = 0;
    for (const [end, v] of changes) {
      assert.ok(Number.isInteger(end) && end > previous && end <= n);
      terms.fill(v, previous, end);
      previous = end;
    }
    assert.equal(previous, n);
  } else if (vector === 3) terms.fill(changes);
  else {
    assert.equal(vector, 4);
    const flips = Buffer.from(changes, "hex");
    assert.equal(flips.length, Math.ceil(n / 8));
    assert.equal(flips.toString("hex"), changes);
    terms = terms.map(([min, fee, before], i) => [
      min,
      fee,
      flips[i >> 3] & (1 << (i % 8)) ? !before : before,
    ]);
  }
  assert.equal(terms.length, n);
  return byGroup
    ? expanded(items, terms)
    : items.map((x, i) => [...x, terms[i]]);
}

async function get(session, path, tick, cache, m) {
  const prior = cache.get(path);
  const req = session.request({
    ":method": "GET",
    ":path": path,
    ":authority": authority,
    "accept-encoding": "gzip",
    ...(prior ? { "if-none-match": prior.etag } : {}),
  });
  const rx = once(req, "response");
  req.end();
  const [h] = await rx;
  const chunks = [];
  for await (const piece of req) chunks.push(piece);
  const payload = Buffer.concat(chunks);
  assert.equal(h.date, stamp(tick));
  assert.equal(h["x-observed"], String(tick));
  const base = h["x-base"] === undefined ? undefined : Number(h["x-base"]);
  const code = h[":status"];
  m.requests++;
  if (code !== 200) {
    m.empty++;
    assert.equal(payload.length, 0);
    if (code === 304) {
      assert.equal(h.etag, prior.etag);
      return { tick, body: prior.body };
    }
    assert.equal(code, 204);
    assert.equal(base, tick - 1);
    return { tick, base };
  }
  assert.equal(h["content-encoding"], "gzip");
  assert.equal(h["content-type"], "application/json");
  const body = JSON.parse(gunzipSync(payload));
  m.body += payload.length;
  if (tick) m.warm_body += payload.length;
  if (base === undefined) m.full++;
  else m.patch++;
  if (h.etag) cache.set(path, { etag: h.etag, body });
  return { tick, base, body };
}

async function counts(client, server) {
  for (let i = 0; i < 1000; i++) {
    await setImmediate();
    const sent = client.socket.bytesWritten,
      received = client.socket.bytesRead;
    if (
      sent === server.socket.bytesRead &&
      received === server.socket.bytesWritten
    )
      return { sent, received, total: sent + received };
  }
  throw Error("Local sockets disagree");
}

async function trial(method, trace) {
  let remote, client, prev, doc, prior;
  const validators = new Map(),
    cache = new Map();
  const m = {
    requests: 0,
    reads: 0,
    products: 0,
    unknown: 0,
    empty: 0,
    full: 0,
    patch: 0,
    body: 0,
    warm_body: 0,
  };
  const server = http2.createServer();
  server.on("stream", (s, h) => {
    const [meta, status, body] = send(h, method, prev, doc, validators);
    s.respond({
      ":status": status,
      ...meta,
      ...(body.length
        ? { "content-type": "application/json", "content-encoding": "gzip" }
        : {}),
    });
    s.end(body.length ? body : undefined);
  });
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
    m.setup = (await counts(client, remote)).total;
    for (doc of snapshots(trace)) {
      const paths =
        method === "split"
          ? ["/p", "/r"]
          : prior && !["flat", "table"].includes(method)
            ? ["/z?since=" + prior.tick]
            : ["/z"];
      const replies = await Promise.all(
        paths.map((path) => get(client, path, doc.tick, cache, m)),
      );
      const flat = reconstruct(method, replies, prior, doc.tick);
      assert.deepEqual(flat, doc.flat);
      m.reads++;
      m.products += flat.length;
      m.unknown += flat.filter((x) => x[2] === null).length;
      prior = { tick: doc.tick, flat };
      prev = doc;
      if (!doc.tick) m.cold = (await counts(client, remote)).total;
    }
    const { sent, received, total } = await counts(client, remote);
    return { ...m, sent, received, warm: total - m.cold };
  } finally {
    client?.destroy();
    remote?.destroy();
    server.close();
  }
}

async function main() {
  const profiles = {};
  const { node, zlib, nghttp2 } = process.versions;
  for (const [name, trace] of Object.entries(
    JSON.parse(readFileSync(0, "utf8")),
  )) {
    const byMethod = {};
    for (const method of methods) byMethod[method] = await trial(method, trace);
    profiles[name] = { methods: byMethod };
  }
  console.log(JSON.stringify({ profiles, versions: { node, zlib, nghttp2 } }));
}
module.exports = { reconstruct, patch, expanded, snapshots };
if (require.main === module)
  main().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
