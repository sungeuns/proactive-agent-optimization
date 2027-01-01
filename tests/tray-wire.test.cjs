"use strict";
// Rebuild the measured messages independently of the socket counters, host
// callbacks and optional live WordPress harness. No store or sockets needed.
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto");
const read = (name) => fs.readFileSync(path.resolve(__dirname, "..", name));
const digest = (raw) => createHash("sha256").update(raw).digest("hex");
const raw = read("results/measured/tray-wire.json"),
  result = JSON.parse(raw);
const cases = ["five", "all", "changed"].flatMap((kind) =>
  [1, 5, 25].map((batchSize) => ({ kind, batchSize })),
);
const names = (prefix, n) => Array.from({ length: n }, (_, i) => prefix + i);
const skus = [...names("A", 5), ...names("B", 5), ...names("C", 15)];
const sale = [97000, 96000, 95000, 97000, 98000];
function cart(sku, fee) {
  const price = sale[skus.indexOf(sku) % sale.length];
  return [sku, String(price), String(price + (price < 100000 ? fee : 0))];
}
const publicRows = skus.map((s) => cart(s, 3000));
const approved = (kind) =>
  publicRows
    .slice(0, kind === "five" ? 5 : 25)
    .filter(
      ([, unit, total]) => Number(unit) < 110000 && Number(unit) <= 98000 && Number(total) <= 101000,
    );
function checks(kind, cap) {
  const batches = [];
  for (const [sku] of approved(kind)) {
    if (!batches.length || batches.at(-1)[1].length === cap) batches.push([1, []]);
    batches.at(-1)[1].push(sku);
  }
  return batches;
}
function reports(kind) {
  const hits = [];
  for (const [sku, quote, delivered] of approved(kind)) {
    const [, price, total] = cart(sku, kind === "changed" ? 6000 : 3000);
    if (price === quote && total === delivered && Number(total) <= 101000) hits.push([1, sku, total]);
  }
  return hits;
}

test("Two temporary stores ran all 18 trials in opposite sequences and placed no orders", () => {
  assert.equal(digest(raw), "f5c3de143cc087aa60f6cc7f05362658ea2459531b7618b8464806e28b2e6d95");
  assert.deepEqual(Object.keys(result).sort(), ["plan", "stores"]);
  assert.equal(result.plan, digest(read("research/tray-wire-plan.ko.md")));
  assert.equal(result.stores.length, 2);
  for (const [index, shop] of result.stores.entries()) {
    assert.deepEqual(Object.keys(shop).sort(), ["cases", "orders", "reverse", "versions"]);
    assert.equal(shop.reverse, index === 1);
    assert.equal(shop.orders, 0);
    assert.equal(shop.versions.timezone, "Asia/Seoul");
    assert.deepEqual(shop.versions, result.stores[0].versions);
    assert.deepEqual(
      shop.cases.map(({ kind, batchSize }) => ({ kind, batchSize })),
      index === 0 ? cases : cases.toReversed(),
    );
  }
});

test("Only approved carts are checked once, and only still-matching prices and shipping are reported", () => {
  // Five updated carts still meet both user limits exactly or better. Only an
  // exact comparison with the public quote rules out all five stale results.
  const affordable = skus.filter((sku) => Number(cart(sku, 6000)[2]) <= 101000);
  assert.deepEqual(affordable, ["A2", "B2", "C2", "C7", "C12"]);
  for (const shop of result.stores)
    for (const trial of shop.cases) {
      const { kind, batchSize } = trial;
      assert.equal(trial.loss, "none");
      assert.equal(trial.retry, false);
      assert.equal(trial.cartCount, approved(kind).length);
      assert.deepEqual(trial.checks, checks(kind, batchSize));
      assert.deepEqual(trial.reports, reports(kind));
      assert.equal(trial.reports.length, kind === "changed" ? 0 : kind === "five" ? 5 : 25);
      assert.equal(new Set(trial.reports.map(([, sku]) => sku)).size, trial.reports.length);
    }
});

