"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { setTimeout: delay } = require("node:timers/promises");
const { serve, feed } = require("../tools/rejoin_serve.cjs"),
  { run } = require("../tools/refill_agent.cjs"),
  { group } = require("../tools/refill.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const read = (file) => fs.readFileSync(path.resolve(__dirname, "..", file));
const digest = (body, encoding = "hex") => createHash("sha256").update(body).digest(encoding);
const raw = read("results/measured/refill-wire.json"),
  measured = JSON.parse(raw);
const matrix = [];
for (const n of [1, 5, 10, 25, 100]) {
  for (const problem of ["none", "one", "all"]) {
    for (const arm of ["separate", "shared", "repeat"]) {
      if (n === 100 && arm === "separate") continue; // 32 live clients per server.
      matrix.push({ n, problem, arm, sparse: false });
    }
  }
  if (n === 25)
    for (const arm of ["separate", "shared", "repeat"])
      matrix.push({ n, problem: "one", arm, sparse: true });
}

test("The archived Node experiment matches its plan, file pin and exact 45-case matrix", () => {
  assert.equal(digest(raw), "4fc082bc23259f1f42d3d32f11cfeae8e2553a7ef97f111e86081907b40778fa");
  assert.equal(measured.plan, digest(read("research/refill-wire-plan.ko.md")));
  assert.equal(measured.runtime, "v24.19.0");
  assert.equal(matrix.length, 45);
  assert.deepEqual(
    measured.cases.map(({ n, problem, arm, sparse }) => ({ n, problem, arm, sparse })),
    matrix,
  );
});

// Rebuild HTTP/1.1 messages for the pinned runtime, independently of the
// socket counters. Ephemeral ports have five digits and all dates are GMT.
const bytes = (s) => Buffer.byteLength(s);
const headers = (lines) => lines.join("\r\n") + "\r\n\r\n";
const chunk = (s) => bytes(s).toString(16) + "\r\n" + s + "\r\n";
const request = (route) =>
  headers([
    "GET " + route + " HTTP/1.1",
    "host: 127.0.0.1:45678",
    "connection: keep-alive",
    "Accept: text/event-stream",
    "Accept-Encoding: identity",
    "accept-language: *",
    "sec-fetch-mode: cors",
    "user-agent: node",
    "pragma: no-cache",
    "cache-control: no-cache",
  ]);
const start =
  headers([
    "HTTP/1.1 200 OK",
    "Cache-Control: no-store, no-transform",
    "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy: no-referrer",
    "X-Content-Type-Options: nosniff",
    "Content-Type: text/event-stream; charset=utf-8",
    "X-Accel-Buffering: no",
    "Date: Sun, 27 Dec 2026 06:00:00 GMT",
    "Connection: keep-alive",
    "Keep-Alive: timeout=5",
    "Transfer-Encoding: chunked",
  ]) + chunk("retry: 1000\n: open\n\n");
const finish = chunk("event: stop\ndata: stopped\n\n") + chunk("");
const data = (text) => "data: " + text + "\n\n";

function expected({ n, problem, arm, sparse }) {
  const ids = Array.from({ length: n }, (_, i) => "S" + String(i).padStart(3, "0"));
  const discounted = sparse ? [ids[0]] : ids;
  const rows = discounted.map((id) => [id, "97000", "100000"]);
  const time = 1800000000000;
  const full = (step, at, end) =>
    JSON.stringify(["meter-1", ["shop", "KR", "KRW", "winter"], 0, step, at, end, 2, rows]);
  const first = full(1, time, time + 950);
  const second = full(2, time + 995, time + 2995);
  const repeat = JSON.stringify([
    "next-1",
    2,
    time + 995,
    time + 2995,
    digest(first, "base64url"),
    null,
  ]);
  const links = [],
    reports = new Map(),
    calls = [];
  // Track every device's open watches. Only a quote failure triggers a new
  // request. A sparse discount leaves other watches waiting for merchant stop.
  for (const watches of arm === "separate" ? ids.map((id) => [id]) : [ids]) {
    let link = { messages: [first], waiting: false };
    links.push(link);
    const pending = new Set(watches);
    const retry = [];
    for (const id of discounted) {
      if (!pending.has(id)) continue;
      calls.push(id);
      if (problem === "all" || (problem === "one" && id === ids[0])) retry.push(id);
      else {
        reports.set(id, 1);
        pending.delete(id);
      }
    }
    if (retry.length) {
      if (arm === "repeat") link.messages.push(repeat);
      else {
        link = { messages: [second], waiting: false };
        links.push(link);
      }
      for (const id of retry) {
        calls.push(id);
        assert(!reports.has(id));
        reports.set(id, 2);
        pending.delete(id);
      }
    }
    link.waiting = pending.size > 0;
  }
  const messages = links.flatMap((link) => link.messages);
  const responses = links.map(
    (link) =>
      start + link.messages.map((s) => chunk(data(s))).join("") + (link.waiting ? finish : ""),
  );
  const get = bytes(request(arm === "repeat" ? "/twice" : "/offers")) * links.length;
  const response = bytes(responses.join(""));
  const count = (step) => Array.from(reports.values()).filter((v) => v === step).length;
  return {
    n,
    problem,
    arm,
    sparse,
    calls: calls.length,
    first: count(1),
    second: count(2),
    links: links.length,
    payload: messages.map(bytes).sort((a, b) => a - b),
    get,
    start: bytes(start) * links.length,
    sse: bytes(messages.map(data).join("")),
    framing: messages.reduce((sum, s) => sum + bytes(chunk(data(s))) - bytes(data(s)), 0),
    finish: links.filter((x) => x.waiting).length * bytes(finish),
    response,
    total: get + response,
  };
}

test("Each measured call, report, JSON body, chunk, header and stop byte follows from the traffic model", () => {
  assert.deepEqual(measured.cases, matrix.map(expected));
});

test("One repeat subscription checks current prices, rejects old carts and respects both limits", async (t) => {
  const source = feed(),
    attach = source.attach,
    routes = [],
    wire = [];
  source.attach = (res, twice) => {
    routes.push(res.req.url);
    const write = res.write.bind(res);
    res.write = (text, ...args) => {
      if (text.startsWith("data: ")) wire.push(JSON.parse(text.slice(6)));
      return write(text, ...args);
    };
    attach(res, twice);
  };
  const service = await serve({ source, port: 0, approved: true });
  const controller = new AbortController();
  t.after(async () => {
    controller.abort();
    await service.close();
  });
  const base = Date.now();
  const grants = ["A", "B", "C", "D", "E", "F"].map((item) => ({
    scope,
    format: "meter-1",
    depth: 2,
    registeredStep: 0,
    registeredAt: base - 1000,
    until: base + 10000,
    price: "110000",
    unitLimit: item === "E" ? "98000" : "97000",
    ceiling: "100000",
    approved: true,
    item,
    localId: "id" + item,
    maxAge: 3500,
    reserve: 20,
    maxChecks: 2,
  }));
  // All six items share one free shipping threshold of 98,000. Shipping
  // increases from 3,000 to 4,000, then returns to 3,000 on the final step.
  const snapshots = [
    [3000, 96000, 97000, 99000, 95000, 98000, 94000],
    [4000, 98000, 97000, 95000, 96000, 98000, 94000],
    [3000, 95000, 97000, 95000, 96000, 98000, 94000],
  ];
  function publish(step, observedAt, validUntil) {
    const [fee, ...prices] = snapshots[step - 1];
    const rows = prices.map((p, i) => [grants[i].item, String(p), String(p + (p < 98000 ? fee : 0))]);
    source.publish({ scope, step, depth: 2, observedAt, validUntil, rows });
  }
  const checks = [],
    reports = [],
    saved = [];
  const brief = (t) => [t.item, t.step, t.price, t.total];
  publish(1, base, base + 800);
  const runAgent = run({
    port: Number(new URL(service.url).port),
    grants,
    signal: controller.signal,
    recovery: "repeat",
    retries: 0,
    concurrency: 3,
    timeoutMs: 6000,
    save: (state) => saved.push(structuredClone(state)),
    quote: (task) => {
      checks.push(brief(task));
      if (task.step === 1) return null;
      // F's cart still quotes the earlier shipping fee. Its old total is
      // within budget, but must not be approved against this new observation.
      const total = task.item === "F" ? "97000" : task.total;
      return {
        ...scope,
        item: task.item,
        step: task.step,
        forTask: task,
        quantity: 1,
        available: true,
        price: task.price,
        total,
        extra: String(Number(total) - Number(task.price)),
        observedAt: Date.now(),
      };
    },
    report: (task) => reports.push(brief(task)),
  });
  async function update() {
    let end = base + 800;
    for (const step of [2, 3]) {
      while (Date.now() < end) await delay(end - Date.now());
      const now = Date.now();
      end = now + (step === 2 ? 800 : 3500);
      publish(step, now, end);
    }
  }
  await Promise.all([runAgent, update()]);
  assert.deepEqual(routes, ["/twice"]);
  assert.equal(wire.length, 3);
  assert.equal(wire[1][0], "next-1");
  assert.equal(wire[1][5][4], 4); // Only E still has exactly the same amounts.
  const approved = [
    ["C", 2, "95000", "99000"],
    ["D", 2, "96000", "100000"],
    ["E", 2, "98000", "98000"],
    ["A", 3, "95000", "98000"],
    ["B", 3, "97000", "100000"],
  ];
  const expectedChecks = [
    ["A", 1, "96000", "99000"],
    ["B", 1, "97000", "100000"],
    ["D", 1, "95000", "98000"],
    ["E", 1, "98000", "98000"],
    ["F", 1, "94000", "97000"],
    ["F", 2, "94000", "98000"],
    ...approved,
  ];
  assert.deepEqual(checks.sort(), expectedChecks.sort());
  assert.deepEqual(reports.sort(), approved.sort());
  assert(group(grants, saved.at(-1)).done());
});
