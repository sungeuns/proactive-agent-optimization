"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { publish } = require("../docs/catch-seller.js");
const { extra } = require("../docs/catch-absence.js");
const reader = require("../docs/catch-reader.js");
const path = join(__dirname, "..", "docs", "catch-wire.ko.html");
const html = readFileSync(path, "utf8");

test("seller demonstration restricts scripts and has no outbound calls", () => {
  assert.match(
    html,
    /default-src 'none'; connect-src 'none'; script-src 'self'/,
  );
  assert.doesNotMatch(
    html,
    /\b(innerHTML|localStorage|sessionStorage|eval|WebSocket|XMLHttpRequest|Notification|fetch|sendBeacon)\b/,
  );
  assert.deepEqual(
    Array.from(html.matchAll(/src="([^"]+)"/g), (m) => m[1]),
    ["catch-seller.js", "catch-reader.js", "catch-absence.js"],
  );
  const blocks = [...html.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.equal(blocks.length, 2);
  for (const [, tag, body] of blocks)
    assert.ok(
      html.includes(
        tag +
          "-src " +
          (tag === "script" ? "'self' " : "") +
          "'sha256-" +
          createHash("sha256").update(body).digest("base64") +
          "'",
      ),
    );
});
test("separate waiting scenario only with a bound and live grant after missing registration", () => {
  const watch = { series: "Store", sku: "BOOK", cap: 100, stop: 30000 };
  const grant = {
    ...watch,
    since: 1,
    active: true,
    sameItemConfirmed: true,
    waitForMissing: true,
  };
  function receipt(p, now = p.length, start = 1) {
    const tables = p.map((v, i) => [start + i, v ? { BOOK: v } : {}]);
    const t = tables.at(-1)[0];
    const body = publish({ series: watch.series, tables });
    return [["sync", now, t, body], reader.parse(body, watch.series, t)];
  }
  const begin = receipt([0]);
  const end = receipt([0, 120, 99]);
  const claim = extra(watch, [begin, end], grant);
  assert.deepEqual(claim, {
    status: "review",
    observed: 3,
    over_at: 2,
    total: 99,
  });
  assert.deepEqual(
    extra(watch, [begin, receipt([0, 120, 99], 10802)], grant),
    claim,
  );
  for (const patch of [
    { sku: "PEN" },
    { series: "X" },
    { since: 2 },
    { cap: 99 },
    { stop: 29999 },
    { active: false },
    { sameItemConfirmed: false },
    { waitForMissing: false },
  ])
    assert.equal(extra(watch, [begin, end], { ...grant, ...patch }), null);
  for (const pair of [
    [begin, receipt([0, 120, 99], 10803)],
    [begin, receipt([0, 120, 99], 30000)],
    [receipt([99]), receipt([99, 120, 99])],
    [begin, receipt([120, 99], 3, 2)],
    [begin, receipt([0, 120, 0, 99])],
    [begin, receipt([0, 99, 99])],
    [begin, receipt([0, 120, 110])],
    [begin, [end[0], begin[1]]],
    [begin, [["sync", 3, 3, end[0][3] + " "]]],
    [begin, [["withdraw"]]],
  ])
    assert.equal(extra(watch, pair, grant), null);
  assert.equal(
    extra(watch, [receipt([0], 3), end], { ...grant, since: 3 }),
    null,
  );
  assert.equal(extra(watch, [begin, end], null), null);
  assert.equal(
    reader
      .inspect({ watch, events: [begin[0], end[0], ["take", 3, 3]] })
      .results.at(-1).status,
    "empty",
  );
});
test(
  "offline CSV to exact files, two budgets and optional waiting",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 35000 },
  async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(path).href);
      const status = async (a, b) =>
        assert.deepEqual(await page.locator("article h3").allTextContents(), [
          a,
          b,
        ]);
      const capture = async () => page.locator("pre").allTextContents();
      await status("새 할인 검토", "새 진입 없음");
      const sources = await capture();
      assert.deepEqual(
        sources,
        [1, 3].map((n) =>
          publish({
            series: "Store",
            tables: [99000, 120000, 99000]
              .slice(0, n)
              .map((BOOK, i) => [i + 1, { BOOK, PEN: 7000 }]),
          }),
        ),
      );
      await page.fill("#b", "103456");
      await status("새 할인 검토", "새 할인 검토");
      await page.fill("#a", "1");
      await status("예산 초과", "새 할인 검토");
      await page.selectOption("#sku", "PEN");
      await status("예산 초과", "새 진입 없음");
      assert.deepEqual(await capture(), sources);
      await page.click("summary");
      for (const [i, id] of ["first", "last"].entries()) {
        const [d] = await Promise.all([
          page.waitForEvent("download"),
          page.click("#" + id),
        ]);
        assert.equal(d.suggestedFilename(), "store-" + id + ".json");
        assert.equal(readFileSync(await d.path(), "utf8"), sources[i]);
      }
      await page.click("#sample");
      await page.click("#gap");
      await status("연속 기록 부족", "연속 기록 부족");
      await page.click("#absent");
      await status("등록 전 가격 제외", "등록 전 가격 제외");
      const missing = await capture();
      await page.check("#wait");
      await status("대기 시 추가 후보", "추가 후보 없음");
      assert.deepEqual(await capture(), missing);
      await page.fill("#a", "100001");
      assert.equal(await page.isChecked("#wait"), false);
      await page.check("#wait");
      await page.selectOption("#sku", "PEN");
      assert.equal(await page.isChecked("#wait"), false);
      await page.check("#wait");
      await page.fill(
        "#csv",
        "second,sku,total\n1,,\n2,BOOK,120000\n3,BOOK,97000",
      );
      assert.equal(await page.isChecked("#wait"), false);
      await page.fill("#csv", "second,sku,total\n1,<img>,3");
      assert.ok(await page.textContent("#issue"));
      assert.deepEqual(await capture(), ["", ""]);
      assert.ok(await page.isDisabled("#last"));
      await status("비교 대기", "비교 대기");
      await page.fill(
        "#csv",
        "second,sku,total\n1,BOOK,120000\n10802,BOOK,99000",
      );
      await status("검토 기한 지남", "새 진입 없음");
      await page.fill(
        "#csv",
        "second,sku,total\n1,BOOK,120000\n10801,BOOK,99000",
      );
      await status("새 할인 검토", "새 진입 없음");
      await page.fill("#csv", "second,sku,total\n1,BOOK,120000\n2,,");
      await status("현재가 미상", "현재가 미상");
      await page.fill("#csv", "second,sku,total\n1,,");
      await status("상품 없음", "상품 없음");
      await page.click("#sample");
      await page.fill("#a", "-1");
      await status("예산 확인", "새 진입 없음");
      await page.click("#sample");
      for (const width of [320, 390, 800, 900, 1280]) {
        await page.setViewportSize({ width, height: 850 });
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
