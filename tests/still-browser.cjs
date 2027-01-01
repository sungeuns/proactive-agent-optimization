"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const file = pathToFileURL(path.resolve(__dirname, "../docs/still.ko.html")).href;
const example = require.resolve("../examples/still/observations.json");
async function check(browser, width) {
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
  page.setDefaultTimeout(4000);
  await page.goto(file);
  const scores = async (expected) => {
    assert.deepEqual(
      await page.locator("li strong").allTextContents(),
      expected.map((n) => n + " / " + expected.at(-1)),
      String(issues),
    );
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  };
  await scores([0, 0, 2, 5]);
  if (process.env.STILL_SHOTS && [390, 1280].includes(width))
    await page.screenshot({
      path: path.join(process.env.STILL_SHOTS, "still-" + width + ".png"),
      fullPage: true,
    });
  assert.deepEqual(await page.locator("tbody .ready").allTextContents(), ["유지", "유지"]);
  await page.selectOption("#return", "1");
  await scores([0, 1, 3, 4]);
  await page.selectOption("#zone", "default");
  await scores([0, 4, 5, 5]);
  await page.selectOption("#keep", "100");
  await scores([0, 0, 0, 5]);
  await page.fill("#budget", "9999");
  assert(await page.isHidden("#result"));
  await page.click("#reset");
  await page.setInputFiles("#input", example);
  await page.waitForFunction(
    () =>
      document.querySelector("#source").textContent === "내 기록" &&
      !document.querySelector("#result").hidden,
  );
  await scores([0, 0, 0, 5]);
  await page.check("#complete");
  await scores([0, 0, 2, 5]);
  for (const buffer of [
    Buffer.from([0xff]),
    Buffer.from('["private-secret",[]]'),
    Buffer.alloc(1400001),
  ]) {
    await page.setInputFiles("#input", {
      name: "private-secret.json",
      mimeType: "application/json",
      buffer,
    });
    await page.locator("#error").waitFor({ state: "visible" });
    assert(await page.isHidden("#result"));
    assert.equal(await page.locator("tbody tr").count(), 0);
    assert(!(await page.textContent("body")).includes("private-secret"));
    await page.click("#reset");
    await scores([0, 0, 2, 5]);
  }
  await page.click("summary");
  await scores([0, 0, 2, 5]);
  assert.deepEqual(issues, []);
  await page.close();
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 1280].map((w) => check(browser, w)));
    console.log(
      "Four offline sizes, local import, safe reset and 3 invalid file types passed",
      browser.version(),
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
