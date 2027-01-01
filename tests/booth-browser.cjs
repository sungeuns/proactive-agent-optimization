"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const file = require("node:url").pathToFileURL(
  path.resolve(__dirname, "../docs/booth.ko.html"),
).href;

async function check(browser, width) {
  const page = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 950 },
  });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("request", (r) => {
    if (r.url() !== file) errors.push(r.url());
  });
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  const text = (id) => page.textContent("#" + id);
  const select = (id, key) => page.selectOption("#" + id, key);
  const layout = async () => {
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      String(width),
    );
  };
  const shot = async (id) => {
    if (process.env.BOOTH_SHOTS && [390, 1280].includes(width)) {
      await page.locator("#" + id).screenshot({
        path: path.join(process.env.BOOTH_SHOTS, id + "-" + width + ".png"),
      });
    }
  };
  const fraction = (f) =>
    page.locator("#fallback").evaluate((el, x) => {
      el.value = x;
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }, f);
  await page.goto(file);
  await layout();
  assert.equal(await text("pass"), "5 / 5");
  assert.equal(await text("multiple"), "12.12배");
  assert.equal(await text("poll"), "22,521회");
  assert.equal(await text("events"), "1,858회");
  assert.equal(await text("first"), "465건");
  assert.equal(await text("second"), "390건");
  assert.match(await text("margin"), /13\.9%.*57회/);
  await shot("calculator");
  await page.locator("#bars button").last().click();
  assert.match(await text("period"), /2021-01-15/);
  assert.equal(await text("poll"), "5,086회");
  assert.equal(await text("events"), "451회");
  await page.click("#all");
  assert.equal(await text("recover"), "390건");
  await select("stop", "sent");
  assert.equal(await text("recover"), "0건");
  assert.match(await text("loss"), /390건.*75건/);
  assert.equal(await text("events"), "1,858회");
  await shot("receipt");
  await select("mode", "keep");
  assert.equal(await text("pass"), "3 / 5");
  assert.equal(await text("events"), "2,221회");
  await select("mode", "separate");
  assert.equal(await text("pass"), "2 / 5");
  assert.equal(await text("events"), "2,306회");
  await select("mode", "inline");
  await fraction(10);
  assert.equal(await text("events"), "2,037.4회");
  assert.equal(await text("poll"), "22,616.2회");
  await fraction(25);
  assert.equal(await text("pass"), "3 / 5");
  await fraction(100);
  assert.equal(await text("poll"), "23,473회");
  assert.equal(await text("events"), "3,652회");
  assert.equal(await text("pass"), "0 / 5");
  await fraction(0);
  await page.fill("#extra", "58");
  assert.equal(await text("pass"), "4 / 5");
  await page.check("#common");
  assert.equal(await text("pass"), "5 / 5");
  await page.fill("#extra", "65");
  assert.equal(await text("pass"), "3 / 5");
  await page.click("#reset");
  await select("rule", "five2");
  await select("rate", "100");
  assert.equal(await text("events"), "17,510회");
  assert.equal(await text("poll"), "225,873회");
  await page.click("summary");
  assert.match(await text("formula"), /3,283건/);
  await select("markdown", "0");
  assert.equal(await text("first"), "18건");
  assert.equal(await text("second"), "12건");
  await layout();
  await select("markdown", "20");
  await select("rate", "10");
  await fraction(10);
  assert.match(await text("margin"), /4회/);
  await page.fill("#extra", "5");
  assert.equal(await text("pass"), "4 / 5");
  await layout();
  assert.match(await text("pairReport"), /총액 차이 1건, 구성만 다름 1건/);
  const input = await page.inputValue("#csv");
  await shot("pairs");
  await page.fill("#csv", input.split("\n").slice(0, 3).join("\n"));
  await page.click("#pairCheck");
  assert.match(await text("pairReport"), /일치 1건, 총액 차이 0건/);
  await page.fill("#csv", input.replace("9944", "=NO_ECHO"));
  await page.click("#pairCheck");
  assert.match(await text("pairReport"), /중단/);
  assert(!(await text("pairReport")).includes("NO_ECHO"));
  await page.click("#pairSample");
  assert.match(await text("pairReport"), /보류/);
  await layout();
  assert.deepEqual(errors, []);
  await page.close();
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 900, 1280].map((w) => check(browser, w)));
    console.log(
      browser.version(),
      "five offline layouts, date totals, fallback, receipts, 10x thresholds",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
