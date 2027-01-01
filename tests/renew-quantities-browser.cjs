"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-quantities.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-quantities.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "9596711b7e9baa8f9aa00812cfba98c8754e98752dd1a63d03e76721ed41b7d9",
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
assert.deepEqual(records.summary, data.summary);
assert.equal(records.rows.length, 32);
let n = 0;
for (const [i, r] of records.rows.entries()) {
  const v = data.raw.rows[i],
    api = v.api;
  assert.equal(r.mode, v.config.mode);
  assert.equal(r.stock, v.config.count);
  assert.equal(r.hidden, !!v.config.format);
  assert.equal(r.offer, v.offers[0].availability.split("/").pop());
  const max = v.html.match(/max="(\d+)"/);
  assert.equal(
    r.html,
    v.html.includes('name="quantity"') ? (max ? Number(max[1]) : null) : 0,
  );
  assert.equal(r.max, api.add_to_cart.maximum);
  assert.equal(r.inStock, api.is_in_stock);
  assert.equal(r.backorder, api.is_on_backorder);
  assert.equal(r.low, api.low_stock_remaining);
  assert.equal(r.text, api.stock_availability.text);
  assert.equal(r.carts.length, v.carts.length);
  for (const [j, c] of r.carts.entries()) {
    const t = v.carts[j],
      a = t.result,
      decision = data.decisions[n++];
    assert.equal(t.q, 1 + (j % 3));
    assert.equal(t.prior, Number(j >= 3));
    const out =
      a.status !== 201
        ? "refused"
        : a.quantity !== t.q + t.prior
          ? "changed"
          : a.wait
            ? "waiting"
            : "exact";
    assert.equal(decision.outcome, out);
    assert.deepEqual(c, {
      status: a.status,
      qty: a.quantity ?? null,
      badge: a.badge ?? null,
      error: a.error ?? null,
      out,
    });
  }
}
assert.equal(n, 180);
console.log("32 store states, 180 guest carts, 9 groups OK");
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
        document.querySelector("details").open = true;
        const fit = () => eq(document.documentElement.scrollWidth, innerWidth);
        let count = 0;
        for (const mode of ["no", "single", "yes", "notify"]) {
          set("mode", mode);
          for (const hidden of [false, true]) {
            set("hide", Number(hidden));
            const states = records.rows.filter(
              (s) => s.mode === mode && s.hidden === hidden,
            );
            for (const prior of [0, 1]) {
              set("prior", prior);
              for (const [i, s] of states.entries()) {
                for (const q of [1, 2, 3]) {
                  const cell =
                      el("map").querySelectorAll("button")[i * 3 + q - 1],
                    c = s.carts[prior * 3 + q - 1];
                  eq(cell.disabled, !c);
                  if (!c) continue;
                  eq(cell.className, c.out);
                  cell.click();
                  count++;
                  eq(
                    el("map").querySelectorAll('[aria-pressed="true"]').length,
                    1,
                  );
                  show(
                    "want",
                    "재고 " +
                      s.stock +
                      "개 · 기존 " +
                      prior +
                      "개 + 요청 " +
                      q +
                      "개",
                  );
                  show("offer", s.offer);
                  show(
                    "apiMax",
                    s.max + " · " + (s.inStock ? "판매 중" : "품절"),
                  );
                  show(
                    "htmlMax",
                    s.html === 0
                      ? "양식 없음"
                      : s.html === null
                        ? "상한 미표시"
                        : s.html + "개",
                  );
                  show(
                    "badge",
                    c.badge === null ? "해당 없음" : c.badge ? "표시" : "없음",
                  );
                  show(
                    "reply",
                    c.status +
                      (c.status === 201
                        ? " · 합계 " + c.qty + "개"
                        : " · 거절"),
                  );
                  const trace = JSON.parse(el("trace").textContent);
                  eq(trace.quantity, c.qty);
                  eq(trace.show_backorder_badge, c.badge);
                  eq(trace.error, c.error);
                  eq(trace.is_on_backorder, s.backorder);
                  fit();
                }
              }
            }
          }
        }
        eq(count, 180);
        for (const [group, s] of Object.entries(records.summary)) {
          set("group", group);
          for (const goal of ["quantity", "without_wait"]) {
            set("goal", goal);
            const metrics = s[goal],
              ok = metrics.api_total.tp + metrics.api_total.fn;
            show(
              "totals",
              "대상 " +
                s.n +
                "건 중 조건 충족 " +
                ok +
                "건 · 미충족 " +
                (s.n - ok) +
                "건",
            );
            eq(el("chart").children.length, 9);
            for (const metric of el("chart").children) {
              const expected = metrics[metric.dataset.name];
              eq(Number(metric.children[2].textContent), expected.fp);
              eq(Number(metric.children[3].textContent), expected.fn);
            }
            fit();
          }
        }
        el("existing").click();
        show("reply", "400 · 거절");
        el("single").click();
        show("reply", "201 · 합계 1개");
        el("pair").click();
        show("verdict", "수량 일치 · 입고 대기");
        const record = el("trace").textContent;
        el("pair").click();
        show("verdict", "수량 일치 · 대기 없음");
        show("trace", record);
        fit();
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
