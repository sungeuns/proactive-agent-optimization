"use strict";
// Real loopback connections and a private SQLite store. No WP command or wall-clock polling.
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path"),
  http = require("node:http");
const W = require("../tools/meter_watch.cjs"),
  { serve, feed, reader } = require("../tools/rejoin_serve.cjs"),
  { watch } = require("../tools/frontier_agent.cjs");
const at = (i) => 1800000000000 + i * 1000;
function snapshot(price, fee, stock) {
  return () =>
    JSON.stringify({
      fee,
      threshold: 100000,
      products: [
        {
          id: 10,
          sku: "A0",
          type: "simple",
          prices: {
            price: String(price),
            currency_code: "KRW",
            currency_minor_unit: 0,
            price_range: null,
          },
          on_sale: price < 110000,
          is_in_stock: stock,
          is_purchasable: true,
          is_on_backorder: false,
          has_options: false,
        },
      ],
    });
}
function data(i, price = 97000, total = 100000) {
  return (
    "data: " +
    JSON.stringify([
      "meter-1",
      ["shop", "KR", "KRW", "winter"],
      0,
      i,
      at(i),
      at(i + 1),
      2,
      [["A0", String(price), String(total)]],
    ])
  );
}
// Split SSE frames across arbitrary HTTP chunks. A keepalive serves as a positive
// barrier when asserting silence, so a slow machine cannot turn a timeout into a pass.
async function* frames(res) {
  let buffer = "";
  res.setEncoding("utf8");
  for await (const chunk of res) {
    buffer += chunk;
    while (buffer.includes("\n\n")) {
      const end = buffer.indexOf("\n\n");
      yield buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
    }
  }
  assert.equal(buffer, "");
}
async function fixture(t, enabled = true) {
  const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "rejoin-test-"));
  const dir = path.join(root, "seller");
  let server,
    onRead,
    now = at(0);
  t.after(async () => {
    try {
      if (server) await server.close();
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  });
  const clock = () => now,
    source = feed({ clock }),
    sync = reader(dir, source, () => {
      const hook = onRead,
        observed = clock();
      onRead = undefined;
      if (hook) hook();
      return observed;
    });
  const args = ["start", dir, root, "shop", "winter", "10=A0", "1", "2"];
  if (enabled) args.push("--rejoin");
  W.run([...args, "--approve"], snapshot(110000, 3000, true), clock);
  server = await serve({ source, port: 0, approved: true, sync });
  assert.match(server.url, /^http:\/\/127\.0\.0\.1:\d+$/);
  function request(route = "/offers", headers = {}, method = "GET") {
    return new Promise((resolve, reject) => {
      const req = http.request(
        server.url + route,
        { headers, method, agent: false, signal: AbortSignal.timeout(5000) },
        resolve,
      );
      req.on("error", reject);
      req.end();
    });
  }
  async function open() {
    const res = await request("/offers", { Origin: server.url, "Sec-Fetch-Site": "same-origin" });
    assert.equal(res.statusCode, 200);
    assert.match(res.headers["content-type"], /^text\/event-stream/);
    assert.match(res.headers["cache-control"], /no-store/);
    const events = frames(res),
      next = async () => (await events.next()).value;
    assert.equal(await next(), "retry: 1000\n: open");
    return { next };
  }
  return {
    dir,
    sync,
    source,
    request,
    open,
    duringRead: (hook) => {
      onRead = hook;
    },
    quiet: async (...clients) => {
      source.ping();
      for (const client of clients) assert.equal(await client.next(), ": keepalive");
    },
    time: (i) => {
      now = at(i);
    },
    poll: (i, price = 97000, fee = 3000, stock = true) => {
      now = at(i);
      return W.run(["poll", dir], snapshot(price, fee, stock), clock);
    },
  };
}

test("Rejoin reads the current SQLite observation after both seller packets were missed", async (t) => {
  const f = await fixture(t);
  for (const i of [1, 2]) {
    assert.equal(f.poll(i).file, data(i).slice(6));
    assert(f.sync());
  }
  assert.equal(f.poll(3).file, null);
  // The server must sync during GET, before the next scheduled read.
  const conn = await f.open();
  const event = await conn.next();
  assert.equal(event, data(3));
  const agent = watch({
    format: "meter-1",
    scope: { store: "shop", country: "KR", currency: "KRW", edition: "winter" },
    item: "A0",
    localId: "phone",
    registeredStep: 0,
    registeredAt: at(0),
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    depth: 2,
    until: at(9),
    maxAge: 900,
    reserve: 50,
    approved: true,
  });
  const observe = (e) =>
    agent.observe(e.slice(6), { step: 3, observedAt: at(3), validUntil: at(4) }, at(3) + 10);
  assert.equal(observe(event).task.total, "100000");
  const again = await f.open();
  assert.equal(observe(await again.next()).state, "old");
  assert(f.sync());
  await f.quiet(conn, again);
});

