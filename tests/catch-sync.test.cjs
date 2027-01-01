"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");

const root = join(__dirname, "..");
const pageFile = join(root, "docs", "catch-scout.ko.html");
const html = readFileSync(pageFile, "utf8");
const sync = JSON.parse(
  Buffer.from(html.match(/data-kit="([a-zA-Z0-9+/=]+)"/)[1], "base64"),
).sync;
const raw = (key) => Buffer.from(sync.downloads[key][1], "base64");

test("Sync panel embeds the runnable zipapp and its matching guide", () => {
  assert.deepEqual(Object.keys(sync.downloads).sort(), ["app", "guide"]);
  assert.equal(sync.downloads.app[0], "OfferWatch-Sync.pyz");
  assert.equal(sync.downloads.guide[0], "START-SYNC.ko.md");
  assert.equal(raw("app").length, sync.size);
  assert.equal(createHash("sha256").update(raw("app")).digest("hex"), sync.sha);
  assert.ok(
    raw("guide").equals(readFileSync(join(root, "pilot", "catch-sync.ko.md"))),
  );
  assert.ok(
    raw("app").equals(
      execFileSync(
        "python3",
        [
          "-B",
          "-S",
          "-c",
          "import sys; from optional.catch_kit import sync_app; sys.stdout.buffer.write(sync_app())",
        ],
        { cwd: root },
      ),
    ),
  );
  assert.ok(html.includes('href="#sync"'));
  assert.ok(html.includes("python3 -I -B -S OfferWatch-Sync.pyz sync-demo"));
});

test(
  "Sync forecasts one hour of requests and downloads locally at both widths",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
  },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        acceptDownloads: true,
      });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("request", (request) => {
        if (!/^(file|blob):/.test(request.url())) errors.push(request.url());
      });
      await page.goto(pathToFileURL(pageFile).href + "#sync");
      const slider = page.locator("#syncChanges");
      assert.equal(await slider.inputValue(), "24");
      assert.equal(await page.textContent("#syncTotal"), "12,000회 → 85회");
      assert.match(await page.textContent("#sync"), /상태 신호 720회/);
      assert.ok((await page.textContent("#syncHash")).endsWith(sync.sha));
      for (const width of [320, 1280]) {
        await page.setViewportSize({ width, height: 920 });
        for (const [key, added] of [
          ["Home", 0],
          ["ArrowRight", 1],
          ["End", 167],
        ]) {
          await slider.press(key);
          assert.equal(await page.textContent("#syncAdded"), added + "장");
          assert.equal(
            await page.textContent("#syncTotal"),
            "12,000회 → " + (61 + added) + "회",
          );
          assert.ok(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          );
        }
        await page.evaluate(() => {
          const input = document.getElementById("syncChanges");
          for (let c = 0; c <= 167; c++) {
            input.value = c;
            input.dispatchEvent(new Event("input"));
            if (
              document.getElementById("syncTotal").textContent !==
              "12,000회 → " + (61 + c) + "회"
            )
              throw new Error("Wrong hourly count at " + c);
          }
        });
      }
      for (const [key, [name]] of Object.entries(sync.downloads)) {
        const [item] = await Promise.all([
          page.waitForEvent("download"),
          page.locator('[data-sync="' + key + '"]').press("Enter"),
        ]);
        assert.equal(item.suggestedFilename(), name);
        assert.match(item.url(), /^blob:/);
        assert.ok(readFileSync(await item.path()).equals(raw(key)));
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
