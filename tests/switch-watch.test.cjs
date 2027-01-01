"use strict";
// Loopback SSE, ephemeral ports, synthetic inventory. No WordPress process.
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const { once } = require("node:events");
const { setTimeout: delay } = require("node:timers/promises");
const { open, read, settings } = require("../tools/switch_watch.cjs");
const { project } = require("../tools/switch.cjs");

const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const inventory = (moved = false, fee = 0) => ({
  items: [
    ["X37", "9737", "11000", !moved],
    ["X38", "9738", "11000", moved],
  ],
  zones: { default: [301, 301, 20000], 63122: [301, fee, 20000] },
});
const options = (ms = 10000) => ({ approved: true, scope, end: Date.now() + ms });
async function service(t, ms) {
  const config = options(ms);
  const s = await open(config);
  t.after(() => s.close());
  return { ...s, end: config.end };
}
const stream = (s, format = "json", signal = AbortSignal.timeout(5000)) =>
  read(s.port, format, signal);
async function waitFor(s, count) {
  for (let i = 0; i < 200 && s.count() !== count; i++) await delay(5);
  assert.equal(s.count(), count);
}

test("Switch watch CLI pins explicit local approval, one sorted catalog and bounded interval and port", () => {
  const args = [
    "/example",
    "1,10,99",
    "shop",
    "winter",
    "1800000000000",
    "250",
    "1024",
    "--approve-local",
  ];
  assert.deepEqual(settings(args), {
    site: "/example",
    ids: [1, 10, 99],
    scope,
    end: 1800000000000,
    port: 1024,
    interval: 250,
    approved: true,
  });
  for (const [index, variants] of [
    [0, [""]],
    [1, ["", "0", "01", "3,2", "1,1", "1,", "1, 2", "1.5", "9007199254740992"]],
    [2, ["bad/store"]],
    [3, [""]],
    [4, ["0", "-1", "123ms", "9999999999999999"]],
    [5, ["249", "0250", "60001"]],
    [6, ["0", "1023", "65536", "1e4"]],
    [7, ["--approve", "yes", ""]],
  ]) {
    for (const value of variants) assert.throws(() => settings(args.with(index, value)), value);
  }
  assert.throws(() => settings(args.slice(0, 7)));
  assert.throws(() => settings([...args, "extra"]));
  const many = Array.from({ length: 100 }, (_, i) => i + 1).join(",");
  const upper = args.with(1, many).with(5, "60000").with(6, "65535");
  assert.equal(settings(upper).ids.length, 100);
  assert.throws(() => settings(upper.with(1, many + ",101")));
});

test("Switch watch refuses invalid opening or reader settings before any connection", async () => {
  for (const patch of [
    { approved: 1 },
    { approved: false },
    { port: 1023 },
    { port: "8080" },
    { port: 65536 },
    { end: Date.now() },
    { end: Date.now() + 90000000 },
  ]) {
    await assert.rejects(open({ ...options(), ...patch }));
  }
  const valid = new AbortController().signal;
  for (const args of [
    [0, "json", valid],
    [65536, "json", valid],
    [2000, "other", valid],
    [2000, "json", null],
  ]) {
    await assert.rejects(read(...args).next());
  }
});

// Capture just the headers. Dispose of the response even if a rejected request
// unexpectedly yields an open stream.
function headers(s, path, opts = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: "127.0.0.1",
        port: s.port,
        path,
        agent: false,
        signal: AbortSignal.timeout(3000),
        ...opts,
      },
      (res) => {
        resolve({ status: res.statusCode, headers: res.headers });
        res.destroy();
      },
    );
    req.once("error", reject);
    req.end();
  });
}

test("Switch watch only exposes public GET streams without a personalized request", async (t) => {
  const s = await service(t);
  for (const path of ["/", "/json?item=X37", "/price/63122", "/html/", "/other"]) {
    assert.equal((await headers(s, path)).status, 404);
  }
  for (const opts of [
    { method: "HEAD" },
    { method: "POST" },
    { headers: { host: "example.invalid" } },
    { headers: { origin: "https://example.invalid" } },
    { headers: { authorization: "synthetic" } },
    { headers: { cookie: "watch=example" } },
  ])
    assert.equal((await headers(s, "/json", opts)).status, 404);
  assert.equal(s.count(), 0);
  const reply = await headers(s, "/html");
  assert.equal(reply.status, 200);
  assert.equal(reply.headers["content-type"], "text/event-stream; charset=utf-8");
  assert.equal(reply.headers["cache-control"], "no-store, no-transform");
  assert.equal(reply.headers["x-content-type-options"], "nosniff");
  await waitFor(s, 0);
});

