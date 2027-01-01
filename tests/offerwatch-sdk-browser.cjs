"use strict";
// Compare the code actually downloaded to the samples checked by tools.check_offerwatch_sdk.
const { chromium } = require("playwright");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const docs = path.resolve(__dirname, "../docs");
const local = pathToFileURL(docs + path.sep).href;
const base = "https://sungeuns.github.io/proactive-agent-optimization/";
const manifest = JSON.parse(readFileSync(path.join(docs, "sdk.json")));

async function main() {
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({
      acceptDownloads: true,
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    const page = await ctx.newPage();
    const errors = [];
    page.setDefaultTimeout(6800);
    page.on("pageerror", (e) => errors.push(e.message));
    await ctx.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith(local)) return route.continue();
      if (url.startsWith(base) && route.request().method() === "GET") {
        const file = path.resolve(
          docs,
          url.slice(base.length).split(/[?#]/)[0],
        );
        if (file.startsWith(docs + path.sep))
          return route.fulfill({ path: file });
      }
      errors.push(url);
      return route.abort();
    });
    await page.addInitScript(() =>
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText(t) {
            window.clip = t;
          },
        },
      }),
    );
    for (const lang of ["ko", "en"]) {
      await page.goto(base + "index.html?lang=" + lang);
      await page.locator("nav [data-sdk]").click();
      await page.waitForURL(base + "sdk.html?lang=" + lang + "&runtime=python");
      for (const runtime of ["python", "node"]) {
        await page.locator('[data-runtime="' + runtime + '"]').click();
        const file = runtime === "python" ? "demo.py" : "demo.cjs";
        const pkg = manifest[runtime];
        const cmd =
          runtime === "python"
            ? 'python3 -m pip install "' +
              base +
              pkg.href +
              "#sha256=" +
              pkg.sha256 +
              '"'
            : "npm install " + base + pkg.href;
        assert.equal(await page.textContent("#installCommand"), cmd);
        assert.equal(await page.getAttribute("#archive", "href"), pkg.href);
        for (const name of ["eligible", "over-budget"]) {
          const over = name === "over-budget";
          await page.locator('[data-case="' + name + '"]').press("Enter");
          await page.reload();
          assert.equal(await page.getAttribute("html", "lang"), lang);
          assert.equal(
            await page.textContent("#decision"),
            over ? "silent over-budget" : "candidate eligible",
          );
          assert.equal(await page.textContent("#filename"), file);
          const source = readFileSync(
            path.resolve(docs, "../sdk/examples", file),
            "utf8",
          ).replace("700000", over ? "700001" : "700000");
          assert.equal(await page.textContent("#source"), source);
          for (const id of ["installCommand", "runLine", "source"]) {
            await page.locator('[data-copy="' + id + '"]').press("Enter");
            assert.equal(
              await page.evaluate(() => window.clip),
              await page.textContent("#" + id),
            );
          }
          const [download] = await Promise.all([
            page.waitForEvent("download"),
            page.locator("#save").click(),
          ]);
          assert.equal(download.suggestedFilename(), file);
          assert.equal(readFileSync(await download.path(), "utf8"), source);
          await download.delete();
          for (const width of [320, 390, 768, 901, 1024, 1376]) {
            await page.setViewportSize({ width, height: 920 });
            assert.equal(
              await page.evaluate(() => document.documentElement.scrollWidth),
              width,
            );
          }
        }
      }
      await page.click("#language");
      assert.equal(
        await page.getAttribute("html", "lang"),
        lang === "ko" ? "en" : "ko",
      );
      assert.equal(await page.textContent("#filename"), "demo.cjs");
      await page.click("#check");
      await page.waitForFunction(
        () => document.getElementById("reason")?.textContent === "over-budget",
      );
    }
    await page.goto(local + "sdk.html?lang=en&runtime=node");
    assert.equal(await page.textContent("#decision"), "candidate eligible");
    assert.deepEqual(errors, []);
    console.log(
      "SDK guide passed 48 layouts, copy and download parity, selected cases, links and offline use.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
