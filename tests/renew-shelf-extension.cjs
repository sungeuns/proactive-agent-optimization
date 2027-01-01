"use strict";
// Run only in the isolated namespace described in the experiment report.
const assert = require("node:assert/strict"),
  { execFileSync } = require("node:child_process"),
  fs = require("node:fs"),
  { chromium } = require("/pw");
(async () => {
  const zip = [
    "/lab/artifacts/OfferWatch-Shelf.zip",
    "/lab/OfferWatch-Shelf.zip",
  ].find((x) => fs.existsSync(x));
  execFileSync("/usr/bin/python3", [
    "-I",
    "-B",
    "-m",
    "zipfile",
    "-e",
    zip,
    "/tmp/ext",
  ]);
  const ctx = await chromium.launchPersistentContext("/tmp/fresh", {
    executablePath: "/chrome/chrome",
    headless: true,
    ignoreDefaultArgs: ["--disable-extensions"],
    args: [
      "--disable-dev-shm-usage",
      "--disable-background-networking",
      "--disable-extensions-except=/tmp/ext",
      "--load-extension=/tmp/ext",
    ],
    viewport: { width: 360, height: 600 },
  });
  try {
    const requests = [],
      errors = [];
    ctx.on("request", (r) => {
      if (/^https?:/.test(r.url())) requests.push(r.url());
    });
    ctx.on("weberror", (e) => errors.push(e.error().message));
    const worker =
      ctx.serviceWorkers()[0] ||
      (await ctx.waitForEvent("serviceworker", { timeout: 8000 }));
    const url = new URL("popup.html", worker.url()).href;
    async function open() {
      const page = await ctx.newPage();
      await page.goto(url);
      page.setDefaultTimeout(5000);
      return page;
    }
    let page = await open();
    const state = () =>
      page.evaluate(async () => [
        (await chrome.storage.local.get("job")).job?.events?.length ?? null,
        (await chrome.alarms.getAll()).length,
      ]);
    assert.deepEqual(await state(), [null, 0]);
    assert.equal(await page.inputValue("#style"), "first");
    assert.equal(await page.inputValue("input:checked"), "3");
    await page.click("button[type=submit]");
    await page.locator("#reset").waitFor();
    assert.deepEqual(await state(), [0, 1]);
    await page.click("#reset");
    await page.locator("#configure").waitFor();
    assert.deepEqual(await state(), [null, 0]);
    await page.check('input[value="5"]');
    for (const style of ["plain", "first", "brief"]) {
      await page.selectOption("#style", style);
      const size = await page.evaluate(() => [
        document.documentElement.scrollWidth,
        document.querySelector("[type=submit]").getBoundingClientRect().bottom,
        document.documentElement.scrollHeight,
      ]);
      assert.equal(size[0], 360);
      console.log(style, size);
    }
    assert.match(await page.innerText("#title"), /105\/98600/);
    await page.screenshot({ path: "/out/popup.png", fullPage: true });
    await page.click("button[type=submit]");
    await page.locator("#reset").waitFor();
    assert.deepEqual(await state(), [0, 1]);
    const due = await page.evaluate(
      async () => (await chrome.storage.local.get("job")).job.times[0],
    );
    await page.close();
    await new Promise((r) =>
      setTimeout(r, Math.max(0, due + 5300 - Date.now())),
    );
    page = await open();
    const job = await page.evaluate(
      async () => (await chrome.storage.local.get("job")).job,
    );
    console.log(job.events);
    await page.locator("#receipt").waitFor();
    assert.deepEqual(await state(), [1, 0]);
    assert.equal(job.events[0].state, "registered");
    assert.ok(
      job.events[0].accepted >= due && job.events[0].accepted < due + 10000,
    );
    assert.equal(await page.locator("#items li").count(), 5);
    const rows = await page.locator("#items li").allTextContents();
    for (let j = 0; j < 5; j++)
      assert.equal(
        rows[j],
        "WX-" + (105 - j) + (98600 + 100 * j).toLocaleString("ko-KR") + "원",
      );
    await page.screenshot({ path: "/out/receipt.png", fullPage: true });
    await page.click("#reset");
    await page.locator("#configure").waitFor();
    assert.deepEqual(await state(), [null, 0]);
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, []);
    console.log(
      "PASS offline Chrome demo, no install alarm, cancelled, popup closed, one registered, 5 totals, erased",
    );
  } finally {
    await ctx.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
