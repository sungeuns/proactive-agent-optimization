"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const path = join(__dirname, "..", "docs", "catch-finish.ko.html");
const html = readFileSync(path, "utf8");
const pack = JSON.parse(
  Buffer.from(html.match(/data-kit="([a-zA-Z0-9+/=]+)"/)[1], "base64"),
);
const sha = (bytes, format = "hex") =>
  createHash("sha256").update(bytes).digest(format);

test("the single local file pins CSP, the two guides and the exact app", () => {
  assert.ok(html.includes("default-src 'none'; connect-src 'none';"));
  assert.equal(html.match(/<(script|style)>/g).length, 2);
  assert.doesNotMatch(
    html,
    /\b(innerHTML|Notification|fetch|localStorage|sessionStorage|indexedDB|eval|WebSocket|sendBeacon|XMLHttpRequest)\b|\bsrc="/,
  );
  for (const [, tag, body] of html.matchAll(
    /<(style|script)>([\s\S]*?)<\/\1>/g,
  ))
    assert.ok(html.includes(tag + "-src 'sha256-" + sha(body, "base64") + "'"));
  for (const [key, [filename, encoded]] of Object.entries(pack.downloads)) {
    const bytes = Buffer.from(encoded, "base64");
    if (key === "app") {
      assert.equal(filename, "OfferWatch-Finish.pyz");
      assert.equal(bytes.length, pack.size);
      assert.equal(sha(bytes), pack.sha);
      const measured = JSON.parse(
        readFileSync(
          join(
            __dirname,
            "..",
            "results",
            "measured",
            "catch-finish-check.json",
          ),
        ),
      );
      assert.equal(measured.app, pack.sha);
    } else {
      assert.ok(
        bytes.equals(
          readFileSync(
            join(
              __dirname,
              "..",
              "pilot",
              key === "guide" ? "catch-finish.ko.md" : "catch-finish-mcp.ko.md",
            ),
          ),
        ),
      );
    }
  }
  assert.deepEqual(
    pack.groups[2].map((r) => r.slice(0, 2)),
    [
      [0, 3],
      [3, 3],
      [3, 3],
    ],
  );
  assert.equal(pack.controls, 18);
  assert.equal(pack.unwanted, 0);
  assert.deepEqual(pack.requests, [32, 16]);
});
test(
  "offline decisions, deadline, downloads, withdrawal, one real DOM card and responsive sizes",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 40000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
        acceptDownloads: true,
      });
      const errors = [];
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:") && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.setDefaultTimeout(7000);
      await page.goto(pathToFileURL(path).href);
      const rows = () => page.locator(".result output").allTextContents();
      assert.deepEqual(await rows(), [
        "1.62초 · 마감 초과",
        "0.72초 · 표시 가능",
        "0.72초 · 표시 가능",
      ]);
      assert.match(await page.innerText("#requests"), /32회 → 16회/);
      assert.match(await page.innerText("#rates"), /6,043 \/ 6,366건 · 94.9%/);
      assert.match(
        await page.innerText("#syntax"),
        /HTML은 172건, JSON은 172건/,
      );
      await page.selectOption("#budget", "95");
      await page.selectOption("#gap", "2");
      assert.match(await page.innerText("#impact"), /이력과 같은 수/);
      assert.match(await page.innerText("#guess"), /21건/);
      await page.selectOption("#gap", "7");
      assert.match(await page.innerText("#rates"), /1,068 \/ 4,337건/);
      assert.equal(await page.locator("tbody tr").count(), 3);
      for (const width of [
        320, 360, 393, 540, 768, 841, 960, 1180, 1320, 1600,
      ]) {
        await page.setViewportSize({ width, height: 920 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      for (const [key, [filename, encoded]] of Object.entries(pack.downloads)) {
        const d = page.waitForEvent("download");
        await page.click("#" + key);
        const download = await d;
        assert.equal(download.suggestedFilename(), filename);
        assert.ok(
          readFileSync(await download.path()).equals(
            Buffer.from(encoded, "base64"),
          ),
        );
      }
      await page.locator("#delay").press("Home");
      assert.ok((await rows()).every((s) => s.includes("표시 가능")));
      const set = (ms) =>
        page.locator("#target").evaluate((el, ms) => {
          el.value = String(ms);
          el.dispatchEvent(new Event("input"));
        }, ms);
      await set(1370);
      assert.ok((await rows()).every((s) => s.includes("마감 초과")));
      await page.locator("#target").press("ArrowLeft");
      assert.ok((await rows()).every((s) => s.includes("표시 가능")));
      for (const k of ["fee", "revoke", "stock", "old", "short"]) {
        await page.selectOption("#scenario", k);
        assert.ok(
          (await rows()).every((s) =>
            s.includes(k === "short" ? "요청 생략" : "보류"),
          ),
        );
      }
      await page.click("#reset");
      await page.click("#play");
      await page.waitForSelector("#card:visible");
      await page.selectOption("#scenario", "revoke");
      assert.equal(await page.isVisible("#card"), false);
      await page.locator("#reset").press("Enter");
      await page.evaluate(() => {
        const card = document.querySelector("#card");
        window.timing = [];
        new MutationObserver(() =>
          window.timing.push([performance.now(), card.hidden]),
        ).observe(card, { attributeFilter: ["hidden"] });
      });
      await page.click("#play");
      await page.waitForFunction(() =>
        document.getElementById("live").textContent.includes("시험 종료"),
      );
      const times = await page.evaluate(() => window.timing);
      const i = times.findIndex(([, hidden]) => !hidden);
      assert.equal(times.filter(([, hidden]) => !hidden).length, 1);
      assert.ok(times[i + 1][0] - times[i][0] >= 3480);
      assert.equal(await page.isVisible("#card"), false);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
