"use strict";
// Single-store public changes and private quote rechecks. No device delivery.
const { chromium } = require("playwright");
const { createServer } = require("node:http");
const { once } = require("node:events");
const { setTimeout: sleep } = require("node:timers/promises");
const assert = require("node:assert/strict");
const phased = process.argv[2] === "--phase";
const modes = phased
  ? [
      "pending",
      "sync",
      "one",
      "two",
      "poll400",
      "poll300",
      "poll200",
      "poll150",
    ]
  : ["live", "last", "delta", "pending", "sync", "poll400", "poll200"];
const cases = phased
  ? Array.from({ length: 16 }, (_, j) => 325 + 40 * j)
  : [
      "steady",
      "duplicate",
      "lost",
      "other",
      "overflow",
      "failed",
      "silent",
      "short",
      "revoke",
      "inflight",
      "after",
      "quiet",
    ];
const duration = 1400;
const cut = 310;
const retry = 480;

function fixture(kind, scenario) {
  const start = phased
    ? scenario
    : scenario === "failed"
      ? 140
      : scenario === "after"
        ? 970
        : 460;
  const end = phased
    ? start + 190
    : scenario === "short"
      ? 670
      : scenario === "after"
        ? 1340
        : 1100;
  const topic = kind === "price" ? "P42" : "shipping";
  const active = scenario !== "quiet";
  const edits = [];
  if (active && scenario !== "silent") edits.push([start, topic]);
  if (["other", "quiet"].includes(scenario)) edits.push([590, "P71"]);
  if (scenario === "overflow")
    edits.push([530, "P72"], [590, "P73"], [640, "P74"]);
  if (active) edits.push([end, topic]);
  return {
    kind,
    scenario,
    start: active ? start : null,
    end: active ? end : null,
    revoke: ["revoke", "inflight"].includes(scenario) ? 600 : null,
    interrupt: !["steady", "duplicate", "inflight"].includes(scenario),
    edits,
  };
}

// The browser receives no seller plan, outage times or event history.
async function buyer({ epoch, mode, index, revoke, duration, retry }) {
  const record = {
    messages: [],
    opens: [],
    errors: [],
    checks: [],
    saved: [],
    closed: null,
  };
  const now = () => Date.now() - epoch;
  const path = "/watch/" + index + "/" + mode;
  let source,
    running = false,
    dirty = false,
    highest = 0,
    finished = false;
  function close() {
    if (finished) return;
    finished = true;
    if (source) source.close();
    record.closed = now();
  }
  const allowed = () =>
    !finished && now() < duration && (revoke === null || now() < revoke);
  async function read(reason) {
    if (!allowed() || running) return;
    running = true;
    const check = { at: now(), reason };
    record.checks.push(check);
    const response = await fetch(path + "/quote/42", {
      cache: "no-store",
      credentials: "omit",
    });
    const body = await response.json();
    check.done = now();
    check.status = response.status;
    check.body = body;
    if (!response.ok) dirty = true;
    else {
      dirty = false;
      if (
        allowed() &&
        body.sku === 42 &&
        body.stock === 1 &&
        body.qty === 1 &&
        body.currency === "KRW" &&
        body.price + body.shipping - body.coupon === body.total &&
        body.total <= 100000 &&
        now() < body.until
      ) {
        record.saved.push([now(), body.total]);
        close();
      }
    }
    running = false;
  }
  const timers = [];
  function at(time, action) {
    timers.push(setTimeout(action, Math.max(0, time - now())));
  }
  if (revoke !== null) at(revoke, close);
  await read("enroll");
  if (mode.startsWith("poll")) {
    const interval = Number(mode.slice(4));
    for (let t = interval; t < duration; t += interval)
      at(t, () => read("poll"));
  } else {
    source = new EventSource(path + "/changes");
    source.onopen = () => {
      record.opens.push(now());
      if (
        record.opens.length > 1 &&
        (mode === "sync" || (["pending", "one", "two"].includes(mode) && dirty))
      )
        read("resume");
    };
    source.onerror = () => {
      const error = now();
      record.errors.push(error);
      const n = mode === "one" ? 1 : mode === "two" ? 2 : 0;
      for (let k = 1; k <= n; k++)
        at(error + (retry * k) / (n + 1), () => {
          if (source.readyState === EventSource.CONNECTING) read("gap");
        });
    };
    source.onmessage = (event) => {
      const id = Number(event.lastEventId);
      const keys = JSON.parse(event.data);
      record.messages.push([now(), id, keys]);
      if (!Number.isSafeInteger(id) || id <= highest) return;
      highest = id;
      if (keys.some((k) => ["P42", "shipping", "*"].includes(k)))
        read("signal");
    };
  }
  await new Promise((resolve) => at(duration, resolve));
  close();
  timers.forEach(clearTimeout);
  if (running) throw Error("Unexpected pending fetch at deadline");
  return record;
}

