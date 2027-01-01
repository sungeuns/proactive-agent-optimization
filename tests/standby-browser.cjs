"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const file = pathToFileURL(path.resolve(__dirname, "../docs/standby.ko.html")).href;
const groups = [
  ["lag", 0, [5, 24, 24], [24, 24, 24]],
  ["lag", 60, [0, 12, 11], [24, 24, 24]],
  ["lag", 150, [0, 0, 0], [24, 24, 24]],
  ["place", 20, [4, 16], [16, 16]],
  ["place", 50, [0, 15], [16, 16]],
  ["place", 100, [0, 3], [9, 16]],
  ["place", 150, [0, 0], [0, 16]],
  ["clock", 600, [0, 0, 0, 0], [3, 4, 8, 8]],
  ["clock", 800, [0, 2, 8, 8], [8, 8, 8, 8]],
  ["clock", 1100, [8, 8, 8, 8], [8, 8, 8, 8]],
  ["format", null, [2, 8, 8], [6, 8, 8]],
];
async function exercise(browser, width) {
  const page = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 960 },
  });
  const issues = [];
  page.on("pageerror", (e) => issues.push(e.message));
  page.on("request", (r) => {
    if (r.url() !== file) issues.push(r.url());
  });
  page.on("console", (m) => {
    if (m.type() === "error") issues.push(m.text());
  });
  page.setDefaultTimeout(6500);
  await page.goto(file);
  if (process.env.STANDBY_SHOTS && [1280, 390].includes(width))
    await page.screenshot({
      path: path.join(process.env.STANDBY_SHOTS, "standby-" + width + ".png"),
      fullPage: true,
    });
  for (const [key, choice, long, short] of groups) {
    await page.locator('#topics button[value="' + key + '"]').click();
    if (choice !== null) await page.locator('#choices button[value="' + choice + '"]').click();
    for (const [ms, expected] of [
      [500, long],
      [200, short],
    ]) {
      await page.locator('#limits button[value="' + ms + '"]').click();
      const result = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth > innerWidth,
        rows: [...document.querySelectorAll(".line")].map((node) => [
          node.querySelector(".score strong").textContent,
          node.querySelectorAll(".bar:not(.short)").length,
          node.querySelectorAll(".track").length,
        ]),
      }));
      const n = key === "lag" ? 24 : key === "place" ? 16 : 8;
      assert.deepEqual(result, {
        overflow: false,
        rows: expected.map((v) => [v + " / " + n, v, n]),
      });
    }
  }
  await page.locator("summary").click();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  assert.deepEqual(issues, []);
  await page.close();
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 1280].map((w) => exercise(browser, w)));
    console.log("88 screen comparisons passed in Chromium", browser.version());
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
