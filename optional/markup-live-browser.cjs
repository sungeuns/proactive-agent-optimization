// Live WordPress, browser restarts and a loopback inbox. Writes one JSON record to stdout.
"use strict";
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { createHash, randomUUID } = require("node:crypto");
const { once } = require("node:events");
const { mkdtempSync, rmSync, readFileSync } = require("node:fs");
const { createServer } = require("node:http");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { setTimeout: delay } = require("node:timers/promises");
const { runPhase } = require("./markup-live-agent.cjs");

const root = path.resolve(__dirname, "..");
const digest = (x) => createHash("sha256").update(x).digest("hex");
const lanes = [
  "plain",
  "native",
  "rate",
  "text",
  "retry",
  "unit",
  "shipping",
  "terms",
  "lag",
];
const limit = 100000,
  end = 3000000;
const cases = {
  late: "HHL",
  early: "HLL",
  brief: "HLH",
  unit: "HHP",
  fee: "FFL",
  mixed: "HFL",
  never: "HHH",
  revoke: "HHL",
  expiry: "HHL",
};
const presets = {
  H: [97500, 4000, 0],
  L: [97500, 2500, 0],
  F: [97500, 2500, 2200],
  P: [96000, 4000, 0],
};
const mapObject = (ids, value) =>
  Object.fromEntries(ids.map((k) => [k, value(k)]));
const clock = () => Number(process.hrtime.bigint() / 1000n);

function pagesFor({ pages, version, allVersion }, previous, packingFee) {
  const { A: plain, B: native, C: rate, D: text } = pages;
  assert.equal(plain.split("</head>").length, 2);
  assert(!plain.includes("offerwatch-cost-version"));
  function tagged(label) {
    assert(/^[av][a-f0-9]{16}$/.test(label));
    return plain.replace(
      "</head>",
      '<meta name="offerwatch-cost-version" content="' + label + '"></head>',
    );
  }
  function disclose(html) {
    if (packingFee === undefined) return html;
    assert([0, 2200].includes(packingFee));
    assert(!html.includes("data-packing"));
    const line =
      '<p data-packing="KR">포장비 ' +
      packingFee.toLocaleString("en-US") +
      "원</p>";
    assert.equal((html.match(/<main\b[^>]*>/g) || []).length, 1);
    return html.replace(/<main\b[^>]*>/, "$&" + line);
  }
  return {
    plain,
    native,
    rate: disclose(rate),
    text: disclose(text),
    retry: plain,
    unit: plain,
    shipping: tagged(version),
    terms: tagged(allVersion),
    lag: tagged(previous ?? allVersion),
  };
}

async function shopSession(use, theme) {
  const args = ["optional/markup_live_run.sh"];
  if (theme !== undefined) args.push(theme);
  const shop = spawn("sh", args, {
    cwd: root,
    stdio: ["pipe", "pipe", "inherit"],
  });
  const done = once(shop, "exit");
  const lines = createInterface({ input: shop.stdout, crlfDelay: Infinity })[
    Symbol.asyncIterator
  ]();
  const ask = async (data) => {
    shop.stdin.write(JSON.stringify(data) + "\n");
    const reply = await lines.next();
    assert(!reply.done, "Store exited before " + data.op);
    return JSON.parse(reply.value);
  };
  try {
    const result = await use(ask);
    shop.stdin.end();
    assert.deepEqual(await done, [0, null]);
    return result;
  } finally {
    shop.stdin.destroy();
    if (shop.exitCode === null && shop.signalCode === null) shop.kill();
    await done;
  }
}

function gate({ ask, out, pages, hold, step, methods = lanes }) {
  let stage = "open",
    start;
  const time = () => clock() - start;
  async function handle(route, body) {
    if (route.startsWith("page/")) {
      assert(!out.revoked);
      assert.equal(stage, "cart");
      const id = route.slice(5);
      assert(methods.includes(id) && !Object.hasOwn(out.requested, id));
      out.requested[id] = time();
      return typeof pages === "function" ? pages(id) : pages[id];
    }
    assert.equal(route, stage);
    switch (route) {
      case "open":
        assert.deepEqual(body, {});
        start = clock();
        stage = "cart";
        return {};
      case "cart": {
        stage = "waiting";
        out.cartAt = time();
        const { ids } = body;
        if (out.revoked) assert.deepEqual(ids, []);
        assert.deepEqual(
          ids,
          out.order.filter((k) => ids.includes(k)),
        );
        assert(ids.every((k) => Object.hasOwn(out.requested, k)));
        let carts = [];
        if (ids.length) {
          const batch = await ask({ op: "cart", n: ids.length });
          assert.equal(batch.first, out.first + 1);
          carts = batch.carts;
          assert.equal(carts.length, ids.length);
        }
        out.carts = Object.fromEntries(ids.map((id, i) => [id, carts[i]]));
        out.cartDone = time();
        stage = "inbox";
        return out.carts;
      }
      case "inbox": {
        if (out.revoked) assert.deepEqual(body.messages, {});
        stage = "waiting";
        out.sent = time();
        out.messages = body.messages;
        if (hold)
          await delay(Math.max(0, Math.ceil((end - out.sent) / 1000) + 25));
        out.received = time();
        out.accepted = step === 0 || out.received < end;
        stage = "ack";
        return { accepted: out.accepted };
      }
      case "ack":
        if (out.revoked) assert.deepEqual(body.rows, {});
        out.ack = time();
        out.rows = body.rows;
        stage = "closed";
        return {};
      default:
        throw Error("Unexpected gateway transition");
    }
  }
  handle.elapsed = () => {
    assert.equal(stage, "cart");
    return time();
  };
  return handle;
}