// Replace transient values with equal-length five-digit ports, 13-digit
// timestamps and a 22-character placeholder for each one-use request ID.
const bytes = (s) => Buffer.byteLength(s);
const header = (lines) => lines.join("\r\n") + "\r\n\r\n";
const chunk = (text) => bytes(text).toString(16) + "\r\n" + text + "\r\n";
const date = "Date: Sun, 27 Dec 2026 06:00:00 GMT";
const keep = ["Connection: keep-alive", "Keep-Alive: timeout=5"];
const host = "127.0.0.1:45678";
const time = 1800000000000;
const request = header([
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
const packet = JSON.stringify([
  "meter-1",
  ["shop", "KR", "KRW", "winter"],
  0,
  1,
  time,
  time + 14000,
  2,
  publicRows,
]);
// The agent aborts the one connection when its approved checks are exhausted.
// The merchant never sends a stop event or a terminating zero-length chunk.
const response =
  header([
    "HTTP/1.1 200 OK",
    "Cache-Control: no-store, no-transform",
    "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy: no-referrer",
    "X-Content-Type-Options: nosniff",
    "Content-Type: text/event-stream; charset=utf-8",
    "X-Accel-Buffering: no",
    date,
    ...keep,
    "Transfer-Encoding: chunked",
  ]) +
  chunk("retry: 1000\n: open\n\n") +
  chunk("data: " + packet + "\n\n");

function privateTraffic(items, kind, reuse) {
  const id = "x".repeat(22);
  const query = JSON.stringify(["cart-1", id, items]);
  const answer = JSON.stringify([
    "cart-1",
    id,
    time,
    items.map((id) => cart(id, kind === "changed" ? 6000 : 3000)),
  ]);
  const post =
    header([
      "POST /checks HTTP/1.1",
      "Content-Type: application/json",
      "Content-Length: " + bytes(query),
      "Host: " + host,
      "Connection: keep-alive",
    ]) + query;
  const reply =
    header([
      "HTTP/1.1 200 OK",
      "Content-Type: application/json",
      "Content-Length: " + bytes(answer),
      "Cache-Control: private, no-store",
      date,
      ...keep,
    ]) + answer;
  return {
    count: items.length,
    reuse,
    request: bytes(post),
    response: bytes(reply),
    sent: bytes(query),
    received: bytes(answer),
  };
}

test("All 25 advertised rows remain public, including the five-approval and later shipping-change trials", () => {
  for (const shop of result.stores)
    for (const row of shop.cases) {
      assert.equal(row.publicRequest, bytes(request));
      assert.equal(row.publicResponse, bytes(response));
    }
});

test("Each private request and response, socket reuse flag and combined HTTP total match the serialized messages", () => {
  for (const shop of result.stores)
    for (const row of shop.cases) {
      const ledger = checks(row.kind, row.batchSize).map(([, items], i) =>
        privateTraffic(items, row.kind, i > 0),
      );
      assert.deepEqual(row.wire, ledger);
      const privateBytes = ledger.reduce((sum, x) => sum + x.request + x.response, 0);
      assert.equal(row.privateBytes, privateBytes);
      assert.equal(row.total, privateBytes + bytes(request) + bytes(response));
    }
});

test("Sequential store timings fit the reported first and last candidates within the observation", () => {
  for (const shop of result.stores)
    for (const trial of shop.cases) {
      const { storeMs, firstMs, lastMs, elapsedMs } = trial.timing;
      assert.equal(storeMs.length, checks(trial.kind, trial.batchSize).length);
      assert(storeMs.every((t) => Number.isFinite(t) && t > 0));
      assert(Number.isInteger(elapsedMs) && elapsedMs > 0 && elapsedMs < 14000);
      const total = storeMs.reduce((a, b) => a + b, 0);
      // Node rounds the elapsed clocks to ms; Python rounds each store call
      // to 0.001 ms. Absolute timings are not interchangeable across stores.
      const rounding = 0.5 + 0.0005 * storeMs.length;
      assert(total <= elapsedMs + rounding);
      if (!reports(trial.kind).length) {
        assert.equal(firstMs, null);
        assert.equal(lastMs, null);
        continue;
      }
      assert(Number.isInteger(firstMs) && Number.isInteger(lastMs));
      assert(0 < firstMs && firstMs <= lastMs && lastMs <= elapsedMs);
      assert(storeMs[0] <= firstMs + rounding);
      assert(total <= lastMs + rounding);
      assert(total - storeMs[0] <= lastMs - firstMs + rounding + 0.5);
    }
});
