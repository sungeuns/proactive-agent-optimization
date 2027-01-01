"use strict";
// Same-machine pilot on loopback. All local accounts can read the public
// offers. Only an explicitly opted-in merchant directory is eligible.
const http = require("node:http"),
  fs = require("node:fs"),
  path = require("node:path");
const R = require("./rejoin.cjs"),
  W = require("./meter_watch.cjs");
const check = (ok) => {
  if (!ok) throw Error("로컬 연결 승인과 전용 폴더, 포트를 확인하세요.");
};
function feed({ clock = Date.now, publication = "json" } = {}) {
  check(["json", "table", "plain"].includes(publication));
  const clients = new Set();
  const waiting = new WeakSet();
  const repeat = new WeakMap();
  let last = null,
    stopped = false;
  function write(client, message) {
    if (client.destroyed || client.writableEnded || !client.write(message)) {
      clients.delete(client);
      client.destroy();
    }
  }
  function usable(v) {
    const t = clock();
    return v && Number.isSafeInteger(t) && t >= v.observedAt && t < v.validUntil;
  }
  function send(client, packet) {
    if (repeat.has(client)) packet = repeat.get(client)(last, packet);
    if (packet && publication !== "json")
      packet = require("./fold.cjs").encode(packet, publication);
    if (packet) write(client, "data: " + packet + "\n\n");
  }
  function attach(res, twice = false) {
    if (stopped) {
      res.writeHead(204);
      res.end();
      return;
    }
    if (twice && publication !== "json") {
      res.writeHead(404);
      res.end();
      return;
    }
    if (clients.size >= 32) {
      res.writeHead(503);
      res.end();
      return;
    }
    res.writeHead(200, {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-store, no-transform",
      "X-Accel-Buffering": "no",
      "X-Content-Type-Options": "nosniff",
    });
    res.once("close", () => clients.delete(res));
    if (twice) repeat.set(res, require("./refill_feed.cjs").sender());
    clients.add(res);
    write(res, "retry: 1000\n: open\n\n");
    if (usable(last)) send(res, R.select(null, last));
    else waiting.add(res);
  }
  function publish(v) {
    check(!stopped);
    R.validate(v);
    check(usable(v));
    const packet = R.select(last, v);
    last = structuredClone(v);
    let snapshot;
    for (const res of clients) {
      if (waiting.delete(res)) {
        if (snapshot === undefined) snapshot = R.select(null, v);
        send(res, snapshot);
      } else send(res, packet);
    }
    return packet;
  }
  function reset() {
    last = null;
    for (const client of clients) client.end();
    clients.clear();
  }
  function stop() {
    if (stopped) return;
    stopped = true;
    for (const client of clients) client.end("event: stop\ndata: stopped\n\n");
    clients.clear();
    last = null;
  }
  function ping() {
    for (const client of clients) write(client, ": keepalive\n\n");
  }
  return { attach, publish, reset, stop, ping, size: () => clients.size };
}
// This server only serves a fixed UI, a reader and an offer stream. The
// browser never includes its SKU, local limit or decision in an HTTP request.
async function serve({ source, port, approved, sync = () => {}, page }) {
  check(
    approved === true &&
      Number.isSafeInteger(port) &&
      (port === 0 || (port >= 1024 && port <= 65535)),
  );
  let host;
  const server = http.createServer((req, res) => {
    res.setHeader("Cache-Control", "no-store");
    res.setHeader(
      "Content-Security-Policy",
      "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    );
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("X-Content-Type-Options", "nosniff");
    const h = req.headers;
    if (
      req.method !== "GET" ||
      h.host !== host ||
      (h.origin && h.origin !== "http://" + host) ||
      (h["sec-fetch-site"] && !["none", "same-origin"].includes(h["sec-fetch-site"]))
    ) {
      res.writeHead(403);
      res.end();
      return;
    }
    try {
      if (req.url === "/offers" || req.url === "/twice") {
        sync();
        source.attach(res, req.url === "/twice");
        return;
      }
      if (req.url === "/" && page !== undefined) {
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
        res.end(page);
        return;
      }
      if (["/", "/rejoin_ui.js", "/frontier.js"].includes(req.url)) {
        const file = req.url === "/" ? "rejoin.html" : req.url.slice(1);
        const body = fs.readFileSync(path.join(__dirname, file));
        res.writeHead(200, {
          "Content-Type": (req.url === "/" ? "text/html" : "text/javascript") + "; charset=utf-8",
        });
        res.end(body);
        return;
      }
      res.writeHead(404);
      res.end();
    } catch {
      if (!res.headersSent) res.writeHead(503);
      res.end();
    }
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => {
      host = "127.0.0.1:" + server.address().port;
      resolve();
    });
  });
  const timer = setInterval(source.ping, 15000);
  return {
    url: "http://" + host,
    close: async () => {
      clearInterval(timer);
      source.stop();
      await new Promise((resolve) => {
        server.close(resolve);
        server.closeAllConnections();
      });
    },
  };
}
function reader(folder, source, clock = Date.now) {
  let binding,
    invalid = false;
  return () => {
    if (invalid) return false;
    try {
      const { record, expected } = W.read(folder);
      if (record.stopped) {
        source.stop();
        invalid = true;
        return false;
      }
      const { view: v, state: s } = record;
      check(
        record.rejoin === true &&
          v &&
          v.step === s.step &&
          v.validUntil === s.validUntil &&
          v.observedAt === s.validUntil - s.duration &&
          v.depth === s.depth &&
          JSON.stringify(v.scope) === JSON.stringify(s.scope),
      );
      const now = clock();
      check(Number.isSafeInteger(now) && now >= v.observedAt);
      const latest = W.read(folder);
      if (latest.record.stopped) {
        source.stop();
        invalid = true;
        return false;
      }
      if (expected !== latest.expected) {
        source.reset();
        binding = undefined;
        return true;
      }
      if (now < v.validUntil && binding !== s.binding) {
        source.publish(v);
        binding = s.binding;
      }
      return true;
    } catch (e) {
      source.stop();
      invalid = true;
      throw e;
    }
  };
}
if (require.main === module) {
  (async () => {
    const [folder, raw, approval, ...more] = process.argv.slice(2);
    check(approval === "--allow-local" && !more.length && /^[1-9][0-9]{3,4}$/.test(raw));
    const port = Number(raw),
      source = feed();
    let sync = () => {},
      tick,
      page;
    if (folder === "demo") {
      const data = require("../examples/rejoin/offers.json");
      // Only the demo page receives the pre-recorded fixture, never per-item requests.
      const receipts = data.map((r) =>
        Object.fromEntries(
          Object.entries(r.carts).map(([sku, c]) => [
            sku,
            c.status === "ready" &&
            c.sku === sku &&
            c.currency === "KRW" &&
            c.count === 1 &&
            c.tax === 0 &&
            !c.coupon_applied &&
            c.discount === 0
              ? [c.total - c.shipping, c.total]
              : null,
          ]),
        ),
      );
      page = fs
        .readFileSync(path.join(__dirname, "rejoin.html"), "utf8")
        .replace(
          'data-mode="local"',
          'data-mode="demo" data-receipts="' + encodeURIComponent(JSON.stringify(receipts)) + '"',
        );
      const M = require("./meter.cjs");
      let state = M.start({
        approved: true,
        scope: { store: "shop", country: "KR", currency: "KRW", edition: "winter" },
        pairs: data[0].meter.products.map((p) => [p.id, p.sku]),
        depth: 2,
        duration: 4000,
      });
      let i = 0;
      tick = () => {
        const r = data[i++];
        const at = Math.max(Date.now(), state.validUntil);
        if (at > Date.now()) {
          i--;
          return;
        }
        state = M.observe(state, r.meter, at).state;
        source.publish(R.view(state, r.meter));
        if (i === data.length) i = 1;
      };
      tick();
    } else {
      sync = reader(folder, source);
      check(sync());
      tick = sync;
    }
    const service = await serve({ source, port, approved: true, sync, page });
    console.log(service.url);
    const timer = setInterval(
      () => {
        try {
          if (tick() === false) clearInterval(timer);
        } catch {
          clearInterval(timer);
          console.error("관측이 중단되었습니다.");
        }
      },
      folder === "demo" ? 4100 : 250,
    );
    for (const sig of ["SIGINT", "SIGTERM"])
      process.once(sig, () => {
        clearInterval(timer);
        service.close();
      });
  })().catch(() => {
    console.error("node tools/rejoin_serve.cjs demo 4782 --allow-local");
    process.exitCode = 1;
  });
}
module.exports = { feed, serve, reader };