async function gateway(use, { measureRequests = false } = {}) {
  const prefix = "/" + randomUUID() + "/";
  const offsets = measureRequests ? new WeakMap() : null;
  let current = null,
    failure = null;
  async function serve(req, res) {
    // This lab uses HTTP/1.1 without pipelining. Include every prior home,
    // gate or rejected request when finding the next start on a reused socket.
    const socket = req.socket;
    const before = offsets?.get(socket) ?? 0;
    if (offsets) req.once("end", () => offsets.set(socket, socket.bytesRead));
    res.setHeader("Cache-Control", "no-store");
    res.setHeader(
      "Content-Security-Policy",
      "default-src 'none'; frame-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; base-uri 'none'",
    );
    const reject = () => res.writeHead(410).end();
    if (req.headers.host !== server.authority) return reject();
    if (req.method === "GET" && req.url === prefix) {
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      return res.end(
        '<!doctype html><meta charset="utf-8"><title>OfferWatch</title><main></main>',
      );
    }
    const active = current;
    if (!active) return reject();
    // Watch resources keep their URLs across observations. Only an active
    // experiment exposing this handler can serve one, and only by GET.
    const watch =
      typeof active.handle.serve === "function" &&
      req.url.startsWith(prefix + "watch/");
    if (!watch && !req.url.startsWith(active.base)) return reject();
    const route = req.url.slice(watch ? prefix.length : active.base.length);
    const read = watch || route.startsWith("page/");
    if (req.method !== (read ? "GET" : "POST")) return reject();
    if (
      !read &&
      (req.headers.origin !== "http://" + server.authority ||
        req.headers["content-type"] !== "application/json")
    )
      return reject();
    let raw = "";
    for await (const chunk of req) {
      raw += chunk;
      assert(raw.length <= 4096);
    }
    if (active !== current) return reject();
    if (watch) {
      const ctx = { route, req, res };
      if (offsets) {
        assert.equal(req.httpVersion, "1.1");
        assert.equal(raw, "");
        // A bodyless GET with normal ": " header separators. Reject unknown
        // framing or overlapping reads instead of attributing extra bytes.
        const framed =
          2 +
          Buffer.byteLength("GET " + req.url + " HTTP/1.1\r\n", "latin1") +
          req.rawHeaders.reduce((n, h) => n + h.length + 2, 0);
        ctx.sentBytes = socket.bytesRead - before;
        assert.equal(ctx.sentBytes, framed);
      }
      return active.handle.serve(ctx);
    }
    const result = await active.handle(route, read ? null : JSON.parse(raw));
    if (active !== current) return reject();
    res.setHeader(
      "Content-Type",
      read ? "text/html; charset=utf-8" : "application/json",
    );
    res.end(read ? result : JSON.stringify(result));
  }
  const server = createServer((req, res) =>
    serve(req, res).catch((e) => {
      failure ??= e;
      res.writeHead(500).end();
    }),
  );
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  server.authority = "127.0.0.1:" + server.address().port;
  const home = "http://" + server.authority + prefix;
  try {
    return await use(home, async (handle, worker) => {
      assert.equal(current, null);
      const base = prefix + randomUUID() + "/";
      current = { base, handle };
      try {
        return { base, value: await worker(base) };
      } finally {
        current = null;
        if (failure) throw failure;
      }
    });
  } finally {
    server.close();
    server.closeAllConnections();
  }
}

