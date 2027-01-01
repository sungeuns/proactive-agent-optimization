"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  http = require("node:http");
const { run } = require("../tools/rejoin_agent.cjs");
const { feed, serve, reader } = require("../tools/rejoin_serve.cjs");
const W = require("../tools/meter_watch.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const config = () => ({
  scope,
  item: "B0",
  localId: "local",
  price: "110000",
  unitLimit: "97000",
  ceiling: "100000",
  registeredAt: Date.now() - 60000,
  registeredStep: 0,
  depth: 2,
  format: "meter-1",
  maxAge: 10000,
  reserve: 50,
  approved: true,
  until: Date.now() + 20000,
});
const live = (step = 3) => ({
  scope,
  step,
  observedAt: Date.now() - 20,
  validUntil: Date.now() + 9000,
  depth: 2,
  rows: [["B0", "97000", "100000"]],
});
const cart = (task) => ({
  ...scope,
  item: "B0",
  step: task.step,
  forTask: task,
  quantity: 1,
  available: true,
  observedAt: Date.now(),
  price: "97000",
  extra: "3000",
  total: "100000",
});
const options = (port) => ({
  port,
  config: config(),
  signal: new AbortController().signal,
  timeoutMs: 5000,
  retries: 0,
  quote: cart,
  save: () => {},
});
async function server(t, source, sync) {
  const service = await serve({ source, port: 0, approved: true, sync });
  t.after(() => service.close());
  return Number(new URL(service.url).port);
}
test(
  "SQLite to SSE to one saved acceptance, even after two missed seller packets",
  { skip: !process.getuid },
  async (t) => {
    const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "rejoin-watch-")),
      dir = path.join(root, "private");
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const frames = require("../examples/meter/carts.json").B;
    const start = Date.now() - 30010;
    for (let i = 0; i <= 3; i++) {
      const args = i
        ? ["poll", dir]
        : [
            "start",
            dir,
            root,
            "shop",
            "winter",
            frames[0].meter.products.map((p) => p.id + "=" + p.sku).join(","),
            "10",
            "2",
            "--rejoin",
            "--approve",
          ];
      const result = W.run(
        args,
        () => JSON.stringify(frames[i ? 6 : 0].meter),
        () => start + 10000 * i,
      );
      if (i === 3) assert.equal(result.file, null);
    }
    const source = feed(),
      port = await server(t, source, reader(dir, source));
    const saved = [];
    let checked;
    const conf = {
      ...options(port),
      save: (s) => saved.push(structuredClone(s)),
      quote: (task, signal) => {
        assert(!signal.aborted);
        assert.equal(saved.length, 1);
        assert.equal(saved[0].state[0], 3);
        checked = task;
        return cart(task);
      },
    };
    const candidate = await run(conf);
    assert.equal(candidate, checked);
    assert.equal(candidate.total, "100000");
    assert.deepEqual(
      saved.map((s) => s.state[3]),
      [false, true],
    );
    assert.equal(await run({ ...conf, saved: saved.at(-1) }), null);
    assert.equal(saved.length, 2);
    await assert.rejects(
      run({ ...conf, saved: saved.at(-1), config: { ...conf.config, item: "B1" } }),
    );
  },
);
test("Reconnect after a clean reset, read current snapshot and stop after one retry", async (t) => {
  const source = feed();
  let opens = 0;
  const port = await server(t, source, () => {
    if (++opens === 1) setImmediate(source.reset);
    else source.publish(live(7));
  });
  const result = await run({ ...options(port), retries: 1 });
  assert.equal(result.step, 7);
  assert.equal(opens, 2);
});
test("An unbound answer is never accepted, stop closes the watch and 204 persists closure", async (t) => {
  const source = feed();
  source.publish(live());
  const port = await server(t, source);
  let quotes = 0,
    last;
  const opts = {
    ...options(port),
    save: (s) => {
      last = s;
    },
    quote: (task) => {
      quotes++;
      source.ping();
      source.stop();
      return cart({ ...task });
    },
  };
  assert.equal(await run(opts), null);
  assert(last.state[3]);
  last = null;
  assert.equal(await run(opts), null);
  assert(last.state[3]);
  assert.equal(quotes, 1);
});
test("Reject missing consent, bad ports and invalid bounds before contacting server", async (t) => {
  let requests = 0;
  const port = await server(t, feed(), () => requests++);
  const opts = options(port);
  for (const patch of [
    { port: 0 },
    { port: 80 },
    { port: String(port) },
    { port: 65536 },
    { port: "127.0.0.1:5000" },
    { signal: undefined },
    { timeoutMs: Infinity },
    { retries: 6 },
    { config: { ...opts.config, approved: false } },
    { config: { ...opts.config, format: "front-1" } },
    { signal: AbortSignal.abort() },
  ])
    await assert.rejects(run({ ...opts, ...patch }));
  assert.equal(await run({ ...opts, config: { ...opts.config, until: Date.now() - 1 } }), null);
  assert.equal(requests, 0);
});
test("Persist before a failing quote, do not replay it and never report on final save failure", async (t) => {
  const source = feed();
  source.publish(live());
  const port = await server(t, source);
  const opts = options(port);
  let saved,
    checks = 0;
  await assert.rejects(
    run({
      ...opts,
      save: (s) => {
        saved = s;
      },
      quote: () => {
        checks++;
        throw Error("cart failed");
      },
    }),
    /cart failed/,
  );
  assert.equal(saved.state[0], 3);
  assert.equal(saved.state[3], false);
  await assert.rejects(
    run({
      ...opts,
      saved,
      timeoutMs: 150,
      quote: () => {
        checks++;
      },
    }),
    { name: "TimeoutError" },
  );
  assert.equal(checks, 1);
  await assert.rejects(
    run({
      ...opts,
      save: (s) => {
        if (s.state[3]) throw Error("save failed");
      },
    }),
    /save failed/,
  );
});
test("Abort during uncooperative host work, cancel idle reads and bound reconnects", async (t) => {
  const source = feed(),
    port = await server(t, source);
  await assert.rejects(run({ ...options(port), timeoutMs: 100 }), { name: "TimeoutError" });
  source.publish(live());
  const controller = new AbortController();
  let received;
  await assert.rejects(
    run({
      ...options(port),
      signal: controller.signal,
      quote: (_, signal) => {
        received = signal;
        controller.abort();
        return new Promise(() => {});
      },
    }),
    { name: "AbortError" },
  );
  assert(received.aborted);
  let calls = 0;
  const idle = feed(),
    another = await server(t, idle, () => {
      calls++;
      setImmediate(idle.reset);
    });
  await assert.rejects(run(options(another)), /재접속/);
  assert.equal(calls, 1);
});
test("Only exact same-machine SSE frames, no credentials, redirects or private query fields", async (t) => {
  const open = "retry: 1000\n: open\n\n";
  const v = live(),
    data = JSON.stringify([
      "meter-1",
      Object.values(scope),
      0,
      3,
      v.observedAt,
      v.validUntil,
      2,
      v.rows,
    ]);
  let body = "",
    redirected = false;
  const s = http.createServer((req, res) => {
    if (req.url !== "/offers") {
      redirected = true;
      res.end();
      return;
    }
    assert.equal(req.headers.authorization, undefined);
    assert.equal(req.headers.cookie, undefined);
    assert.equal(req.headers["last-event-id"], undefined);
    if (body === "redirect") {
      res.writeHead(302, { Location: "/elsewhere" });
      res.end();
      return;
    }
    res.writeHead(200, {
      "content-type": body === "wrong" ? "text/plain" : "text/event-stream; charset=utf-8",
    });
    res.write(body.slice(0, 5));
    setImmediate(() => res.end(body.slice(5)));
  });
  await new Promise((resolve) => s.listen(0, "127.0.0.1", resolve));
  t.after(() => {
    s.close();
    s.closeAllConnections();
  });
  const opts = options(s.address().port);
  for (body of [
    "redirect",
    "wrong",
    "data: " + data + "\n\n",
    open + "id: a\n\n",
    open + "data: " + data + "\ndata: x\n\n",
    open + "data: " + data.replace("winter", "other") + "\n\n",
    open + "x".repeat(18000),
    open + "data: " + data + "\n",
  ]) {
    await assert.rejects(run(opts));
  }
  assert(!redirected);
  body = open + ": keepalive\n\ndata: " + data + "\n\n";
  assert.equal((await run(opts)).step, 3);
});
