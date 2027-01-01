"use strict";
// Optional offline Playwright test. Pass a file path to check a standalone copy.
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const report = pathToFileURL(path.resolve(process.argv[2] ||
  path.join(__dirname, "../docs/discount.ko.html")));

async function check(browser, width) {
  const context = await browser.newContext({
    viewport:{width, height:900}, locale:"ko-KR", offline:true, serviceWorkers:"block"
  });
  const issues = [];
  context.on("request", req => {
    if (req.url() !== report.href) issues.push(req.url());
  });
  context.on("weberror", error => issues.push(error.error().message));
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(4000);
    page.on("console", msg => {
      if (msg.type() === "error") issues.push(msg.text());
    });
    await page.goto(report.href);
    const field = id => page.locator("#" + id);
    const fill = (id, value) => field(id).fill(String(value));
    const text = id => field(id).innerText();
    const expect = async state => {
      assert.equal(await field("result").getAttribute("data-state"), state);
      if (width < 821) {
        assert.equal(await text("mini"), (await text("status")) + " ↑");
        assert.equal(await text("limit"), await text("target"));
      }
      const outside = await page.evaluate(() => Array.from(document.querySelectorAll(
        "html,body,button,h2,strong,dd,.rates div"
      )).filter(e => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0)
        .map(e => e.id || e.tagName));
      assert.deepEqual(outside, [], "Overflow at " + width + " in " + state + " " + outside);
    };
    const scenario = name => page.locator('[data-case="' + name + '"]').click();
    await expect("wait");
    await page.locator("#evidence summary").click();
    assert.match(await text("evidence"), /82,358건/);
    await page.locator("#evidence summary").click();
    assert.equal(await text("target"), "64,000원 이하");
    assert.equal(await text("drop"), "변동 없음");
    assert.equal(await text("sale"), "20% ↓");
    assert.match(await text("reason"), /16,000원/);
    for (const [sample, state] of [
      ["exact","match"], ["expired","expired"], ["unknown","unknown"],
      ["changed","changed"], ["badge","wait"], ["won","wait"]
    ]) {
      await scenario(sample);
      await expect(state);
    }
    assert.match(await text("reason"), /1원/);
    assert.match(await text("drop"), /19\.99…%/);
    await scenario("exact");
    for (const [id, state] of [["stock","stock"],["valid","expired"],["consent","revoked"]]) {
      await field(id).uncheck();
      await expect(state);
      await field(id).check();
      await expect("match");
    }
    await fill("checkout", "63999");
    await expect("changed");
    await fill("base", "80,001");
    await fill("current", "64,001");
    await fill("checkout", "64,001");
    await expect("wait");
    assert.equal(await text("target"), "64,000원 이하");
    await fill("current", "64000");
    await fill("checkout", "64000");
    await expect("match");
    assert.equal(await page.locator('button[aria-pressed="true"]').count(), 0);
    await fill("percent", "99");
    await fill("base", "1");
    await expect("below");
    await fill("base", "1000000000000");
    await fill("current", "10000000000");
    await fill("checkout", "10000000000");
    await expect("match");
    assert.equal(await text("target"), "10,000,000,000원 이하");
    await fill("list", "1");
    await fill("current", "1000000000000");
    await fill("checkout", "1000000000000");
    await expect("wait");
    if (width === 360) {
      for (const id of ["base","current","checkout","list","percent"]) {
        await scenario("exact");
        const cases = ["0", "-1", "+2", "2e4", "20.0", "1,00", "1,,222", "₩20",
          "1000000000001", "3%","<img src=x>"];
        if (id === "percent") cases.push("100", "1,000");
        for (const value of cases) {
          await fill(id, value);
          await expect("invalid");
          assert.equal(await field(id).getAttribute("aria-invalid"), "true");
        }
        await fill(id, "");
        await expect(id === "checkout" ? "unknown" : "invalid");
      }
    }
    assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0);
    assert.equal(page.url(), report.href);
    assert.deepEqual(await context.cookies(), []);
  } finally {
    await context.close();
  }
  assert.deepEqual(issues, []);
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    for (const width of [1440, 821, 390, 360, 320]) await check(browser, width);
  } finally {
    await browser.close();
  }
  console.log("Offline discount check passed in Chromium at 5 widths.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
