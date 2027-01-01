"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-unhold.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-unhold.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "b2ec6c0486cf46d027b726940a27a0bec0f9c5328340905c3241d40e6efd3a97",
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
assert.deepEqual(records.intervals, data.observed.intervals);
assert.equal(records.frames.length, 85);
assert.equal(Object.keys(records.policies).length, 16);
const series = data.raw.ticks;
for (const [n, frame] of records.frames.entries()) {
  assert.equal(frame.length, 8);
  const t = series[n],
    zero = 1000 * (data.raw.base + n);
  for (const [i, v] of frame.entries()) {
    const p = t.pre[i],
      r = t.receipt[i],
      c = t.cart[i + 1];
    const due = r[4].filter((x) => x[3]).map((x) => x[2] - data.raw.base);
    assert.deepEqual(v, [
      p[3],
      r[4].length,
      r[3],
      due.length ? Math.min(...due) : null,
      c[2],
      r[1] - zero,
      c[1] - zero,
    ]);
    assert.equal(c[2] === 201, r[3] === 0);
  }
}
let methods = 0;
for (const [name, values] of Object.entries(data.policies)) {
  for (const [phase, p] of values.entries()) {
    const item = records.policies[name][phase];
    methods++;
    assert.deepEqual(item, {
      phase,
      counts: p.counts,
      labels: p.labels,
      picks: p.picks,
    });
    const checked = Object.entries(p.picks).filter(
      ([k, [n]]) => series[n].cart[1 + "ABCDEFGH".indexOf(k)][2] === 201,
    );
    assert.equal(checked.length, p.counts.timely + p.counts.late);
    assert.equal(p.counts.checks, p.reads.length);
  }
}
console.log("680 guest-cart checks,", methods, "strategy and phase pairs OK");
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
          set = (id, value, event = "change") => {
            el(id).value = value;
            el(id).dispatchEvent(new Event(event));
          },
          eq = (a, b) => {
            if (a !== b) throw Error(innerWidth + " " + a + " != " + b);
          },
          show = (id, val) => eq(el(id).textContent, val);
        const fit = () => eq(document.documentElement.scrollWidth, innerWidth);
        document.querySelector("details").open = true;
        for (const [name, values] of Object.entries(records.policies)) {
          set("method", name);
          eq(el("phase").options.length, values.length);
          eq(el("phase").disabled, values.length === 1);
          for (const [n, p] of values.entries()) {
            set("phase", n);
            show("timely", p.counts.timely + " / 7");
            for (const key of ["checks", "tries", "blocked"])
              show(key, p.counts[key] + "건");
            for (const b of el("lanes").children) {
              const k = b.dataset.key;
              eq(
                b.querySelector(".grade").classList.contains(p.labels[k]),
                true,
              );
              const dot = b.querySelector(".dot"),
                choice = p.picks[k];
              eq(!!dot, !!choice);
              if (choice)
                eq(
                  Math.abs(
                    parseFloat(dot.style.left) - (100 * (choice[0] + 0.5)) / 85,
                  ) < 0.001,
                  true,
                );
            }
            fit();
          }
        }
        set("method", "integrated");
        set("clock", 60, "input");
        for (let i = 0; i < 8; i++) {
          el("lanes").children[i].click();
          eq(el("lanes").children[i].getAttribute("aria-pressed"), "true");
          for (let n = 0; n < 85; n++) {
            set("clock", n, "input");
            const [pre, count, held, due, code, check, done] =
              records.frames[n][i];
            show("time", n + "초");
            show("pre", pre + "개");
            show("physical", count + "행");
            show("holds", held + "개");
            show("due", due === null ? "없음" : due + "초");
            show(
              "code",
              code + (code === 201 ? " · 한 개 담김" : " · 재고 부족"),
            );
            show(
              "stamps",
              "이 초의 재확인 +" + check + "ms · 카트 응답 +" + done + "ms",
            );
            if (n % 20 === 0) fit();
          }
        }
        el("race").click();
        show("time", "18초");
        show("code", "400 · 재고 부족");
        el("short").click();
        show("time", "32초");
        show("code", "201 · 한 개 담김");
        el("compare").click();
        show("time", "60초");
        show("code", "400 · 재고 부족");
        el("compare").click();
        show("physical", "1행");
        show("holds", "0개");
        show("code", "201 · 한 개 담김");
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
