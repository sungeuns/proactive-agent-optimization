"use strict";
const { chromium } = require("playwright");
const { readFileSync } = require("node:fs");
const { pathToFileURL } = require("node:url");
const { join } = require("node:path");
const { createHash } = require("node:crypto");
const assert = require("node:assert/strict");

async function main() {
  const root = join(__dirname, "../docs");
  const manifest = JSON.parse(readFileSync(join(root, "push.json")));
  const base = process.argv.includes("--live")
    ? "https://sungeuns.github.io/proactive-agent-optimization/"
    : pathToFileURL(root + "/").href;
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      reducedMotion: "reduce",
      acceptDownloads: true,
    });
    const page = await context.newPage();
    page.setDefaultTimeout(9000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text().slice(0, 160));
    });
    await page.addInitScript(() =>
      Object.defineProperty(navigator, "clipboard", {
        value: {
          async writeText(text) {
            window.copied = text;
          },
        },
      }),
    );
    await page.goto(base + "index.html?lang=ko");
    await page.locator("[data-push]").first().click();
    await page.waitForURL("**/push.html?lang=ko");
    let checks = 0;
    for (const lang of ["ko", "en"]) {
      if (lang === "en") await page.click("#language");
      assert.equal(await page.locator("html").getAttribute("lang"), lang);
      for (const scenario of ["price", "stock", "build"]) {
        await page.click("[data-case=" + scenario + "]");
        assert.match(
          await page.locator("#end").innerText(),
          scenario === "build"
            ? /succeeded/
            : scenario === "price"
              ? /700,000/
              : /700,001/,
        );
        assert.equal(
          await page.locator("[data-case][aria-pressed=true]").count(),
          1,
        );
      }
      for (const topic of ["resource", "shopify", "woocommerce", "restock"]) {
        await page.click("[data-source=" + topic + "]");
        const woo = topic === "woocommerce" || topic === "restock";
        const source = woo ? "woocommerce" : topic;
        const config = await page.locator("#env").textContent();
        assert.ok(config.includes("OW_SOURCE=" + source + "\n"));
        assert.equal(
          config.includes("OW_CEILING"),
          ["shopify", "woocommerce"].includes(topic),
        );
        assert.equal(
          config.includes("OW_TARGET=succeeded"),
          topic === "resource",
        );
        assert.equal(config.includes("OW_RULE=restock"), topic === "restock");
        assert.equal(
          await page.locator("#route").textContent(),
          "POST /webhooks/" + source,
        );
        assert.equal(await page.locator("#plugin").isVisible(), woo);
        assert.ok(
          (await page.locator("#details").getAttribute("href")).startsWith(
            "https://github.com/sungeuns/",
          ),
        );
        for (const id of ["commands", "env", "watch"]) {
          await page.click("[data-copy=" + id + "]");
          assert.equal(
            await page.evaluate(() => window.copied),
            await page.locator("#" + id).textContent(),
          );
        }
        for (const width of [
          320, 360, 390, 540, 768, 910, 911, 980, 1071, 1280, 1440,
        ]) {
          await page.setViewportSize({ width, height: 860 });
          const issues = await page.evaluate(() =>
            [
              document.documentElement,
              ...document.querySelectorAll("pre,.push-trace,.picker,.bar,nav"),
            ]
              .filter((n) => n.scrollWidth - n.clientWidth > 1)
              .map((n) => n.tagName + ":" + n.className),
          );
          assert.deepEqual(issues, [], [lang, topic, width, issues].join(" "));
          checks++;
        }
      }
      await page.reload();
      assert.equal(
        await page
          .locator("[data-source][aria-pressed=true]")
          .getAttribute("data-source"),
        "restock",
      );
      assert.equal(
        await page.locator("#proof tbody tr").count(),
        manifest.trials.length,
      );
      assert.ok(
        (await page.locator("#home").getAttribute("href")).endsWith(
          "lang=" + lang,
        ),
      );
    }
    for (const pkg of [manifest.node, manifest.woocommerce]) {
      const link = page.locator('a[download][href="' + pkg.href + '"]');
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        link.click(),
      ]);
      assert.equal(await download.failure(), null);
      assert.equal(
        createHash("sha256")
          .update(readFileSync(await download.path()))
          .digest("hex"),
        pkg.sha256,
      );
      await download.delete();
    }
    assert.deepEqual(errors, []);
    console.log(
      "Agent Push guide verified",
      checks,
      "layouts and two archive hashes",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
