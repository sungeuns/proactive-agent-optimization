"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-prompt.ko.html");
const html = fs.readFileSync(file, "utf8");
const pageData = JSON.parse(
  html.match(
    /<script type="application\/json" id="records">([\s\S]*?)<\/script>/,
  )[1],
);
const source = JSON.parse(
  fs.readFileSync(path.join(root, "results/measured/catch-renew-prompt.json")),
);
const panels = Object.values(source.panels);
const regions = panels.flatMap((p) => Object.values(p.regions));
const lags = [
  "p0",
  "p1",
  "p2",
  "p4",
  "p7",
  "p14",
  "h6",
  "h12",
  "h24",
  "h48",
  "h72",
];
const fmt = (n) => n.toLocaleString("ko-KR");
const pct = (n, d) => ((100 * n) / d).toFixed(2) + "%";
const total = (data, key) => data.reduce((n, r) => n + r[key], 0);
const totals = (data, keys) =>
  Object.fromEntries(keys.map((k) => [k, total(data, k)]));
function checkData() {
  assert.equal(
    total(
      panels.map((p) => p.audit),
      "rows",
    ),
    28980895,
  );
  assert.equal(total(regions, "catalogue_signals"), 182885);
  assert.equal(
    total(
      regions.map((r) => r.stats),
      "eligible",
    ),
    15323,
  );
  assert.equal(
    total(
      regions.map((r) => r.stats),
      "gap_partial",
    ),
    1,
  );
  assert.equal(
    total(
      regions.map((r) => r.stats),
      "end_partial",
    ),
    10700,
  );
  assert.deepEqual(Object.keys(pageData), ["7", "14"]);
  for (const n of [7, 14]) {
    const variants = regions.map((r) => r.cases[n]);
    const base = totals(
      variants.map((v) => v.base),
      ["allocated", "eligible", "periodic_checks", "periodic_hit"],
    );
    assert.equal(base.eligible, 15323 * n);
    assert.equal(base.periodic_checks, 11107665);
    assert.deepEqual(pageData[n].base, base);
    assert.deepEqual(
      Object.keys(pageData[n].delays).sort(),
      lags.slice().sort(),
    );
    for (const lag of lags) {
      const rows = variants.map((v) => v.delays[lag]);
      const d = totals(rows, [
        "hit",
        "gained",
        "lost",
        "checks",
        "stale",
        "panel",
        "gap",
        "budget",
        "partial_hit",
      ]);
      assert.deepEqual(d, pageData[n].delays[lag]);
      assert.equal(d.hit, base.periodic_hit + d.gained - d.lost);
      assert.equal(d.hit, total(rows, "both") + d.gained);
      assert.equal(d.hit + d.stale + d.panel + d.gap + d.budget, base.eligible);
      assert.equal(d.checks + total(rows, "unused"), base.allocated);
    }
  }
  const sample = pageData[14].delays.p0;
  assert.equal(sample.gained, 3757);
  assert.equal(sample.checks, 364336);
  assert.equal(pageData[7].delays.h48.lost, 176);
  assert.equal(pageData[7].delays.h48.gained, 80);
}
async function run() {
  checkData();
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    page.setDefaultTimeout(5000);
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    const url = pathToFileURL(file).href;
    await page.goto(url);
    const id = (k) => page.locator("#" + k);
    assert.equal(await id("ratio").innerText(), "약 1/30.5");
    await id("h48").focus();
    await page.keyboard.press("Enter");
    await id("c7").focus();
    await page.keyboard.press("Space");
    assert.equal(await id("delta").innerText(), "96건");
    assert.equal(await id("direction").innerText(), "덜 찾았습니다");
    await page.locator("summary").click();
    for (const width of [1200, 390, 320]) {
      await page.setViewportSize({ width, height: 880 });
      for (const n of [7, 14]) {
        await id("c" + n).click();
        const b = pageData[n].base;
        for (const lag of lags) {
          await id(lag).click();
          const d = pageData[n].delays[lag];
          const snapshot = await page.evaluate(() => {
            const text = Object.fromEntries(
              [...document.querySelectorAll("[id]")].map((el) => [
                el.id,
                el.textContent,
              ]),
            );
            const pressed = [
              ...document.querySelectorAll('button[aria-pressed="true"]'),
            ].map((el) => el.id);
            const widths = ["gainBar", "lossBar", "costBar"].map((key) =>
              parseFloat(document.getElementById(key).style.width),
            );
            const fits =
              document.documentElement.scrollWidth <= innerWidth &&
              [
                ...document.querySelectorAll("article,section,.hero,button"),
              ].every((el) => el.scrollWidth <= el.clientWidth + 1);
            return { text, pressed, widths, fits };
          });
          const { text, pressed, widths, fits } = snapshot;
          assert(fits, JSON.stringify({ width, n, lag }));
          assert.deepEqual(pressed, ["c" + n, lag]);
          const net = d.gained - d.lost;
          assert.equal(text.delta, fmt(Math.abs(net)) + "건");
          assert.equal(
            text.direction,
            net > 0 ? "더 찾았습니다" : "덜 찾았습니다",
          );
          assert.equal(
            text.periodHit,
            fmt(b.periodic_hit) + " / " + fmt(b.eligible),
          );
          assert.equal(text.signalHit, fmt(d.hit) + " / " + fmt(b.eligible));
          assert.equal(text.gained, fmt(d.gained) + "건");
          assert.equal(text.lost, fmt(d.lost) + "건");
          assert.equal(text.regularChecks, fmt(b.periodic_checks) + "회");
          assert.equal(text.signalChecks, fmt(d.checks) + "회");
          assert.equal(
            text.ratio,
            "약 1/" + (b.periodic_checks / d.checks).toFixed(1),
          );
          assert(
            text.saving.includes(fmt(b.periodic_checks - d.checks) + "회"),
          );
          assert(text.saving.includes(pct(d.checks, b.periodic_checks)));
          assert(
            text.gainBase.includes(fmt(b.eligible - b.periodic_hit) + "건"),
          );
          assert(text.lossBase.includes(fmt(b.periodic_hit) + "건"));
          assert(text.miss.includes(fmt(b.eligible - d.hit) + "건"));
          assert(text.limits.includes(fmt(d.partial_hit) + "건"));
          [
            d.gained / (b.eligible - b.periodic_hit),
            d.lost / b.periodic_hit,
            d.checks / b.periodic_checks,
          ].forEach((v, i) => assert(Math.abs(widths[i] - 100 * v) < 0.001));
        }
      }
    }
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
run()
  .then(() => console.log("OfferWatch prompt comparison OK"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
