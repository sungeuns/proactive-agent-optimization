"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { createHash } = require("node:crypto"),
  { inflateSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const pageFile = path.join(root, "docs/renew-command.ko.html");
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");
const data = JSON.parse(read("results/measured/catch-renew-command.json"));
const html = fs.readFileSync(pageFile, "utf8");
const ui = JSON.parse(html.match(/id="records">([\s\S]*?)<\/script>/)[1]);
const hash = (raw) => createHash("sha256").update(raw).digest("hex");
const bytes = inflateSync(Buffer.from(ui.frame, "base64"));
assert.equal(ui.runs.length, 4);
for (const [i, run] of ui.runs.entries()) {
  const orig = data.runs[i],
    view = orig.events[2],
    at = orig.restart;
  assert.equal(hash(bytes), view.panel[2]);
  assert.equal(run.panel, view.panel[0] - at);
  assert.equal(run.pick, view.view.at - at);
  assert.equal(run.scheduled, orig.events[i ? 3 : 2].view.at - at);
  assert.equal(run.offline, at - view.view.revision);
  assert.equal(run.scores[1].ttl, i ? 9600 : 35000);
}
async function run() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1024, 1440]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(pageFile).href);
      await page.waitForSelector('canvas[data-ready="yes"]', { timeout: 5000 });
      assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
      const pixels = await page.evaluate(() => {
        const data = document
          .querySelector("canvas")
          .getContext("2d")
          .getImageData(0, 0, 620, 170).data;
        return Array.from(data).filter((_, i) => i % 4 !== 3);
      });
      const rgb = [];
      for (let i = 0; i < bytes.length; i += 4)
        rgb.push(bytes[i + 2], bytes[i + 1], bytes[i]);
      assert.equal(hash(Buffer.from(pixels)), hash(Buffer.from(rgb)));
      if (process.env.OW_SHOT)
        await page.screenshot({
          path: path.join(process.env.OW_SHOT, "command-" + width + ".png"),
          fullPage: true,
        });
      for (let i = 0; i < 4; i++) {
        await page.locator("#trial").selectOption(String(i));
        assert.match(
          await page.locator("#verdict").textContent(),
          i ? /실측.*기한 밖/ : /실측.*기한 안/,
        );
        assert.equal(await page.locator("#ttl").inputValue(), i ? "96" : "350");
        assert.equal(await page.locator("tbody tr").count(), 4);
        await page.locator("#ttl").press("Home");
        assert.match(
          await page.locator("#verdict").textContent(),
          /가정.*마감.*기한 밖/,
        );
        await page.locator("#ttl").press("End");
        assert.match(
          await page.locator("#verdict").textContent(),
          /가정.*기한 안/,
        );
        await page.locator("#reset").click();
        assert.match(await page.locator("#verdict").textContent(), /^실측/);
      }
      await page.locator("summary").click();
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
run()
  .then(() => console.log("OpenClaw replay passed"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