async function main() {
  const browser = await chromium.launch({
    headless: true,
    args: ["--disable-background-networking"],
  });
  let trial;
  const server = createServer((req, res) => {
    if (
      req.method !== "GET" ||
      req.headers.host !== "127.0.0.1:" + server.address().port ||
      "cookie" in req.headers ||
      "authorization" in req.headers
    ) {
      res.writeHead(400).end();
      return;
    }
    if (req.url === "/") {
      res
        .writeHead(200, {
          "Cache-Control": "no-store",
          "Content-Type": "text/html",
          "Content-Security-Policy": "default-src 'none'; connect-src 'self';",
        })
        .end("<title>local seller</title>");
      return;
    }
    const match = /^\/watch\/([0-9]+)\/([a-z0-9]+)\/(changes|quote\/42)$/.exec(
      req.url,
    );
    if (
      !match ||
      !trial ||
      +match[1] !== trial.index ||
      !modes.includes(match[2])
    ) {
      res.writeHead(404).end();
      return;
    }
    const state = trial,
      { spec, now } = state;
    const [, , mode, action] = match;
    const at = now();
    const lane = state.lanes[mode];
    if (action === "changes") {
      const cursor = req.headers["last-event-id"] ?? null;
      const conn = { at, cursor, frames: [] };
      lane.log.connections.push(conn);
      res.writeHead(200, {
        "Cache-Control": "no-store",
        "Content-Type": "text/event-stream",
        Connection: "keep-alive",
      });
      res.write("retry: " + retry + "\n\n");
      function send(id, keys) {
        const body = "id: " + id + "\ndata: " + JSON.stringify(keys) + "\n\n";
        conn.frames.push([now(), id, keys, Buffer.byteLength(body)]);
        res.write(body);
      }
      lane.stream = res;
      lane.send = send;
      res.on("close", () => {
        conn.closed = now();
        if (lane.stream === res) {
          lane.stream = null;
          lane.send = null;
        }
      });
      if (cursor === null) send(1, []);
      else {
        const missed = state.history.filter((x) => x.id > Number(cursor));
        if (missed.length) {
          const latest = missed[missed.length - 1];
          if (mode === "last") send(latest.id, [latest.key]);
          if (["delta", "pending", "one", "two"].includes(mode)) {
            send(
              latest.id,
              missed[0].id !== Number(cursor) + 1
                ? ["*"]
                : [...new Set(missed.map((x) => x.key))],
            );
          }
        }
      }
      return;
    }
    const valid = spec.start !== null && at >= spec.start && at < spec.end;
    const price = spec.kind === "price" && !valid ? 150000 : 100000;
    const shipping = spec.kind === "shipping" && !valid ? 15000 : 0;
    const status =
      spec.scenario === "failed" && at >= 0 && at < 250 ? 503 : 200;
    const body =
      status === 503
        ? { busy: true }
        : {
            sku: 42,
            stock: 1,
            qty: 1,
            currency: "KRW",
            price,
            shipping,
            coupon: 10000,
            total: price + shipping - 10000,
            until: valid ? spec.end : duration,
          };
    const entry = { at, status, body };
    lane.log.quotes.push(entry);
    const respond = () => {
      entry.done = now();
      res
        .writeHead(status, {
          "Cache-Control": "private, no-store",
          "Content-Type": "application/json",
        })
        .end(JSON.stringify(body));
    };
    if (spec.scenario === "inflight" && valid) setTimeout(respond, 250);
    else respond();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const origin = "http://127.0.0.1:" + server.address().port;
  const report = {
    browser: browser.version(),
    node: process.version,
    results: [],
  };
  try {
    const pages = await Promise.all(
      modes.map(async (mode) => {
        const page = await browser.newPage({ serviceWorkers: "block" });
        await page.goto(origin);
        return { mode, page };
      }),
    );
    for (const scenario of cases)
      for (const kind of ["price", "shipping"]) {
        const spec = fixture(kind, scenario);
        const index = report.results.length;
        const epoch = Date.now() + 180;
        const now = () => Date.now() - epoch;
        const lanes = Object.fromEntries(
          modes.map((m) => [m, { log: { connections: [], quotes: [] } }]),
        );
        const history = [];
        trial = { index, epoch, now, spec, lanes, history };
        const observed = [];
        const events = spec.edits.map(([t, key]) => [t, key]);
        if (spec.interrupt) events.push([cut, null]);
        events.sort((a, b) => a[0] - b[0]);
        const clock = (async () => {
          let id = 1;
          for (const [time, key] of events) {
            await sleep(Math.max(0, time - now()));
            observed.push([now(), key]);
            if (key === null) {
              for (const lane of Object.values(lanes))
                if (lane.stream) lane.stream.end();
            } else {
              id++;
              history.push({ id, key });
              if (history.length > 3) history.shift();
              for (const lane of Object.values(lanes))
                if (lane.send) {
                  lane.send(id, [key]);
                  if (scenario === "duplicate" && time === spec.start)
                    lane.send(id, [key]);
                }
            }
          }
        })();
        await Promise.all([
          clock,
          ...pages.map(async ({ page, mode }) => {
            lanes[mode].log.browser = await page.evaluate(buyer, {
              epoch,
              mode,
              index,
              revoke: spec.revoke,
              retry,
              duration,
            });
          }),
        ]);
        await sleep(45);
        for (const { mode } of pages)
          for (const conn of lanes[mode].log.connections)
            assert.ok(Number.isInteger(conn.closed));
        report.results.push({
          spec,
          observed,
          arms: Object.fromEntries(modes.map((m) => [m, lanes[m].log])),
        });
        console.error(
          index,
          kind,
          scenario,
          modes.map((m) => lanes[m].log.browser.saved.length).join(""),
        );
      }
    process.stdout.write(JSON.stringify(report) + "\n");
  } finally {
    await browser.close();
    server.close();
    server.closeAllConnections();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
