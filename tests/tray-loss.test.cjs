"use strict";
// Offline oracle: rebuild the complete HTTP exchange from the five source
// receipts. Timestamps, private request IDs and ports use same-length values.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { verify, normalize } = require("../optional/tray_loss.cjs");
const raw = fs.readFileSync(require.resolve("../results/measured/tray-loss.json"));
const data = JSON.parse(raw);
const fixture = require("../examples/rejoin/offers.json")[1];
const receipts = Array.from({ length: 25 }, (_, i) => {
  const q = fixture.carts["A" + (i % 5)];
  assert.equal(q.status, "ready");
  return ["S" + String(i).padStart(3, "0"), String(q.total - q.shipping), String(q.total)];
});
const key = (cap, loss, retry) =>
  data.cases.find((x) => x.batchSize === cap && x.loss === loss && x.retry === retry);
const caps = [1, 5, 10, 25];
function expected(row) {
  const first = [];
  for (const r of receipts) {
    if (!first.length || first.at(-1).length === row.batchSize) first.push([]);
    first.at(-1).push(r);
  }
  const missing = row.loss === "none" ? [] : row.loss === "batch" ? first[0] : [first[0][0]];
  const retry = row.retry ? missing : [];
  const reports = [
    ...receipts.filter((r) => !missing.includes(r)).map(([sku, , total]) => [1, sku, total]),
    ...retry.map(([sku, , total]) => [2, sku, total]),
  ];
  const checks = first.map((batch) => [1, batch.map((x) => x[0])]);
  if (retry.length) checks.push([2, retry.map((x) => x[0])]);
  return { checks, reports };
}

test("Pinned plan, source and all twenty loss controls have no host timing samples", () => {
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "df01fdb789802615f29e0bde4314ff72b85e71762cd9b3f6d2718c07249a6c26",
  );
  verify(data);
  assert.equal(data.duration, 1600);
  assert.equal(data.orders, 0);
  assert.equal(data.cases.length, 20);
  for (const cap of caps) {
    assert(key(cap, "none", false));
    for (const value of ["batch", "item"])
      for (const retry of [false, true]) assert(key(cap, value, retry));
  }
  for (const r of data.cases) assert(!Object.hasOwn(r, "timing"));
});
test("Only affected items get second cart appointments and each eligible amount is reported once", () => {
  for (const row of data.cases) {
    const { checks, reports } = expected(row);
    assert.deepEqual(row.checks, checks);
    assert.deepEqual(row.reports, reports);
    assert.deepEqual(
      row.byStep,
      [1, 2].map((n) => reports.filter((x) => x[0] === n).length),
    );
    assert.equal(new Set(row.reports.map((r) => r[1])).size, row.reports.length);
    assert.equal(
      row.cartCount,
      checks.reduce((n, [, items]) => n + items.length, 0),
    );
    if (row.retry) assert.equal(row.reports.length, 25);
  }
});
const bytes = (x) => Buffer.byteLength(x);
const header = (lines) => lines.join("\r\n") + "\r\n\r\n";
const chunk = (body) => bytes(body).toString(16) + "\r\n" + body + "\r\n";
const host = "127.0.0.1:45000",
  now = 1800000000000;
const keep = [
  "Date: Sun, 27 Dec 2026 06:00:00 GMT",
  "Connection: keep-alive",
  "Keep-Alive: timeout=5",
];
const get = header([
  "GET /twice HTTP/1.1",
  "host: " + host,
  "connection: keep-alive",
  "Accept: text/event-stream",
  "Accept-Encoding: identity",
  "accept-language: *",
  "sec-fetch-mode: cors",
  "user-agent: node",
  "pragma: no-cache",
  "cache-control: no-cache",
]);
const response =
  header([
    "HTTP/1.1 200 OK",
    "Cache-Control: no-store, no-transform",
    "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy: no-referrer",
    "X-Content-Type-Options: nosniff",
    "Content-Type: text/event-stream; charset=utf-8",
    "X-Accel-Buffering: no",
    ...keep,
    "Transfer-Encoding: chunked",
  ]) + chunk("retry: 1000\n: open\n\n");
