"use strict";
// One time-bounded experiment on loopback. Never exposed as a merchant service.
const h2 = require("node:http2");
const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const api = require("./offerwatch_renew_dropwave.cjs");
const now = Date.now;
const line = (v) => JSON.stringify(v) + "\n";
const publicQuote = (q) =>
  q && { terms: q.terms, rev: q.rev, id: q.id, amount: q.amount, end: q.end };
function serve(server, rev, state) {
  const sockets = new Map(),
    listeners = [];
  const waiting = Promise.withResolvers();
  server.on("stream", (out, h) => {
    assert.equal(h[":method"], "GET");
    out.respond({
      ":status": 200,
      "content-type": "application/x-ndjson",
      "cache-control": "no-store",
    });
    const session = out.session;
    if (h[":path"] === "/next") {
      assert(!sockets.has(session));
      sockets.set(session, listeners.length);
      listeners.push(out);
      if (listeners.length === 100) waiting.resolve();
      return;
    }
    assert.equal(h[":path"], "/guest/" + rev);
    assert(sockets.has(session));
    const receipt = { connection: sockets.get(session), at: now() };
    state.charges.push(receipt);
    state.pool.request().then((q) => {
      receipt.quote = q?.id ?? null;
      receipt.atReply = now();
      out.end(line(publicQuote(q)));
    });
  });
  return { sockets, listeners, waiting: waiting.promise };
}
async function read(addr, conf, id, peers) {
  const session = h2.connect(addr);
  peers.push(session);
  session.setTimeout(15000, () =>
    session.destroy(Error("local test timed out")),
  );
  await new Promise((ok, no) => session.once("connect", ok).once("error", no));
  const port = session.socket.localPort;
  const cap = 95000 + (id % 25) * 1000;
  const wait = Math.floor(
    (((id * 37 + conf.case * 11) % 100) * (conf.case === 8 ? 1300 : 300)) / 99,
  );
  const first = Promise.withResolvers();
  let pushed = null,
    pushAt = null;
  async function receive() {
    const stream = session.request({ ":path": "/next" });
    stream.setEncoding("utf8");
    let buf = "",
      n = 0;
    for await (const chunk of stream) {
      buf += chunk;
      assert(buf.length < 4096);
      while (buf.includes("\n")) {
        const i = buf.indexOf("\n"),
          row = JSON.parse(buf.slice(0, i));
        buf = buf.slice(i + 1);
        if (++n === 1) first.resolve({ msg: row, received: now() });
        else {
          assert.equal(n, 2);
          assert.equal(conf.mode, "wave");
          pushed = row;
          pushAt = now();
        }
      }
    }
    assert.equal(buf, "");
    assert(n >= 1);
  }
  const listening = receive();
  const { msg, received } = await first.promise;
  const r = { id, cap, wait, received, asked: null, quote: null };
  const amount = api.valid(msg);
  assert.equal(msg.rev, conf.rev);
  await sleep(wait);
  r.woke = now();
  let q = msg.quote || pushed;
  if (
    amount <= cap &&
    r.woke < msg.until &&
    (!q || api.check(msg, cap, q, r.woke) === "expired")
  ) {
    r.asked = now();
    const stream = session.request({ ":path": "/guest/" + msg.rev });
    let text = "";
    stream.setEncoding("utf8");
    for await (const chunk of stream) text += chunk;
    q = JSON.parse(text);
  }
  r.done = now();
  r.status = api.check(msg, cap, q, r.done);
  if (q && amount <= cap) r.quote = q.id;
  await listening;
  r.pushAt = pushAt;
  r.finished = now();
  r.rx = session.socket.bytesRead;
  r.tx = session.socket.bytesWritten;
  return { r, port };
}
async function round(conf, shop) {
  const { rev, price, duration, mode } = conf;
  assert(["keep1000", "attach", "wave"].includes(mode));
  const server = h2.createServer(),
    peers = [];
  const state = { charges: [] },
    quotes = [];
  const { sockets, listeners, waiting } = serve(server, rev, state);
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const addr = "http://127.0.0.1:" + server.address().port;
  try {
    const pending = Array.from({ length: 100 }, (_, id) =>
      read(addr, conf, id, peers),
    );
    await waiting;
    const saved = await shop("save", price);
    const open = now(),
      until = open + duration;
    const row = { terms: api.terms, rev, html: saved.html, open, until };
    let issued = null;
    state.pool = api.broker(row, "keep1000", async (id, asked) => {
      const q = { terms: api.terms, rev, id, asked, ...(await shop("quote")) };
      quotes.push(q);
      if (mode === "wave" && id === 1 && now() < until) {
        issued = now();
        for (const stream of listeners) stream.end(line(publicQuote(q)));
      }
      return q;
    });
    const finish = (async () => {
      while (now() < until) await sleep(until - now());
      if (mode === "wave" && issued === null)
        for (const stream of listeners) stream.end();
      return shop("save", 120000);
    })();
    if (mode === "attach") row.quote = publicQuote(await state.pool.request());
    const sent = now();
    for (const stream of listeners) {
      if (mode === "wave") stream.write(line(row));
      else stream.end(line(row));
    }
    const result = await Promise.all(pending);
    const ports = new Map(
      [...sockets].map(([s, c]) => [s.socket.remotePort, c]),
    );
    const readers = result.map(({ r, port }) => {
      r.connection = ports.get(port);
      assert(Number.isInteger(r.connection));
      return r;
    });
    state.pool.stop();
    const closed = await finish;
    assert.equal(sockets.size, 100);
    return {
      ...conf,
      saved,
      open,
      until,
      sent,
      issued,
      readers,
      charges: state.charges,
      quotes,
      closed,
      connections: sockets.size,
    };
  } finally {
    for (const s of peers) s.destroy();
    await new Promise((ok) => server.close(ok));
  }
}
module.exports = { round };
