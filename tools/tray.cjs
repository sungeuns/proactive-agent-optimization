"use strict";
// In-process loopback experiment. Never expose the port to a remote network.
// Only the approved agent can mint a one-use local request. One invocation of
// read() must price each item independently in an empty domestic guest cart.
const http = require("node:http");
const { randomBytes } = require("node:crypto");
const { once } = require("node:events");
const { context, validateRows } = require("./frontier.js");
const { call } = require("./rejoin_agent.cjs");
const check = (x) => {
  if (!x) throw Error("단품 확인의 승인, 시각, 상품 순서와 금액을 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0;
const type = "application/json";
// In delivery mode the trusted adapter must attest to a real shipping
// field. The arithmetic difference alone cannot identify a shipping fee.
function valid(items, rows, shipping) {
  check(Array.isArray(rows) && rows.length === items.length);
  if (shipping) {
    validateRows(
      rows.map((row) => {
        check(Array.isArray(row) && row.length === 4);
        const [item, unit, total, fee] = row;
        check(
          unit === null
            ? fee === null
            : typeof fee === "string" &&
                /^(?:0|[1-9][0-9]{0,11})$/.test(fee) &&
                Number(total) === Number(unit) + Number(fee),
        );
        return [item, unit, total];
      }),
    );
  } else validateRows(rows);
  check(rows.length === items.length && rows.every(([sku], i) => sku === items[i]));
}
function names(items) {
  check(Array.isArray(items) && items.length > 0 && items.length <= 100);
  validateRows(items.map((x) => [x, null, null]));
}
async function body(res, limit) {
  const len = Number(res.headers["content-length"]);
  check(Number.isInteger(len) && len > 0 && len <= limit);
  let text = "";
  for await (const chunk of res) {
    text += chunk.toString("latin1");
    check(text.length <= len);
  }
  check(text.length === len && /^[ -~]+$/.test(text));
  return text;
}
function decode(raw, tasks, id, scope, sent, now, shipping) {
  const frame = JSON.parse(raw);
  check(Array.isArray(frame) && frame.length === 4 && JSON.stringify(frame) === raw);
  const [format, binding, observedAt, rows] = frame;
  check(
    format === (shipping ? "cart-fee-1" : "cart-1") &&
      binding === id &&
      tick(observedAt) &&
      sent <= observedAt &&
      observedAt <= now,
  );
  valid(
    tasks.map((t) => t.item),
    rows,
    shipping,
  );
  return rows.map(([item, price, total, fee], i) => {
    const t = tasks[i];
    if (price === null || now >= t.before) return null;
    return {
      ...scope,
      item,
      step: t.step,
      forTask: t,
      quantity: 1,
      available: true,
      price,
      total,
      extra: String(Number(total) - Number(price)),
      ...(shipping ? { shipping: fee } : {}),
      observedAt,
    };
  });
}

async function open({ scope, items, approved, read, shipping = false }) {
  check(typeof shipping === "boolean");
  const mode = shipping ? "cart-fee-1" : "cart-1";
  const market = context(scope);
  names(items);
  const allow = new Set(items);
  check(approved === true && typeof read === "function");
  const sockets = new WeakSet();
  const owner = new AbortController();
  const ledger = [];
  let host,
    port,
    permit,
    busy = false,
    closed = false;
  const server = http.createServer(async (req, res) => {
    // One ticket is valid only once, on this invocation, for exactly its body.
    try {
      check(
        !closed &&
          permit &&
          req.method === "POST" &&
          req.url === "/checks" &&
          req.headers.host === host &&
          req.headers["content-type"] === type &&
          !req.headers.cookie &&
          !req.headers.authorization &&
          !req.headers.origin &&
          !req.headers["transfer-encoding"] &&
          !req.headers["content-encoding"],
      );
      const text = await body(req, 8192);
      check(permit && text === permit.text);
      const { id, signal, at, before } = permit;
      permit = null;
      const [kind, ref, skus] = JSON.parse(text);
      names(skus);
      check(kind === mode && ref === id && skus.every((item) => allow.has(item)));
      const stop = new AbortController();
      res.once("close", () => stop.abort());
      const live = AbortSignal.any([signal, stop.signal]);
      const stamp = Date.now();
      check(stamp >= at && stamp < before);
      const rows = await call(
        (names, s) => {
          check(Date.now() < before);
          return read(names, s);
        },
        Object.freeze(skus),
        live,
      );
      valid(skus, rows, shipping);
      const reply = JSON.stringify([mode, id, stamp, rows]);
      check(reply.length <= 16384);
      res.writeHead(200, {
        "Content-Type": type,
        "Content-Length": reply.length,
        "Cache-Control": "private, no-store",
      });
      res.end(reply);
    } catch {
      if (!res.headersSent && !res.destroyed)
        res.writeHead(400, { "Content-Length": 0, Connection: "close" });
      res.end();
    }
  });
  server.headersTimeout = 5000;
  server.requestTimeout = 10000;
  server.keepAliveTimeout = 5000;
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  port = server.address().port;
  host = "127.0.0.1:" + port;
  const agent = new http.Agent({ keepAlive: true, maxSockets: 1 });
  async function quoteMany(tasks, abort) {
    check(
      !closed &&
        !busy &&
        abort instanceof AbortSignal &&
        Array.isArray(tasks) &&
        tasks.length > 0 &&
        tasks.length <= 100,
    );
    const { at, before, step } = tasks[0];
    const sent = Date.now();
    check(
      tick(at) &&
        tick(before) &&
        tick(step) &&
        step > 0 &&
        at <= sent &&
        sent < before &&
        before - sent <= 86400000,
    );
    const skus = tasks.map((t) => {
      check(
        Object.keys(market).every((k) => t[k] === market[k]) &&
          t.at === at &&
          t.before === before &&
          t.step === step &&
          allow.has(t.item),
      );
      return t.item;
    });
    names(skus);
    const id = randomBytes(16).toString("base64url");
    const text = JSON.stringify([mode, id, skus]);
    const expiry = AbortSignal.timeout(before - sent);
    const signal = AbortSignal.any([abort, owner.signal, expiry]);
    signal.throwIfAborted();
    permit = { text, id, signal, at, before };
    busy = true;
    let request, sock, tx, rx, reuse;
    // Count bytes on the client at cancellation, even when the caller has
    // already moved on. Never record a partially received cart as a reply.
    const interrupted = () =>
      ledger.push({
        count: tasks.length,
        cancelled: true,
        reuse: reuse ?? false,
        request: sock ? sock.bytesWritten - tx : 0,
        response: sock ? sock.bytesRead - rx : 0,
      });
    signal.addEventListener("abort", interrupted, { once: true });
    try {
      request = http.request({
        hostname: "127.0.0.1",
        port,
        signal,
        agent,
        method: "POST",
        path: "/checks",
        headers: { "Content-Type": type, "Content-Length": text.length },
      });
      request.once("socket", (s) => {
        sock = s;
        tx = s.bytesWritten;
        rx = s.bytesRead;
        reuse = sockets.has(s);
        sockets.add(s);
      });
      const result = once(request, "response");
      request.end(text);
      const [res] = await result;
      check(
        res.statusCode === 200 &&
          res.headers["content-type"] === type &&
          !res.headers["content-encoding"] &&
          !res.headers["set-cookie"],
      );
      const raw = await body(res, 16384);
      signal.throwIfAborted();
      const values = decode(raw, tasks, id, market, sent, Date.now(), shipping);
      ledger.push({
        count: tasks.length,
        reuse,
        request: sock.bytesWritten - tx,
        response: sock.bytesRead - rx,
        sent: text.length,
        received: raw.length,
      });
      return values;
    } catch (e) {
      if (expiry.aborted && !owner.signal.aborted && !abort.aborted) throw expiry.reason;
      throw e;
    } finally {
      signal.removeEventListener("abort", interrupted);
      if (permit?.id === id) permit = null;
      busy = false;
      if (request && !request.res?.complete) request.destroy();
    }
  }
  async function close() {
    if (closed) return;
    closed = true;
    owner.abort();
    permit = null;
    agent.destroy();
    const done = once(server, "close");
    server.close();
    server.closeAllConnections();
    await done;
  }
  return Object.freeze({
    quoteMany,
    close,
    measure: ({ includeCancelled = false } = {}) =>
      structuredClone(ledger.filter((x) => includeCancelled || !x.cancelled)),
  });
}
module.exports = { open };
