"use strict";
// Reconstruct the four agent-facing totals from individual HTTPS records.
// --data-only exercises all connection counts without opening a browser.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-quote.ko.html");
const html = fs.readFileSync(file, "utf8");
function embedded(id) {
  const part = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(part, id);
  return part[1];
}
function measured(name) {
  return JSON.parse(
    fs.readFileSync(
      path.join(root, "results", "measured", "catch-renew-" + name + ".json"),
      "utf8",
    ),
  );
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|img|iframe|link)\s|<script[^>]*\ssrc=|\bfetch\(|\bWebSocket\(/i,
);
const model = vm.runInNewContext(
  embedded("model") + "\nestimate",
  Object.create(null),
  { timeout: 1000 },
);
const data = JSON.parse(embedded("observed"));
const original = measured("cart");
const fee = measured("cart-hint");
const relay = measured("relay-cost").rows.filter(
  (r) => r.mode === "shared" && r.profiles === 100,
);
assert.equal(relay.length, 3);
assert.equal(fee.public.length, 3);
const sum = (list, fn = (x) => x) => list.reduce((n, x) => n + fn(x), 0);
const plain = sum(relay, (r) => r.rx + r.tx),
  published = sum(fee.public, (r) => r.traffic.rx + r.traffic.tx);
assert.equal(plain, 18474);
assert.equal(published, 18535);
const total = (r) => r.public + r.setup + r.wire;
function cart(source, publicBytes) {
  const rows = source.rows,
    calls = rows.flatMap((r) => r[9]);
  assert.equal(calls.length, rows.length * 3);
  assert.equal(source.requests, calls.length);
  assert.equal(source.guests, rows.length);
  assert.equal(source.before + source.after, 0);
  for (const row of rows) {
    assert.deepEqual(
      row[9].map((r) => r[0]),
      [200, 200, 201],
    );
    assert.equal(row[4] + row[5], row[6]);
  }
  return {
    public: publicBytes,
    setup: sum(rows, (r) => r[7] + r[8]),
    connections: rows.filter((r) => r[7] > 0).length,
    wire: sum(calls, (c) => c[5] + c[6]),
    checks: rows.length,
    requests: calls.length,
    calls: source.requests,
    internal: null,
  };
}
function quote(source, prior, base) {
  const { summary, rows } = source;
  assert.equal(summary.orders, 0);
  assert.equal(summary.errors, 0);
  assert.equal(summary.success, base.checks);
  assert.equal(summary.guests, base.checks);
  assert.equal(summary.baseline, total(base));
  assert.equal(summary.public, base.public);
  assert.equal(rows.length, prior.rows.length);
  for (const [i, row] of rows.entries()) {
    assert.deepEqual(row.slice(0, 7), prior.rows[i].slice(0, 7));
    assert.equal(row[7], 200);
    assert.equal(row[11].length, 3);
    assert.equal(!!row[8][0], !!prior.rows[i][7]);
  }
  for (const control of ["expired", "mismatch"])
    assert.equal(source.controls[control].held, true);
  const calls = rows.flatMap((r) => r[11]);
  const result = {
    public: base.public,
    setup: sum(rows, (r) => sum(r[8])),
    connections: rows.filter((r) => r[8][0] > 0).length,
    wire: sum(rows, (r) => r[9][4] + r[9][5]),
    checks: rows.length,
    requests: rows.length,
    calls: calls.length,
    internal: sum(calls, (c) => sum(c.slice(0, 4))),
  };
  assert.equal(result.calls, summary.internal_requests);
  assert.equal(result.internal, summary.internal_bytes);
  assert.equal(result.setup, summary.handshake);
  assert.equal(result.connections, summary.connections);
  assert.equal(result.checks, summary.checks);
  assert.equal(result.setup + result.wire, summary.tls);
  assert.equal(total(result), summary.total);
  return result;
}
const cartAll = cart(original, plain),
  cartFee = cart(fee.private, published);
const reconstructed = {
  cart: cartAll,
  cartFee,
  quoteAll: quote(measured("quote-all"), original, cartAll),
  quote: quote(measured("quote"), fee.private, cartFee),
};
assert.deepEqual(data, reconstructed);
assert.equal(total(data.cart), 3667485);
assert.equal(total(data.cartFee), 1197721);
assert.equal(data.cart.checks, 519);
assert.equal(data.cart.connections, 94);
assert.equal(data.cartFee.checks, 168);
assert.equal(data.cartFee.connections, 30);
const caps = [100000, 94500, 94700, 94000, 95000];
const within = original.rows.filter((r) => r[6] <= caps[r[2] % caps.length]);
assert.deepEqual(
  within.map((r) => r.slice(0, 7)),
  fee.private.rows.map((r) => r.slice(0, 7)),
);
const fmt = (n) => n.toLocaleString("ko-KR"),
  B = (n) => fmt(n) + " B";
const jobs = [];
let cases = 0;
for (const [kind, r] of Object.entries(reconstructed)) {
  const costs = Array.from({ length: r.checks + 1 }, (_, n) =>
    Math.round(n * (r.setup / r.connections)),
  );
  for (const reference of ["cart", "cartFee"])
    for (const factor of [3, 10, 100]) {
      const base = total(reconstructed[reference]);
      const limit = Math.trunc(base / factor);
      const left = limit - r.public - r.wire;
      const ceiling = costs.findLastIndex((fee) => fee <= left);
      const values = [];
      for (const [n, setup] of costs.entries()) {
        const result = model(data, kind, reference, factor, n);
        const { fields, over, stacks } = result;
        const spent = r.public + r.wire + setup;
        const room = limit - r.public - setup;
        const isOver = spent * factor > base;
        assert.equal(result.ceiling, ceiling);
        assert.equal(over, isOver);
        assert.equal(fields.amount, B(spent));
        assert.equal(fields.publicCost, B(r.public));
        assert.equal(fields.setupCost, B(setup));
        assert.equal(fields.wireCost, B(r.wire));
        assert.equal(fields.count, fmt(n) + "개");
        assert.equal(
          fields.flag,
          n === r.connections ? "실측 합계" : "연결 수 추정",
        );
        assert.equal(
          fields.limit,
          "기준 " + B(base) + " · 목표 " + B(limit) + " 이하",
        );
        assert.equal(fields.ratio, (base / spent).toFixed(2) + "배");
        assert.ok(fields.verdict.includes(B(Math.abs(limit - spent))));
        assert.ok(fields.verdict.includes(isOver ? "목표 초과" : "목표 달성"));
        assert.ok(
          fields.budget.includes(
            B(room < 0 ? -room : Math.trunc(room / r.checks)),
          ),
        );
        assert.ok(
          fields.budget.includes((r.wire / r.checks).toFixed(1) + " B"),
        );
        if (ceiling < 0) {
          assert.ok(fields.threshold.includes(B(-left)));
          assert.ok(
            fields.threshold.includes(
              (base / (r.public + r.wire)).toFixed(2) + "배",
            ),
          );
        } else if (ceiling === r.checks)
          assert.ok(
            fields.threshold.includes("매번") ||
              fields.threshold.includes("검산마다"),
          );
        else assert.ok(fields.threshold.includes(fmt(ceiling) + "개"));
        assert.equal(fields.client, fmt(r.requests) + "회");
        assert.equal(fields.calls, fmt(r.calls) + "회");
        assert.ok(fields.footprint.includes(fmt(r.checks) + "건"));
        assert.ok(fields.footprint.includes("168건"));
        if (r.internal === null) assert.ok(fields.inside.includes("측정하지"));
        else assert.ok(fields.inside.includes(B(r.internal)));
        const pair =
          r.checks === 168
            ? [data.cartFee, data.quote]
            : [data.cart, data.quoteAll];
        assert.ok(
          fields.comparison.includes(
            (total(pair[0]) / total(pair[1])).toFixed(2) + "배",
          ),
        );
        const feePair =
          r.internal === null
            ? [data.cart, data.cartFee]
            : [data.quoteAll, data.quote];
        assert.ok(
          fields.screening.includes(
            (total(feePair[0]) / total(feePair[1])).toFixed(2) + "배",
          ),
        );
        for (const [k, v] of Object.entries({
          public: r.public,
          wire: r.wire,
          setup,
        }))
          assert.ok(Math.abs(stacks[k] * spent - v) < 1e-7);
        assert.ok(!JSON.stringify(fields).match(/undefined|NaN|Infinity/));
        values.push([
          fields.amount,
          fields.ratio,
          fields.verdict,
          fields.setupCost,
          fields.budget,
        ]);
        cases++;
      }
      const probes = [
        ...new Set(
          [0, r.checks, r.connections, ceiling, ceiling + 1].filter(
            (n) => n >= 0 && n <= r.checks,
          ),
        ),
      ].map((n) => ({ n, ...model(data, kind, reference, factor, n) }));
      jobs.push({ kind, reference, factor, ceiling, values, probes });
    }
}
assert.equal(cases, 8268);
assert.equal(jobs.length, 24);
assert.equal(model(data, "cartFee", "cart", 10, 30).ceiling, -1);
assert.equal(total(data.quote), 235951);
assert.equal(data.quote.public, 18535);
assert.equal(data.quote.calls, 504);
assert.equal(data.quote.internal, 1028598);
assert.equal(model(data, "quote", "cart", 10, 30).ceiling, 58);
assert.equal(model(data, "quote", "cartFee", 10, 30).ceiling, 4);
assert.equal(model(data, "quote", "cart", 10, 30).fields.ratio, "15.54배");
assert.equal(model(data, "quote", "cartFee", 10, 30).fields.ratio, "5.08배");
assert.equal(model(data, "quote", "cart", 100, 0).fields.amount, "98,971 B");
assert.equal(model(data, "quote", "cart", 100, 0).over, true);
console.log(
  "PASS four measured TLS totals, 168 retained, 24 comparisons and",
  cases,
  "connection budgets",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true });
    page.setDefaultTimeout(10000);
    const errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("request", (req) => requests.push(req.url()));
    await page.goto(url);
    assert.equal(await page.locator("#reference").inputValue(), "cart");
    assert.equal(await page.locator("#factor").inputValue(), "10");
    assert.equal(
      await page.locator("#amount").textContent(),
      B(total(data.quote)),
    );
    for (const [kind, r] of Object.entries(data)) {
      const card = page.locator("#" + kind);
      assert.equal(await card.locator("strong").textContent(), B(total(r)));
      await card.click();
      assert.equal(await card.getAttribute("aria-pressed"), "true");
      for (const [id, n] of [
        ["cold", r.checks],
        ["warm", 0],
        ["measured", r.connections],
      ]) {
        await page.locator("#" + id).click();
        assert.equal(
          await page.locator("#connections").inputValue(),
          String(n),
        );
        assert.equal(
          await page.locator("#flag").textContent(),
          n === r.connections ? "실측 합계" : "연결 수 추정",
        );
      }
    }
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 980 });
      const issues = await page.evaluate(
        ({ jobs, full }) => {
          const el = (id) => document.getElementById(id);
          const failed = [];
          const range = el("connections");
          function set(n) {
            range.value = String(n);
            range.dispatchEvent(new Event("input"));
          }
          for (const {
            kind,
            reference,
            factor,
            ceiling,
            values,
            probes,
          } of jobs) {
            const fail = (reason) => {
              if (failed.length < 8)
                failed.push([kind, reference, factor, range.value, reason]);
            };
            el(kind).click();
            if (
              el(kind).getAttribute("aria-pressed") !== "true" ||
              document.querySelectorAll(".card[aria-pressed=true]").length !== 1
            )
              fail("active");
            for (const [key, val] of [
              ["reference", reference],
              ["factor", factor],
            ]) {
              el(key).value = String(val);
              el(key).dispatchEvent(new Event("change"));
            }
            if (Number(range.max) !== values.length - 1) fail("connection max");
            if (full)
              for (let i = 0; i < values.length; i++) {
                set(i);
                const fields = [
                  "amount",
                  "ratio",
                  "verdict",
                  "setupCost",
                  "budget",
                ];
                for (let j = 0; j < fields.length; j++)
                  if (el(fields[j]).textContent !== values[i][j])
                    fail(fields[j]);
              }
            for (const probe of probes) {
              set(probe.n);
              for (const [key, val] of Object.entries(probe.fields))
                if (el(key).textContent !== val) fail(key);
              if (el("verdict").classList.contains("over") !== probe.over)
                fail("status");
              for (const [key, pct] of Object.entries(probe.stacks)) {
                const actual = parseFloat(el("bar-" + key).style.width);
                if (
                  !Number.isFinite(actual) ||
                  Math.abs(actual - pct * 100) > 0.001
                )
                  fail("stack");
              }
              if (document.documentElement.scrollWidth > window.innerWidth)
                fail("overflow");
            }
            if (ceiling >= 0 && ceiling < values.length - 1) {
              set(ceiling + 1);
              if (
                el("jump").hidden ||
                !el("verdict").classList.contains("over")
              )
                fail("above");
              el("jump").click();
              if (
                Number(range.value) !== ceiling ||
                el("verdict").classList.contains("over")
              )
                fail("threshold");
            }
          }
          return failed;
        },
        { jobs, full: width === 1440 || width === 320 },
      );
      assert.deepEqual(
        issues,
        [],
        "viewport " + width + " " + JSON.stringify(issues),
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "all budgets at 320 and 1440px, five breakpoint probes",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