const initial = JSON.stringify([
  "meter-1",
  ["shop", "KR", "KRW", "winter"],
  0,
  1,
  now,
  now + 1600,
  2,
  receipts,
]);
const repeat = JSON.stringify([
  "next-1",
  2,
  now + 1600,
  now + 3200,
  createHash("sha256").update(initial).digest("base64url"),
  null,
]);
function packet(items, reuse) {
  const token = "i".repeat(22);
  const query = JSON.stringify(["cart-1", token, items]);
  const reply = JSON.stringify([
    "cart-1",
    token,
    now,
    items.map((sku) => receipts.find((r) => r[0] === sku)),
  ]);
  const post =
    header([
      "POST /checks HTTP/1.1",
      "Content-Type: application/json",
      "Content-Length: " + bytes(query),
      "Host: " + host,
      "Connection: keep-alive",
    ]) + query;
  const answer =
    header([
      "HTTP/1.1 200 OK",
      "Content-Type: application/json",
      "Content-Length: " + bytes(reply),
      "Cache-Control: private, no-store",
      ...keep,
    ]) + reply;
  return {
    count: items.length,
    reuse,
    request: bytes(post),
    response: bytes(answer),
    sent: bytes(query),
    received: bytes(reply),
  };
}

test("Reconstruct each request, response and keepalive reuse, including discarded successful replies", () => {
  for (const row of data.cases) {
    const { checks } = expected(row);
    const wire = checks.map(([, items], i) => packet(items, i > 0));
    const privateBytes = wire.reduce((sum, x) => sum + x.request + x.response, 0);
    const publicResponse = bytes(
      response +
        chunk("data: " + initial + "\n\n") +
        (row.retry ? chunk("data: " + repeat + "\n\n") : ""),
    );
    assert.deepEqual(row.wire, wire);
    assert.equal(row.privateBytes, privateBytes);
    assert.equal(row.publicRequest, bytes(get));
    assert.equal(row.publicResponse, publicResponse);
    assert.equal(row.total, bytes(get) + publicResponse + privateBytes);
  }
});
test("Losing the entire first reply costs more work than dropping only its first item", () => {
  for (const cap of caps) {
    const full = key(cap, "batch", true),
      one = key(cap, "item", true),
      base = key(cap, "none", false);
    for (const loss of ["batch", "item"]) {
      const paid = key(cap, loss, false);
      assert.equal(paid.total, base.total);
      assert.deepEqual(paid.wire, base.wire);
    }
    assert.deepEqual(full.byStep, [25 - cap, cap]);
    assert.equal(full.cartCount - one.cartCount, cap - 1);
    assert.equal(full.total > one.total, cap > 1);
    assert.equal(full.total - base.total, 105 + base.wire[0].request + base.wire[0].response);
  }
});
test("Reject inconsistent first or last reporting phase, invalid totals and duplicate candidates", () => {
  const check = (row, firstMs, lastMs, elapsedMs) =>
    normalize({ ...row, timing: { firstMs, lastMs, elapsedMs } });
  const small = key(5, "batch", true),
    large = key(25, "batch", true),
    none = key(25, "batch", false);
  assert.deepEqual(check(small, 10, 1608, 1610), small);
  assert.deepEqual(check(large, 1602, 1610, 1611), large);
  assert.deepEqual(check(none, null, null, 3), none);
  assert.throws(() => check(small, 10, 30, 1610));
  assert.throws(() => check(large, 16, 1610, 1611));
  assert.throws(() => check(none, 1, 1, 2));
  assert.throws(() => check(large, 1602, 3201, 3202));
  for (const field of ["total", "cartCount", "privateBytes", "publicResponse"]) {
    const copy = structuredClone(data);
    copy.cases[0][field]++;
    assert.throws(() => verify(copy));
  }
  const copy = structuredClone(data);
  copy.cases[0].reports[1] = copy.cases[0].reports[0];
  assert.throws(() => verify(copy));
});