test("Switch watch broadcasts complete class and rate changes in the three exact formats, skipping repeats", async (t) => {
  const s = await service(t);
  const formats = ["json", "html", "price"];
  const viewers = formats.map((f) => stream(s, f));
  const pending = Promise.all(viewers.map((v) => v.next()));
  await waitFor(s, 3);
  const at = Date.now();
  const first = s.publish(inventory(), at);
  assert.equal(s.publish(inventory(), at), null);
  const change = s.publish(inventory(true), at);
  assert.equal(s.publish(inventory(true), at), null);
  const terms = s.publish(inventory(true, 2), at);
  const frames = [
    await pending,
    ...(await Promise.all([1, 2].map(() => Promise.all(viewers.map((v) => v.next()))))),
  ];
  for (const [i, publication] of [first, change, terms].entries()) {
    for (const [j, format] of formats.entries()) {
      const { done, value } = frames[i][j];
      assert(!done);
      assert.equal(value, publication.docs[format]);
      assert.doesNotMatch(value, /\b11000\b/);
      const q = project(value, format, "63122", scope);
      assert.deepEqual([q.at, q.step, q.end], [at, i + 1, s.end]);
      assert.deepEqual(q.rows, [
        ["X37", "9737", format === "price" || i === 0 ? "9737" : "10038"],
        ["X38", "9738", format === "price" ? "9738" : ["10039", "9738", "9740"][i]],
      ]);
      if (format === "price") assert.doesNotMatch(value, /\b63122\b|Class|Standard/);
      else
        assert.deepEqual(
          project(value, format, "04524", scope).rows.map((r) => r[2]),
          ["10038", "10039"],
        );
    }
  }
  const closing = s.close();
  assert.equal(closing, s.close());
  for (const v of viewers) assert.deepEqual(await v.next(), { done: true, value: undefined });
  await closing;
  assert.equal(s.count(), 0);
  assert.throws(() => s.publish(inventory(), at));
});

test("Switch watch reconnect delivers only the latest complete snapshot; withdrawal replaces all prior items", async (t) => {
  const s = await service(t);
  const at = Date.now(),
    original = inventory();
  const v = stream(s);
  s.publish(original, at);
  assert.equal(JSON.parse((await v.next()).value)[2], 1);
  await v.return();
  await waitFor(s, 0);
  s.publish(inventory(true), at);
  const last = s.publish(inventory(true, 20), at);
  const expected = last.docs.json;
  last.docs.json = "caller mutation";
  assert.throws(() => s.publish(inventory(), at - 1));
  assert.throws(() => s.publish(inventory(), Date.now() + 20000));
  assert.throws(() => s.publish({ ...original, items: [] }, at));
  const again = stream(s);
  const doc = (await again.next()).value;
  assert.equal(doc, expected);
  assert.deepEqual(project(doc, "json", "63122", scope).rows, [
    ["X37", "9737", "10038"],
    ["X38", "9738", "9758"],
  ]);
  const withdrawal = inventory();
  for (const r of withdrawal.items) r[1] = r[2] = null;
  s.publish(withdrawal, at);
  for (const reader of [again, stream(s)]) {
    const q = project((await reader.next()).value, "json", "63122", scope);
    assert.deepEqual([q.step, q.rows], [4, []]);
    await reader.return();
  }
});

test("Switch watch isolated cancellation releases a viewer without stopping other subscribers", async (t) => {
  const s = await service(t);
  const controller = new AbortController();
  const one = stream(s, "json", controller.signal),
    two = stream(s);
  const interrupted = assert.rejects(one.next(), { name: "AbortError" });
  const pending = two.next();
  await waitFor(s, 2);
  controller.abort();
  await interrupted;
  await waitFor(s, 1);
  const frame = s.publish(inventory(), Date.now());
  assert.equal((await pending).value, frame.docs.json);
  await two.return();
  await waitFor(s, 0);
});

test("Switch watch deadline closes an idle stream gracefully and refuses subsequent publication", async (t) => {
  const s = await service(t, 800);
  const v = stream(s);
  const pending = v.next();
  await waitFor(s, 1);
  assert.deepEqual(await pending, { done: true, value: undefined });
  assert.equal(s.count(), 0);
  assert.throws(() => s.publish(inventory(), s.end - 1));
  await s.close();
});

// The auxiliary server is local and sends only fixed protocol fixtures.
async function fixture(t, respond) {
  const server = http.createServer((req, res) => respond(res));
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(
    () =>
      new Promise((resolve) => {
        server.close(resolve);
        server.closeAllConnections();
      }),
  );
  return stream({ port: server.address().port });
}

test("Switch watch reader distinguishes stop from HTTP errors, missing opening marker and truncated EOF", async (t) => {
  const head = "retry: 1000\n: open\n\n";
  for (const [status, type, body] of [
    [404, "text/plain", "not found"],
    [200, "application/json", "{}"],
    [200, "text/event-stream; charset=utf-8", "data: unexpected\n\n"],
    [200, "text/event-stream; charset=utf-8", head + "data: unfinished"],
    [200, "text/event-stream; charset=utf-8", head + "event: stop\ndata: wrong\n\n"],
  ]) {
    const v = await fixture(t, (res) => {
      res.writeHead(status, { "content-type": type });
      res.end(body);
    });
    await assert.rejects(v.next());
  }
  const v = await fixture(t, (res) => {
    res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8" });
    res.write(head + ": keepalive\n\ndata: first\n");
    res.end("\nevent: stop\ndata: stopped\n\n");
  });
  assert.deepEqual(await v.next(), { done: false, value: "first" });
  assert.deepEqual(await v.next(), { done: true, value: undefined });
});
