"use strict";
// Optional local Playwright check. Pass a standalone report path to test a copy.
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const report = pathToFileURL(path.resolve(process.argv[2] ||
  path.join(__dirname, "../docs/native.ko.html")));
const values = Array.from({length:40}, (_, i) => String(i));

async function check(browser, width) {
  const context = await browser.newContext({
    viewport:{width, height:800}, locale:"ko-KR", offline:true, serviceWorkers:"block"
  });
  const errors = [];
  context.on("request", request => {
    if (/^https?:/i.test(request.url())) errors.push(request.url());
  });
  context.on("weberror", error => errors.push(error.error().message));
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    await page.goto(report.href);
    assert.equal(await page.getAttribute("html", "lang"), "ko");
    for (const [share,ratio] of [[50,"1.85배"],[0,"12.00배"],[1,"10.81배"],[2,"9.84배"],[100,"1.00배"]]) {
      await page.locator("#share").fill(String(share));
      assert.equal(await page.innerText("#ratio"),ratio);
    }
    await page.locator("#chart svg").first().waitFor({state:"visible"});
    const trace = page.locator("#trace");
    assert.deepEqual(await trace.locator("option").evaluateAll(items => items.map(o => o.value)), values);
    const details = new Set();
    for (const value of values) {
      await trace.selectOption(value);
      const text = (await page.innerText("#detail")).trim();
      assert.ok(text, "Empty detail for trace " + value);
      details.add(text);
      const overflow = await page.evaluate(() => {
        const root = document.documentElement;
        return Math.max(root.scrollWidth, document.body.scrollWidth) - root.clientWidth;
      });
      assert.ok(overflow <= 0, "Horizontal overflow at " + width + "px for trace " + value);
    }
    assert.ok(details.size > 1, "Changing #trace did not update #detail");
  } finally {
    await context.close();
  }
  assert.deepEqual(errors, []);
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    for (const width of [1440, 360]) await check(browser, width);
  } finally {
    await browser.close();
  }
  console.log("Korean native report passed offline at desktop and mobile widths.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
