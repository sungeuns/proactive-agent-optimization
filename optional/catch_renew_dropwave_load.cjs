"use strict";
const http = require("node:http");
const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const api = require("../tools/offerwatch_renew_dropwave.cjs");
const input = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const take = async () => JSON.parse((await input.next()).value);
const tell = (v) => process.stdout.write(JSON.stringify(v) + "\n");
const now = Date.now;
let serial = Promise.resolve();
function shop(op, amount) {
  const result = serial.then(async () => {
    tell({ op, amount });
    return take();
  });
  serial = result;
  return result;
}
async function round(conf) {
  const { rev, price, duration, mode } = conf;
  let ready;
  const waiting = new Promise((ok) => (ready = ok));
  const long = [],
    charges = [],
    quotes = [],
    book = new Map(),
    socks = new Set();
  let pool;
  const send = (res, x) => {
    const body = JSON.stringify(x);
    res.writeHead(200, {
      "content-type": "application/json",
      "cache-control": "no-store",
      "content-length": Buffer.byteLength(body),
    });
    res.end(body);
  };
  const server = http.createServer((req, res) => {
    assert.equal(req.headers.host, `127.0.0.1:${port}`);
    assert.equal(req.method, "GET");
    const socket = req.socket;
    socks.add(socket);
    if (req.url === "/next") {
      assert(!book.has(socket));
      book.set(socket, long.length);
      long.push(res);
      if (long.length === 100) ready();
      return;
    }
    assert(book.has(socket));
    assert.equal(req.url, "/guest/" + rev);
    const entry = { connection: book.get(socket), at: now() };
    charges.push(entry);
    pool.request().then((q) => {
      entry.quote = q?.id ?? null;
      entry.atReply = now();
      send(res, q);
    });
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const port = server.address().port;
  const read = async (id) => {
    const cap = 95000 + (id % 25) * 1000;
    const wait = Math.floor(
      (((id * 37 + conf.case * 11) % 100) * (conf.case === 8 ? 1300 : 300)) /
        99,
    );
    const agent = new http.Agent({ keepAlive: true, maxSockets: 1 });
    let socket;
    async function load(path) {
      const req = http.get({
        host: "127.0.0.1",
        port,
        path,
        agent,
        timeout: 15000,
      });
      req.on("timeout", () => req.destroy(new Error("local test timeout")));
      const res = await new Promise((ok, no) =>
        req.once("response", ok).once("error", no),
      );
      assert.equal(res.statusCode, 200);
      if (!socket) socket = res.socket;
      assert.equal(res.socket, socket);
      const parts = [];
      for await (const chunk of res) parts.push(chunk);
      return JSON.parse(Buffer.concat(parts));
    }
    try {
      const msg = await load("/next");
      const received = now();
      const r = { id, cap, wait, received, asked: null, quote: null };
      const amount = api.valid(msg);
      assert.equal(msg.rev, rev);
      await sleep(wait);
      r.woke = now();
      let q = msg.quote;
      if (
        amount <= cap &&
        r.woke < msg.until &&
        (!q || api.check(msg, cap, q, r.woke) === "expired")
      ) {
        r.asked = now();
        q = await load("/guest/" + msg.rev);
      }
      r.done = now();
      r.status = api.check(msg, cap, q, r.done);
      if (q && amount <= cap) r.quote = q.id;
      r.connection = book.get(firstSocket(socket));
      assert(Number.isInteger(r.connection));
      r.rx = socket.bytesRead;
      r.tx = socket.bytesWritten;
      return r;
    } finally {
      agent.destroy();
    }
  };
  function firstSocket(client) {
    for (const socket of book.keys())
      if (socket.remotePort === client.localPort) return socket;
    throw Error("No local stream");
  }
  try {
    const pending = Array.from({ length: 100 }, (_, i) => read(i));
    await waiting;
    const saved = await shop("save", price);
    const open = now(),
      until = open + duration;
    const row = { terms: api.terms, rev, html: saved.html, open, until };
    pool = api.broker(row, mode, async (id, asked) => {
      const q = { terms: api.terms, rev, id, asked, ...(await shop("quote")) };
      quotes.push(q);
      return q;
    });
    const finish = (async () => {
      while (now() < until) await sleep(until - now());
      return shop("save", 120000);
    })();
    if (mode === "attach") row.quote = await pool.request();
    const sent = now();
    for (const res of long) send(res, row);
    const readers = await Promise.all(pending);
    pool.stop();
    const closed = await finish;
    assert.equal(socks.size, 100);
    return {
      ...conf,
      saved,
      open,
      until,
      sent,
      readers,
      charges,
      quotes,
      closed,
      connections: socks.size,
    };
  } finally {
    server.closeAllConnections();
    await new Promise((ok) => server.close(ok));
  }
}
async function main() {
  const plan = await take();
  for (const conf of plan) {
    const run = await round(conf);
    tell({ op: "run", run });
  }
  tell({ op: "finish" });
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