async function phase(
  ask,
  observe,
  page,
  { step, order, name, preset, previous, packing },
) {
  const [unit, shipping, fee] = presets[preset];
  const configured = await ask({ op: "set", unit, shipping, fee });
  assert.deepEqual(
    [configured.unit, configured.shipping, configured.fee],
    [unit, shipping, fee],
  );
  const listing = await ask({ op: "page" });
  for (const k of ["unit", "shipping", "version", "allVersion"])
    assert.equal(listing[k], configured[k]);
  const pages = pagesFor(
    listing,
    previous,
    packing ? configured.fee : undefined,
  );
  const hashes = mapObject(lanes, (id) => digest(pages[id]));
  const {
    first,
    carts: [probe],
  } = await ask({ op: "cart", n: 1 });
  assert.deepEqual(probe, {
    sku: "LEAD-B",
    unit,
    shipping,
    fee,
    total: unit + shipping + fee,
  });
  const revoked = name === "revoke" && step === 2;
  const out = {
    order,
    revoked,
    version: listing.version,
    allVersion: listing.allVersion,
    first,
    probe,
    hashes,
    requested: {},
  };
  const handle = gate({
    ask,
    out,
    pages,
    step,
    hold: name === "expiry" && step === 2,
  });
  const { base, value } = await observe(handle, (base) =>
    page.evaluate(runPhase, { base, step, order, revoked, limit, end }),
  );
  assert(Number.isSafeInteger(out.ack));
  assert.deepEqual(
    await page.evaluate(() => JSON.parse(localStorage.getItem("live"))),
    value.state,
  );
  return { base, record: { ...out, ...value } };
}

async function experiment(run, ask, home, observe, packing) {
  return runStore(run, ask, home, observe, {
    methods: lanes,
    plans: cases,
    observePhase: phase,
    key: "live",
    extras: packing ? { packing: true } : {},
    planPath: packing
      ? "research/markup-live-packing-plan.ko.md"
      : "research/markup-live-plan.ko.md",
  });
}

async function runStore(
  run,
  ask,
  home,
  observe,
  { methods, plans, observePhase, planPath, key, extras = {} },
) {
  const { chromium } = require("playwright");
  const { installReader } = require("./markup-shipping-browser.cjs");
  const result = {
    run,
    ...extras,
    browser: null,
    end,
    limit,
    plan_sha256: digest(readFileSync(path.join(root, planPath))),
    cases: [],
  };
  const sequence = run === "first" ? methods : methods.toReversed();
  let profile, context, page;
  async function launch() {
    context = await chromium.launchPersistentContext(profile, {
      locale: "ko-KR",
      args: ["--disable-gpu"],
      serviceWorkers: "block",
      viewport: { width: 1040, height: 768 },
    });
    const version = context.browser().version();
    result.browser ??= version;
    assert.equal(version, result.browser);
    await context.route("**/*", (route) =>
      route.request().url().startsWith(home) ? route.continue() : route.abort(),
    );
    page = context.pages()[0] || (await context.newPage());
  }
  async function close() {
    if (!context) return;
    const browser = context.browser();
    await context.close();
    assert(!browser.isConnected());
    context = null;
  }
  for (const [name, pathway] of Object.entries(plans)) {
    assert(typeof pathway === "string" && pathway.length >= 3);
    profile = mkdtempSync(path.join(tmpdir(), "ow-profile-"));
    const phases = [];
    let oldBase;
    try {
      await launch();
      for (let step = 0; step < pathway.length; step++) {
        const restart = step === pathway.length - 1;
        if (restart) {
          await close();
          await launch();
        }
        await page.goto(home, { waitUntil: "domcontentloaded" });
        await page.evaluate(installReader);
        if (step > 0)
          assert.deepEqual(
            await page.evaluate(
              (k) => JSON.parse(localStorage.getItem(k)),
              key,
            ),
            phases.at(-1).state,
          );
        if (restart) {
          const code = await page.evaluate(
            async (url) => (await fetch(url, { cache: "no-store" })).status,
            oldBase + "page/" + methods[0],
          );
          assert.equal(code, 410);
        }
        const index = (result.cases.length * 3 + step) % methods.length;
        const order = sequence.slice(index).concat(sequence.slice(0, index));
        const { base, record } = await observePhase(ask, observe, page, {
          step,
          ...extras,
          order,
          name,
          preset: pathway[step],
          previous: phases.at(-1)?.allVersion,
        });
        oldBase = base;
        phases.push(record);
      }
      result.cases.push({ name, restart: true, staleRejected: true, phases });
      console.error(
        run,
        name,
        phases.map((x) => [
          Object.keys(x.carts).length,
          Object.keys(x.rows).length,
          x.ack,
        ]),
      );
    } finally {
      try {
        await close();
      } finally {
        rmSync(profile, { recursive: true, force: true });
      }
    }
  }
  const stop = await ask({ op: "stop" });
  assert.equal(stop.orders, 0);
  assert.equal(
    stop.cartCount,
    result.cases
      .flatMap((c) => c.phases)
      .reduce((n, p) => n + 1 + Object.keys(p.carts).length, 0),
  );
  return { ...result, ...stop };
}

async function main() {
  const run = process.argv[2];
  assert(["first", "repeat"].includes(run));
  const packing = process.argv[3] === "--packing";
  assert.equal(process.argv.length, packing ? 4 : 3);
  const data = await shopSession((ask) =>
    gateway((home, observe) => experiment(run, ask, home, observe, packing)),
  );
  console.log(JSON.stringify(data));
}
if (require.main === module)
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
module.exports = {
  gate,
  gateway,
  pagesFor,
  runStore,
  shopSession,
  digest,
  limit,
  end,
  presets,
};
