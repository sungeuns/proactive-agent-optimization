"use strict";
const http2 = require("node:http2");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const path = require("node:path");
const crypto = require("node:crypto");
const codec = require("../tools/offerwatch_renew_dropwave_codec.cjs");
const api = require("../tools/offerwatch_renew_dropwave.cjs");
const root = path.resolve(__dirname, "..");
const hash = (raw) => crypto.createHash("sha256").update(raw).digest("hex");
const sources = () =>
  Object.fromEntries(
    [
      "research/catch-renew-dropwave-wire-plan.ko.md",
      "optional/catch_renew_dropwave_wire.cjs",
      "tools/offerwatch_renew_dropwave_codec.cjs",
      "tools/offerwatch_renew_dropwave.cjs",
      "results/measured/catch-renew-dropwave-stream.json",
    ].map((f) => [f, hash(fs.readFileSync(path.join(root, f)))]),
  );
const runs = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-dropwave-stream.json"),
  ),
).runs;
const line = (v) => JSON.stringify(v) + "\n";
function values(x, r, shape) {
  const q = (i) => {
    if (!i) return null;
    const { terms, rev, id, amount, end } = x.quotes[i - 1];
    return { terms, rev, id, amount, end };
  };
  const row = {
    terms: api.terms,
    rev: x.rev,
    html: x.saved.html,
    open: x.open,
    until: x.until,
  };
  if (x.mode === "attach") row.quote = q(1);
  const parts = [line(codec.offer(shape, row))];
  if (r.pushAt !== null) parts.push(line(codec.receipt(shape, row, q(1))));
  const reply =
    r.asked === null ? null : line(codec.receipt(shape, row, q(r.quote)));
  const body = Buffer.byteLength(parts.join("") + (reply || ""));
  function check(data, answer) {
    const [offer, second] = data
      .trimEnd()
      .split("\n")
      .map((v) => JSON.parse(v));
    const actual = codec.decode(shape, offer);
    assert.deepEqual(actual, row);
    const push = second ? codec.expand(shape, actual, second) : null;
    assert.deepEqual(push, r.pushAt === null ? null : q(1));
    const result = answer
      ? codec.expand(shape, actual, JSON.parse(answer))
      : r.quote
        ? actual.quote || push
        : null;
    assert.deepEqual(result ?? null, q(r.quote));
    assert.equal(api.check(actual, r.cap, result, r.done), r.status);
  }
  check(parts.join(""), reply);
  return { parts, reply, check, body };
}
function init(shape, x) {
  return {
    shape,
    mode: x.mode,
    rev: x.rev,
    count: 0,
    body: 0,
    tx: 0,
    rx: 0,
    hits: 0,
    requests: 0,
  };
}
async function replay(x, shape, live) {
  const stats = init(shape, x);
  const packets = x.readers.map((r) => values(x, r, shape));
  for (const [i, r] of x.readers.entries()) {
    stats.body += packets[i].body;
    stats.count++;
    stats.hits += Number(r.status === "ok");
    stats.requests += Number(r.asked !== null);
  }
  if (!live) return stats;
  const server = http2.createServer();
  const sessions = new Map();
  server.on("stream", (stream, h) => {
    const packet = sessions.get(stream.session.socket.remotePort);
    assert(packet);
    stream.respond({
      ":status": 200,
      "content-type": "application/x-ndjson",
      "cache-control": "no-store",
    });
    if (h[":path"] === "/next") {
      if (packet.parts.length === 1) stream.end(packet.parts[0]);
      else stream.write(packet.parts[0], () => stream.end(packet.parts[1]));
    } else {
      assert.equal(h[":path"], "/guest/" + x.rev);
      assert(packet.reply);
      stream.end(packet.reply);
    }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const addr = "http://127.0.0.1:" + server.address().port;
  async function client(packet) {
    const s = http2.connect(addr);
    try {
      await new Promise((ok, no) => s.once("connect", ok).once("error", no));
      sessions.set(s.socket.localPort, packet);
      async function get(url) {
        const result = s.request({ ":path": url });
        result.setEncoding("utf8");
        let txt = "";
        for await (const chunk of result) txt += chunk;
        return txt;
      }
      const data = await get("/next");
      const answer = packet.reply ? await get("/guest/" + x.rev) : null;
      assert.equal(data, packet.parts.join(""));
      assert.equal(answer, packet.reply);
      packet.check(data, answer);
      stats.tx += s.socket.bytesWritten;
      stats.rx += s.socket.bytesRead;
    } finally {
      s.destroy();
    }
  }
  try {
    await Promise.all(packets.map(client));
    assert.equal(sessions.size, 100);
  } finally {
    await new Promise((ok) => server.close(ok));
  }
  return stats;
}
async function main() {
  const live = process.argv[2] === "--live";
  assert(process.argv.length === (live ? 3 : 2));
  const source = sources();
  const p = path.join(root, "results/measured/catch-renew-dropwave-wire.json");
  const data = live
    ? { source, node: process.version, rows: [] }
    : JSON.parse(fs.readFileSync(p));
  assert.deepEqual(data.source, source);
  const summary = {};
  let i = 0;
  for (const x of runs) {
    for (const shape of codec.shapes) {
      const s = await replay(x, shape, live);
      if (live) data.rows.push(s);
      const z = data.rows[i++];
      assert.deepEqual({ ...z, tx: 0, rx: 0 }, { ...s, tx: 0, rx: 0 });
      assert(
        Number.isSafeInteger(z.rx) &&
          Number.isSafeInteger(z.tx) &&
          z.rx > z.body &&
          z.tx > 0,
      );
      const a = (summary[s.mode + " " + shape] ??= { body: 0, total: 0 });
      a.body += z.body;
      a.total += z.tx + z.rx;
    }
  }
  assert.equal(i, data.rows.length);
  assert.deepEqual(sources(), source);
  console.log(summary);
  if (live) {
    const raw = line(data);
    fs.writeFileSync(
      path.join(root, "artifacts/ow-dropwave/wire-" + hash(raw) + ".json"),
      raw,
      { flag: "wx" },
    );
    console.log(hash(raw));
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
