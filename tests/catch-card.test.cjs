"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { readFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const doc = join(__dirname, "..", "docs", "catch-card.ko.html");
const html = readFileSync(doc, "utf8");

test("local card demo uses only both local handlers and exact inline CSP", () => {
  assert.match(
    html,
    /default-src 'none'; connect-src 'none'; script-src 'self'/,
  );
  assert.deepEqual(
    Array.from(html.matchAll(/src="([^"]+)"/g), (m) => m[1]),
    ["catch-surface.js", "catch-mount.js"],
  );
  assert.doesNotMatch(
    html,
    /\b(innerHTML|WebSocket|localStorage|sessionStorage|Notification|fetch|eval|XMLHttpRequest|sendBeacon)\b/,
  );
  const snippets = [...html.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.equal(snippets.length, 2);
  for (const [, tag, text] of snippets) {
    const hash = createHash("sha256").update(text).digest("base64");
    assert.ok(
      html.includes(
        tag +
          "-src " +
          (tag === "script" ? "'self' " : "") +
          "'sha256-" +
          hash +
          "'",
      ),
    );
  }
});

test(
  "a surviving host handles missing receipts, restart, dismissal and withdrawal offline",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 40000 },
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
      await page.goto(pathToFileURL(doc).href);
      assert.deepEqual(errors, []);
      const counts = async (a, b, c) =>
        assert.deepEqual(
          await page.locator(".counts dd span").allTextContents(),
          [a, b, c].map(String),
        );
      const visible = async (yes) =>
        assert.equal(await page.locator("#card").isVisible(), yes);
      const status = async (pattern) =>
        assert.match(await page.textContent("#status"), pattern);
      const run = () => page.click("#action");
      const scenario = (value) => page.selectOption("#scenario", value);
      await counts(0, 0, 0);
      await visible(false);
      assert.equal(await page.inputValue("#scenario"), "lost");
      await run();
      await status(/응답/);
      await visible(true);
      assert.equal(await page.textContent("#amount"), "99,000원");
      await counts(1, 1, 0);
      await run();
      await counts(2, 1, 1);
      await visible(true);
      await page.click("#dismiss");
      await visible(false);
      await run();
      await counts(3, 1, 2);
      await visible(false);
      await scenario("restart");
      await run();
      await counts(0, 0, 0);
      await visible(false);
      await status(/멈췄/);
      await run();
      await counts(1, 1, 0);
      await visible(true);
      await status(/다시 시작/);
      await page.click("#withdraw");
      await visible(false);
      await run();
      await counts(2, 1, 0);
      await visible(false);
      await status(/철회/);
      await page.click("#reset");
      await counts(0, 0, 0);
      await page.click("#withdraw");
      await run();
      await counts(1, 0, 0);
      await status(/철회/);
      await scenario("shipping");
      await run();
      await counts(1, 0, 0);
      await status(/배송비/);
      assert.match(await page.textContent("#emptyText"), /101,000원/);
      await visible(false);
      await scenario("build");
      const slot = await page.locator("#mountSlot").elementHandle();
      const comparison = async (early, mounted, live) => {
        assert.equal(
          await page.textContent("#earlyCount"),
          "표시 " + early + "회",
        );
        assert.equal(
          await page.textContent("#mountCount"),
          "표시 " + mounted + "회",
        );
        assert.equal(await page.locator("#earlySlot p").count(), 0);
        assert.equal(await page.locator("#mountSlot p").count(), live ? 1 : 0);
        assert.equal(await page.locator("#closePair").isVisible(), live);
        if (live)
          assert.match(await page.textContent("#mountSlot p"), /99,000원/);
      };
      await run();
      await comparison(0, 0, false);
      await status(/만들지 못/);
      assert.equal(await page.textContent("#earlyResult"), "카드 생성 실패");
      assert.equal(await page.textContent("#mountResult"), "카드 생성 실패");
      await run();
      assert.equal(
        await slot.evaluate((s) => s === document.querySelector("#mountSlot")),
        true,
      );
      await comparison(0, 1, true);
      assert.match(await page.textContent("#earlyResult"), /차단/);
      assert.match(await page.textContent("#mountResult"), /성공/);
      await run();
      await comparison(0, 1, true);
      await page.click("#closePair");
      await run();
      await comparison(0, 1, false);
      await status(/추가 표시/);
      await page.click("#reset");
      await run();
      await page.click("#withdraw");
      await run();
      await comparison(0, 0, false);
      await status(/철회/);
      await page.click("#reset");
      await run();
      await run();
      await comparison(0, 1, true);
      await page
        .locator("#mountSlot p")
        .waitFor({ state: "detached", timeout: 5500 });
      await run();
      await comparison(0, 1, false);
      await scenario("direct");
      await page.focus("#action");
      await page.keyboard.press("Enter");
      await visible(true);
      await counts(1, 1, 0);
      await page.locator("#card").waitFor({ state: "hidden", timeout: 5500 });
      await run();
      await visible(false);
      await counts(2, 1, 1);
      await page.reload();
      await counts(0, 0, 0);
      await visible(false);
      await page.click("summary");
      for (const width of [
        320, 360, 390, 440, 550, 780, 781, 890, 1080, 1400,
      ]) {
        await page.setViewportSize({ width, height: 740 });
        await page.click("#reset");
        await run();
        await visible(true);
        const measurement = await page.evaluate(() => {
          const clipped = [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,select,dl,dt,dd,details,code,div",
            ),
          ]
            .filter((e) => e.scrollWidth > e.clientWidth + 1)
            .map((e) => e.id || e.nodeName);
          return {
            clipped,
            cardInView:
              document.querySelector("#card").getBoundingClientRect().bottom <=
              innerHeight + 1,
          };
        });
        assert.deepEqual(
          measurement,
          { clipped: [], cardInView: true },
          String(width),
        );
        await scenario("build");
        await run();
        await run();
        await comparison(0, 1, true);
        assert.equal(
          await page.evaluate(() => {
            const panel = document.querySelector("#compare");
            const rect = panel.getBoundingClientRect();
            return (
              rect.top >= -1 &&
              rect.bottom <= innerHeight + 1 &&
              document.body.scrollWidth <= innerWidth &&
              [...panel.querySelectorAll("*")].every(
                (n) => n.scrollWidth <= n.clientWidth + 1,
              )
            );
          }),
          true,
          "comparison width " + width,
        );
        await scenario("lost");
      }
      await page.click("header a");
      assert.ok(await page.locator("#factor").isVisible());
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
