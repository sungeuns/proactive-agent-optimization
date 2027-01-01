"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const docs = path.resolve(__dirname, "../docs");
const results = (filename) =>
  JSON.parse(
    fs.readFileSync(
      path.resolve(docs, "../results/catch-renew-" + filename + ".json"),
      "utf8",
    ),
  );
const events = results("launch"),
  flash = results("flash"),
  sift = results("sift"),
  margin = results("margin"),
  correct = results("correct"),
  rejoin = results("rejoin");
const base = "/proactive-agent-optimization/";
const { createServer } = require("node:http");
const { once } = require("node:events");
async function main() {
  const browser = await chromium.launch();
  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1").pathname;
    const file = path.resolve(docs, url.slice(base.length) || "index.html");
    if (
      !url.startsWith(base) ||
      !file.startsWith(docs + path.sep) ||
      !fs.existsSync(file) ||
      !fs.statSync(file).isFile()
    ) {
      res.writeHead(404);
      res.end();
      return;
    }
    const types = {
      ".html": "text/html; charset=utf-8",
      ".js": "text/javascript",
      ".css": "text/css",
      ".svg": "image/svg+xml",
      ".md": "text/markdown",
      ".zip": "application/zip",
    };
    res.writeHead(200, {
      "Content-Type": types[path.extname(file)] || "application/octet-stream",
    });
    res.end(fs.readFileSync(file));
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const prefix = "http://127.0.0.1:" + server.address().port + base;
  try {
    const ctx = await browser.newContext({
      reducedMotion: "reduce",
      acceptDownloads: true,
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(7000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text().slice(0, 100));
    });
    await ctx.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith("file://")) return route.continue();
      if (!url.startsWith(prefix)) {
        errors.push(url);
        return route.abort();
      }
      const file = url.slice(prefix.length).split(/[?#]/)[0] || "index.html";
      const target = path.resolve(docs, file);
      if (
        !target.startsWith(docs + path.sep) ||
        !fs.statSync(target).isFile()
      ) {
        errors.push(file);
        return route.abort();
      }
      return route.continue();
    });
    await page.goto(prefix);
    await page.waitForSelector("meter", { state: "attached" });
    for (const locale of ["ko", "en"]) {
      if (locale === "en") await page.click("#language");
      assert.equal(await page.locator("html").getAttribute("lang"), locale);
      for (const width of [
        320, 360, 390, 412, 520, 768, 840, 854, 900, 901, 940, 975, 1024, 1071,
        1261, 1280, 1440,
      ]) {
        await page.setViewportSize({ width, height: 850 });
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - innerWidth,
        );
        assert.ok(
          overflow <= 0,
          locale + " width " + width + " overflow " + overflow,
        );
        const wrapped = await page
          .locator(".bar a:visible, .bar button:visible")
          .evaluateAll((nodes) =>
            nodes
              .filter((n) => {
                const line = parseFloat(getComputedStyle(n).lineHeight);
                const range = document.createRange();
                range.selectNodeContents(n);
                return (
                  n.scrollWidth > n.clientWidth + 1 ||
                  (Number.isFinite(line) &&
                    range.getBoundingClientRect().height > line * 1.6)
                );
              })
              .map((n) => n.innerText),
          );
        assert.deepEqual(
          wrapped,
          [],
          locale + " header at " + width + "px " + wrapped,
        );
        assert.ok(await page.locator('nav [href="#quickstart"]').isVisible());
        assert.ok(
          await page
            .locator(".product")
            .evaluate((img) => img.complete && img.naturalWidth > 0),
        );
      }
      assert.equal(
        await page.locator("#trySift").getAttribute("href"),
        "renew-sift.ko.html?lang=" + locale,
      );
      assert.equal(
        await page.locator("#tryMargin").getAttribute("href"),
        "renew-margin.ko.html?lang=" + locale,
      );
      assert.equal(
        await page.locator("#tryCorrect").getAttribute("href"),
        "renew-correct.ko.html?lang=" + locale,
      );
      assert.equal(
        await page.locator("#tryFold").getAttribute("href"),
        "renew-fold.ko.html?lang=" + locale,
      );
      assert.equal(
        await page.locator("#tryMarkup").getAttribute("href"),
        "markup.ko.html?lang=" + locale,
      );
      assert.equal(
        await page.locator("#tryCheck").getAttribute("href"),
        "markup-channel.ko.html?lang=" + locale + "#check",
      );
      assert.equal(
        await page.locator("#tryThemes").getAttribute("href"),
        "markup-shape.ko.html?lang=" + locale + "#themes",
      );
      assert.equal(
        await page.locator("#tryOrigin").getAttribute("href"),
        "markup-origin.ko.html?lang=" + locale,
      );
      assert.equal(
        await page.locator("#tryFlight").getAttribute("href"),
        "markup-flight.ko.html?lang=" + locale,
      );
      for (const key of [
        "flash",
        "sift",
        "rejoin",
        "margin",
        "correct",
        "scheduled",
      ]) {
        await page.click("#" + key);
        await page.setViewportSize({ width: 320, height: 850 });
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          320,
        );
        assert.equal(
          await page
            .locator('.tabs button[aria-pressed="true"]')
            .getAttribute("id"),
          key,
        );
        await page.setViewportSize({ width: 1440, height: 850 });
        const actual = await page
          .locator("#bars meter")
          .evaluateAll((bars) => bars.map((b) => [b.value, b.max]));
        const studies = {
          flash: [
            flash,
            ["fixed_html", "fixed_json", "wake_html", "wake_json"],
          ],
          sift: [sift, ["fixed", "any", "id", "html", "json"]],
          rejoin: [rejoin, ["direct", "tail", "history", "latest", "dated"]],
          margin: [
            margin,
            ["html", "json", "seller", "expires", "time", "guard", "strict"],
          ],
        };
        const expected =
          key === "correct"
            ? ["fixed", "any", "sku", "total", "full", "delta"].map((k) => [
                correct.totals[k].timely_and_retained,
                correct.rows.length,
              ])
            : key === "scheduled"
              ? ["fixed30", "html30", "json30"].map((k) => [
                  events.correct[k],
                  events.valid,
                ])
              : studies[key][1].map((k) => {
                  const row = studies[key][0].pooled[k];
                  return [row.shown, row.trials];
                });
        assert.deepEqual(actual, expected);
        assert(
          (await page.locator("#source").getAttribute("href")).endsWith(
            (key === "scheduled" ? "launch" : key) + ".ko.md",
          ),
        );
      }
      for (const v of [0, 1, 266, 270, 271, 299, 300]) {
        await page.locator("#lead").fill(String(v));
        assert.equal(
          await page.innerText("#count"),
          String(Math.min(300, 29 + v)),
        );
      }
      for (const name of [
        "lower",
        "fee",
        "sold",
        "surprise",
        "withdraw",
        "scheduled",
      ]) {
        await page.selectOption("#scenario", name);
        const times = events.main[name].json30.visible;
        const expected = times.length
          ? "+" + (times[0] / 1000).toFixed(2) + "s"
          : "—";
        assert.equal(await page.innerText("#elapsed"), expected);
        assert.equal(
          await page.locator("#flag").isVisible(),
          times.length !== 0,
        );
      }
    }
    await page.locator("#play").focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.getAttribute("#play", "aria-pressed"), "true");
    await page.waitForFunction(
      () => document.getElementById("timer").innerText === "00.00",
    );
    assert.equal(await page.getAttribute("#play", "aria-pressed"), "false");
    await page.click("#play");
    await page.selectOption("#scenario", "fee");
    assert.equal(await page.getAttribute("#play", "aria-pressed"), "false");
    await page.click("#copy");
    await page.waitForFunction(() =>
      ["Copied", "Selected"].includes(
        document.getElementById("copy").innerText,
      ),
    );
    const downloads = await page.locator("a[download]").all();
    for (const link of downloads) {
      const rel = await link.getAttribute("href");
      const [dl] = await Promise.all([
        page.waitForEvent("download"),
        link.click(),
      ]);
      assert.deepEqual(
        fs.readFileSync(await dl.path()),
        fs.readFileSync(path.resolve(docs, rel)),
      );
      await dl.delete();
    }
    await page.goto(prefix + "index.html?lang=en#watch");
    await page.waitForURL(prefix + "lab.html?lang=en#watch");
    assert(await page.locator("#watch").isVisible());
    await page.goto(pathToFileURL(path.join(docs, "index.html")).href);
    assert.equal(await page.locator("#bars meter").count(), 4);
    assert.deepEqual(errors, []);
    console.log(
      `OfferWatch home passed · 34 layouts, 6 cases, 6 studies, playback, estimator, legacy route, ${downloads.length} downloads, file and project paths.`,
    );
  } finally {
    server.close();
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