test("An online client gets only improvements, restocks or a complete resync after a gap", async (t) => {
  const f = await fixture(t),
    c = await f.open();
  await f.quiet(c);
  f.poll(1);
  f.sync();
  assert.equal(await c.next(), data(1));
  f.poll(2);
  f.sync();
  await f.quiet(c);
  f.poll(3, 97000, 2000);
  f.sync();
  assert.equal(await c.next(), data(3, 97000, 99000));
  f.poll(4, 97000, 2000, false);
  f.sync();
  await f.quiet(c);
  const unavailable = await f.open();
  await f.quiet(c, unavailable);
  f.poll(5, 97000, 2000);
  f.sync();
  for (const client of [c, unavailable]) assert.equal(await client.next(), data(5, 97000, 99000));
  f.poll(6);
  f.poll(7);
  f.sync();
  for (const client of [c, unavailable]) assert.equal(await client.next(), data(7));
});

test("Joining exactly at expiry queues a fresh snapshot only for the new connection", async (t) => {
  const f = await fixture(t);
  f.poll(1);
  const old = await f.open();
  assert.equal(await old.next(), data(1));
  f.time(2);
  const c = await f.open();
  await f.quiet(old, c);
  f.poll(2);
  assert(f.sync());
  assert.equal(await c.next(), data(2));
  await f.quiet(old, c);
  f.poll(3, 96000);
  assert(f.sync());
  for (const client of [old, c]) assert.equal(await client.next(), data(3, 96000, 99000));
});

test("A stop committed during sync supersedes the pending publication", async (t) => {
  const f = await fixture(t),
    c = await f.open();
  f.poll(1);
  f.duringRead(() => W.run(["stop", f.dir]));
  assert.equal(f.sync(), false);
  assert.equal(await c.next(), "event: stop\ndata: stopped");
  assert.equal(await c.next(), undefined);
  assert.equal((await f.request()).statusCode, 204);
});

test("A poll committed during sync drops the old stream and reconnects at the new step", async (t) => {
  const f = await fixture(t),
    c = await f.open();
  f.poll(1);
  f.duringRead(() => f.poll(2, 95000));
  assert(f.sync());
  assert.equal(await c.next(), undefined);
  const fresh = await f.open();
  assert.equal(await fresh.next(), data(2, 95000, 98000));
});

test("A future-dated store observation cannot be replayed on clock rollback", async (t) => {
  const f = await fixture(t);
  f.poll(1);
  assert(f.sync());
  f.time(0);
  assert.equal((await f.request()).statusCode, 503);
  f.time(1);
  assert.equal((await f.request()).statusCode, 204);
});

test("Stop clears the persisted view, terminates open streams and forbids later replay", async (t) => {
  const f = await fixture(t);
  f.poll(1);
  const c = await f.open();
  assert.equal(await c.next(), data(1));
  W.run(["stop", f.dir]);
  assert.equal(W.read(f.dir).record.view, undefined);
  assert.equal(f.sync(), false);
  assert.equal(await c.next(), "event: stop\ndata: stopped");
  assert.equal(await c.next(), undefined);
  assert.equal(f.source.size(), 0);
  assert.equal((await f.request()).statusCode, 204);
});

test("An unreadable store invalidates the server even if the old database comes back", async (t) => {
  const f = await fixture(t);
  f.poll(1);
  const c = await f.open();
  assert.equal(await c.next(), data(1));
  fs.renameSync(f.dir, f.dir + "-offline");
  assert.equal((await f.request()).statusCode, 503);
  assert.equal(await c.next(), "event: stop\ndata: stopped");
  fs.renameSync(f.dir + "-offline", f.dir);
  assert.equal(f.sync(), false);
  assert.equal((await f.request()).statusCode, 204);
});

test("Ordinary meters cannot be turned into a local stream without merchant opt-in", async (t) => {
  const f = await fixture(t, false);
  assert(f.poll(1).file);
  const { record } = W.read(f.dir);
  assert.equal(record.rejoin, undefined);
  assert.equal(record.view, undefined);
  assert.equal((await f.request()).statusCode, 503);
  assert.equal(f.source.size(), 0);
  assert.equal(f.sync(), false);
});

test("Only explicitly approved loopback service and same-origin GETs on fixed routes are allowed", async (t) => {
  await assert.rejects(serve({ source: feed(), port: 0, approved: false }));
  const f = await fixture(t);
  for (const headers of [
    { Origin: "https://example.invalid" },
    { Origin: "null" },
    { Host: "example.invalid" },
    { "Sec-Fetch-Site": "cross-site" },
    { "Sec-Fetch-Site": "same-site" },
  ])
    assert.equal((await f.request("/offers", headers)).statusCode, 403);
  assert.equal((await f.request("/offers", {}, "POST")).statusCode, 403);
  for (const path of ["/offers?sku=A0", "/merchant.sqlite", "/meter_watch.cjs"]) {
    assert.equal((await f.request(path)).statusCode, 404);
  }
  assert.equal(f.source.size(), 0);
  const page = await f.request("/frontier.js");
  assert.equal(page.statusCode, 200);
  assert.match(page.headers["content-security-policy"], /connect-src 'self'/);
  assert.equal(page.headers["referrer-policy"], "no-referrer");
  page.resume();
});
