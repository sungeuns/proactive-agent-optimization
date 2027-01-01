"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const root = join(__dirname, "..", "docs");
const path = join(root, "catch-store.ko.html");

test("two-way offline navigation and exact stylesheet and program integrity", () => {
  const page = readFileSync(path, "utf8");
  const other = readFileSync(join(root, "catch.ko.html"), "utf8");
  assert.match(page, /href="catch\.ko\.html"/);
  assert.match(other, /href="catch-store\.ko\.html"/);
  assert.match(page, /connect-src 'none'/);
  assert.doesNotMatch(
    page,
    /\b(innerHTML|fetch|localStorage|sessionStorage|eval|XMLHttpRequest|WebSocket)\b/,
  );
  const scripts = [...page.matchAll(/<(script|style)>([\s\S]*?)<\/\1>/g)];
  assert.equal(scripts.length, 3);
  for (const item of scripts)
    assert.ok(
      page.includes(
        "'sha256-" +
          createHash("sha256").update(item[2]).digest("base64") +
          "'",
      ),
    );
});

test(
  "Korean store ledger, actual CSV, two missed hours, clearing, pagination and 2,000 products",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 90000,
  },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.setDefaultTimeout(7500);
      await page.goto(pathToFileURL(path).href);
      const $ = (id) => page.locator("#" + id);
      const val = (id) => $(id).innerText();
      const click = (id) => $(id).click();
      async function shape() {
        for (const width of [320, 360, 390, 580, 620, 768, 920, 1024, 1366]) {
          await page.setViewportSize({ width, height: 844 });
          const bad = await page.evaluate(() =>
            Array.from(
              document.querySelectorAll(
                "body,table,section,article,button,dd,dt,th,td",
              ),
            )
              .filter((x) => x.scrollWidth > x.clientWidth + 1)
              .map((x) => x.tagName + " " + x.className),
          );
          assert.deepEqual(bad, [], "overflow at " + width + " " + bad);
        }
      }
      assert.equal(await val("winner"), "두 번 더 발행");
      assert.equal(await val("total"), "3건");
      assert.equal(await val("reachable"), "2건");
      assert.equal(await val("valid"), "2건");
      assert.match(await val("cards"), /9,000원 · 확인가 9,500원/);
      assert.match(
        await val("cards"),
        /3시간째에 가격이 다시 한도를 넘었습니다/,
      );
      await shape();
      await $("filter").selectOption("missed");
      assert.equal(await page.locator(".deal").count(), 1);
      assert.equal(await page.locator(".deal h3").innerText(), "CUP");
      await $("query").fill("coffee");
      assert.equal(await page.locator(".deal").count(), 0);
      await click("single");
      assert.equal(await val("winner"), "동봉 발행");
      await click("zero");
      assert.equal(await val("valid"), "3건");
      assert.equal(await val("winner"), "즉시 발행");
      await click("many");
      assert.equal(await val("valid"), "2건");
      await $("offline").fill("2,2");
      assert.equal(await $("summary").isVisible(), false);
      await $("offline").press("Enter");
      assert.equal(await $("error").isVisible(), true);
      await click("double");
      await $("cap").fill("5000");
      await $("cap").press("Enter");
      assert.equal(await val("total"), "0건");
      await click("sample");
      async function upload(data) {
        await $("file").setInputFiles({
          name: "shop.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(data),
        });
      }
      await upload("hour,sku,total\n0,,\n1,SECRET,9,500\n");
      await $("error").waitFor();
      assert.match(await val("error"), /CSV 3행/);
      assert.doesNotMatch(await val("error"), /SECRET/);
      assert.equal(await $("summary").isVisible(), false);
      await upload(Buffer.from([0xff, 0xfe]));
      await $("error").waitFor();
      assert.match(await val("error"), /UTF-8/);
      await upload("x".repeat(8388609));
      assert.match(await val("error"), /8 MiB/);
      await click("zero");
      const table = ["hour,sku,total", "0,,"];
      for (let t = 1; t <= 4; t++) {
        for (let i = 0; i < 2000; i++) {
          const sku = i === 0 ? "Z".repeat(50) : "A" + i;
          table.push([t, sku, t === 1 ? 20000 : 9000].join(","));
        }
      }
      await upload(table.join("\r\n"));
      await $("summary").waitFor();
      assert.equal(await val("total"), "2,000건");
      assert.equal(await page.locator(".deal").count(), 12);
      await click("next");
      assert.match(await val("position"), /13~24/);
      await click("prev");
      await $("query").fill("ZZZ");
      assert.equal(await page.locator(".deal").count(), 1);
      await shape();
      await click("clear");
      assert.equal(await $("summary").isVisible(), false);
      assert.equal(await $("data").inputValue(), "");
      assert.equal(await $("cards").innerText(), "");
      await click("sample");
      await page.locator('a[href="catch.ko.html"]').click();
      await page.locator('a[href="catch-store.ko.html"]').click();
      assert.equal(await val("valid"), "2건");
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
