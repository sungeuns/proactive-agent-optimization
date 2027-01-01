"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-planned.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-planned.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "a6be223bdabe7b83eb86ccfcf4f2b24b3fb67e6fad02323bfc57a02f5df84266",
);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|localStorage|serviceWorker|Notification/i,
);
const records = JSON.parse(
  html.match(/<script id="records"[^>]*>([^]*?)<\/script>/)[1],
);
const data = JSON.parse(raw);
assert.equal(records.length, 2);
for (const [i, r] of records.entries()) {
  const shop = data.shops[i];
  assert.equal(r.zone, shop.versions.timezone);
  const stats = data.summary.by_zone[r.zone];
  assert.deepEqual(r.truth, stats.truth);
  assert.deepEqual(r.policies, stats.policies);
  assert.equal(r.steps.length, 8);
  for (const [j, s] of r.steps.entries()) {
    const guest = shop.steps[j][1];
    assert.equal(Date.parse(s.local), guest.end);
    assert.equal(s.offset, guest.end - 1000 * r.first);
    for (const [k, [sku, state, , desc, ld, store]] of guest.body.entries()) {
      const it = s.items[k],
        product = data.fragments[ld],
        o = product.offers[0],
        api = data.fragments[store];
      assert.equal(sku, "PL-" + (101 + k));
      assert.equal(it.html, data.fragments[desc]);
      assert.equal(it.text, product.description ?? "");
      assert.equal(it.price, api.prices.price);
      assert.equal(it.sale, api.prices.sale_price);
      assert.equal(it.active, api.on_sale);
      assert.equal(it.from, o.validFrom ?? null);
      assert.equal(it.end, o.validThrough ?? null);
      assert.equal(it.day, o.priceValidUntil);
      assert.deepEqual(
        it.saved?.map((x) => Date.parse(x) / 1000) ?? null,
        state[3] ? state.slice(3, 5) : null,
      );
    }
  }
}
console.log("96 records OK");
async function run() {
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch {
    chromium = require("playwright-core").chromium;
  }
  const browser = await chromium.launch({
    executablePath: process.env.OW_CHROMIUM || undefined,
  });
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" }),
      requests = [],
      errors = [],
      url = pathToFileURL(file).href;
    page.on("request", (r) => requests.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(5000);
    await page.goto(url);
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate((records) => {
        const el = (id) => document.getElementById(id),
          set = (id, value) => {
            el(id).value = value;
            el(id).dispatchEvent(new Event("change"));
          },
          eq = (a, b) => {
            if (a !== b) throw Error(innerWidth + " " + a + " != " + b);
          },
          show = (id, val) => eq(el(id).textContent, val);
        document.querySelectorAll("details").forEach((d) => (d.open = true));
        for (const [i, shop] of records.entries()) {
          set("zone", i);
          for (const [j, s] of shop.steps.entries()) {
            el("tabs").children[j].click();
            for (const [n, it] of s.items.entries()) {
              set("sku", n);
              show("tag", it.label);
              show("message", it.text || "작성한 예고가 없습니다.");
              show("active", it.active ? "할인 중" : "정상가");
              show("unit", Number(it.price).toLocaleString("ko-KR") + "원");
              show("sale", Number(it.sale).toLocaleString("ko-KR") + "원");
              show("from", it.from || "없음");
              show("end", it.end || "없음");
              eq(document.documentElement.scrollWidth, innerWidth);
            }
          }
          for (const [name, p] of Object.entries(shop.policies)) {
            set("policy", name);
            show("hit", p.hit + " / 4");
            for (const k of ["wrong", "hit", "miss"])
              eq(el("map").querySelectorAll("button." + k).length, p[k]);
            for (const k of ["wrong", "checks", "miss"]) show(k, p[k] + "건");
            const buttons = el("map").querySelectorAll("button");
            eq(buttons.length, 12);
            buttons.forEach((b, n) => {
              b.click();
              eq(el("sku").value, String(n % 6));
              eq(
                el("tabs").children[n < 6 ? 4 : 6].getAttribute("aria-pressed"),
                "true",
              );
            });
            eq(document.documentElement.scrollWidth, innerWidth);
          }
        }
      }, records);
      console.log(width, "OK");
    }
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
