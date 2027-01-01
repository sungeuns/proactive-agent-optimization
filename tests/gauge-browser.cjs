"use strict";
const { chromium } = require("playwright");
const path = require("node:path"),
  fs = require("node:fs"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const file = pathToFileURL(path.resolve(__dirname, "../docs/gauge.ko.html")).href;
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
  page.setDefaultTimeout(5000);
  await page.goto(file);
  const scores = async (expected, n = 96) => {
    assert.deepEqual(
      await page.locator("#scores .row b").allTextContents(),
      expected.map((v) => v + " / " + n),
      String(issues),
    );
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  };
  await scores([8, 96, 16, 84, 96, 96]);
  if (process.env.GAUGE_SHOTS && [390, 1280].includes(width))
    await page.screenshot({
      path: path.join(process.env.GAUGE_SHOTS, "gauge-" + width + ".png"),
      fullPage: true,
    });
  for (const [b, n, expected] of [
    [9999, 96, [0, 96, 96]],
    [10000, 96, [96, 96, 96]],
    [10001, 94, [89, 89, 94]],
    [9998, 96, [0, 0, 0]],
    [9940, 0, [0, 0, 0]],
  ]) {
    if (b >= 9999) await page.click(`button[value="${b}"]`);
    else
      await page.locator("#cap").evaluate((el, b) => {
        el.value = b;
        el.dispatchEvent(new Event("input"));
      }, b);
    assert.deepEqual(
      await page.locator("#caps .row b").allTextContents(),
      expected.map((v) => v + " / " + n),
    );
    assert.equal(
      await page.textContent("#method"),
      b >= 9999 ? "새 카트와 화면 측정" : "기존 금액으로 계산",
    );
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  const grid = await page.evaluate(() => {
    const el = document.querySelector("#cap");
    const counts = [0, 0, 0];
    for (let b = 9940; b <= 10040; ++b) {
      el.value = b;
      el.dispatchEvent(new Event("input"));
      const text = document.querySelector("#spread").textContent;
      const [, first, eligible] = text.match(/(\d+) \/ (\d+)건/);
      counts[0] += +first;
      counts[1] += +eligible;
      counts[2] += parseInt(document.querySelector("#caps .row:last-child b").textContent, 10);
    }
    return counts;
  });
  assert.deepEqual(grid, [5112, 5704, 1455]);
  await page.selectOption("#shop", "1");
  await scores([4, 48, 15, 36, 48, 48], 48);
  await page.selectOption("#shop", "0");
  await scores([4, 48, 1, 48, 48, 48], 48);
  await page.selectOption("#shop", "all");
  await page.selectOption("#metric", "3");
  await scores([22, 96, 21, 96, 96, 96]);
  for (const n of [1, 7, 8, 40]) {
    await page.locator("#people").evaluate((el, n) => {
      el.value = n;
      el.dispatchEvent(new Event("input"));
    }, n);
    assert.equal(
      await page.locator("#alone").textContent(),
      (415 * n).toLocaleString("ko-KR") + "회",
    );
    assert.equal(
      await page.locator("#shared").textContent(),
      (2304 + 96 * n).toLocaleString("ko-KR") + "회",
    );
  }
  assert.match(await page.textContent("#summary"), /2,496.*1,210.*478/);
  assert.match(await page.textContent("#cross"), /8명/);
  const setRange = (selector, n) =>
    page.locator(selector).evaluate((el, v) => {
      el.value = v;
      el.dispatchEvent(new Event("input"));
    }, n);
  for (const [time, first] of [
    [3200, [96, 96, 96, 96, 94]],
    [500, [0, 0, 0, 0, 0]],
    [1600, [84, 0, 96, 96, 94]],
  ]) {
    await setRange("#elapsed", time);
    assert.deepEqual(
      await page.locator("#basisScores b").allTextContents(),
      first.map((v) => v + " / 96"),
    );
  }
  for (const [turn, cost] of [
    [0, "134회"],
    [1, "180~181회"],
    [6, "410~416회"],
    [24, "1,248회"],
  ]) {
    await setRange("#unknown", turn);
    assert.equal(await page.textContent("#basisSum"), cost);
    assert.equal(await page.textContent("#basisDirect"), "415회");
  }
  assert.equal(await page.textContent("#onTime"), "1,170 / 1,300");
  assert.equal(await page.textContent("#ever"), "1,294.5 / 1,300");
  await page.selectOption("#rule", "sent");
  assert.equal(await page.textContent("#ever"), "1,179 / 1,300");
  await page.selectOption("#rule", "ack");
  await page.selectOption("#retry", "independent");
  assert.equal(await page.textContent("#onTime"), "1,287 / 1,300");
  assert.match(await page.textContent("#comparison"), /11\.79/);
  await page.selectOption("#receipt", "1");
  assert.match(await page.textContent("#comparison"), /8\.63/);
  await page.selectOption("#retry", "same");
  assert.equal(await page.textContent("#onTime"), "1,170 / 1,300");
  await page.selectOption("#receipt", "0");
  await setRange("#loss", 0);
  assert.match(await page.textContent("#comparison"), /12\.41.*1\.56/);
  assert.match(await page.textContent("#requests"), /48,733/);
  await page.selectOption("#cadence", "ten");
  assert.match(await page.textContent("#comparison"), /4\.07.*1\.51/);
  assert.equal(await page.textContent("#ever"), "1,133 / 1,133");
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.match(await page.textContent("#groupSummary"), /104.*30.*192/);
  assert.match(await page.textContent("#groupExample"), /7회차.*2권역.*2번.*14번.*24번/);
  const downloadGroups = page.waitForEvent("download");
  await page.click("#exportGroups");
  const groupFile = await downloadGroups;
  const anon = JSON.parse(fs.readFileSync(await groupFile.path(), "utf8"));
  assert.equal(anon.rows.length, 122);
  assert.equal(anon.rows.filter((row) => row[6] === "missed").length, 18);
  assert.equal(anon.columns.length, 7);
  await groupFile.delete();
  assert.equal(await page.locator("#preview tbody tr").count(), 5);
  const d = page.waitForEvent("download");
  await page.click("#export");
  const download = await d;
  const data = JSON.parse(fs.readFileSync(await download.path(), "utf8"));
  assert.equal(data.rows.length, 144);
  assert(data.rows.every((v) => v.length === 5 && v.every(Number.isInteger) && v[3] !== v[4]));
  await download.delete();
  const example = page.waitForEvent("download");
  await page.click("#template");
  const template = await example;
  const contents = fs.readFileSync(await template.path());
  await template.delete();
  await page.setInputFiles("#file", { name: "check.csv", mimeType: "text/csv", buffer: contents });
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("40건"));
  assert.match(await page.textContent("#summary"), /40.*10.*7/);
  assert(await page.isDisabled("#exportGroups"));
  assert.equal(await page.textContent("#groupExample"), "");
  await page.selectOption("#source", "small");
  assert.match(await page.textContent("#summary"), /40.*10.*7/);
  await page.fill("#budget", "0");
  assert.match(await page.textContent("#summary"), /0건이/);
  await page.fill("#budget", "1.3");
  assert(await page.isHidden("#results"));
  await page.fill("#budget", "10000");
  await page.setInputFiles("#file", require.resolve("../examples/gauge/woocommerce.json"));
  await page.waitForFunction(() =>
    document.querySelector("#summary").textContent.includes("2,496"),
  );
  await page.setInputFiles("#file", {
    name: "secret-test.json",
    mimeType: "application/json",
    buffer: Buffer.from('{"secret-test":1}'),
  });
  await page.locator("#error").waitFor({ state: "visible" });
  assert(await page.isHidden("#results"));
  assert.equal(await page.textContent("#preview"), "");
  assert.equal(await page.textContent("#groupChecks"), "");
  assert.equal(await page.textContent("#groupExample"), "");
  assert(await page.isDisabled("#exportGroups"));
  assert(!(await page.textContent("body")).includes("secret-test"));
  await page.selectOption("#source", "sample");
  await page.locator("#seller summary").click();
  await scores([22, 96, 21, 96, 96, 96]);
  assert.deepEqual(issues, []);
  await page.close();
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 1280].map((w) => check(browser, w)));
    console.log(
      "Four viewport sizes, timing, fallback, 101 budgets, exception reports, upload, local export, reset and invalid inputs passed",
      browser.version(),
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
