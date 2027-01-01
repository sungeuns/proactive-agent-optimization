"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const source = pathToFileURL(path.resolve(__dirname, "../docs/fare.ko.html")).href;
const early = require("../results/measured/fare.json").stores;
const timing = require("../results/measured/fare-late.json").stores;
const shown = (r, cut) => r.runs.filter(([, , a, b]) => b - a >= cut).length;
async function check(browser, width) {
  const page = await browser.newPage({
    viewport: { width, height: 960 },
    offline: true,
    serviceWorkers: "block",
  });
  const requests = [],
    errors = [];
  page.on("request", (r) => requests.push(r.url()));
  page.on("pageerror", (e) => errors.push(e.message));
  page.setDefaultTimeout(3500);
  try {
    await page.goto(source);
    const fit = async () =>
      assert(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        "overflow " + width,
      );
    const display = async () =>
      page
        .locator("#matrix .row")
        .evaluateAll((rows) =>
          rows.map((r) => [+r.children[2].innerText, +r.children[3].innerText]),
        );
    assert.deepEqual(await display(), [
      [0, 5],
      [5, 5],
      [25, 25],
      [25, 25],
    ]);
    assert.equal(await page.textContent("#amount"), "100,000원");
    await fit();
    const snap = async (name) => {
      if (process.argv.includes("--preview") && [390, 1240].includes(width))
        await page.screenshot({
          path: path.join(__dirname, "../artifacts/OfferWatch-fare-" + name + width + ".png"),
          fullPage: true,
        });
    };
    await snap("");
    await page.selectOption("#sku", "A2");
    assert.equal(await page.textContent("#amount"), "98,000원");
    assert.equal(await page.locator(".chosen").count(), 4);
    await page.selectOption("#sku", "A0");
    if (width === 1240)
      for (const [i, store] of early.entries()) {
        await page.selectOption("#shop", String(i));
        for (const [key, c] of Object.entries(store.cases)) {
          await page.selectOption("#scenario", key);
          for (const cut of [0, 200, 500]) {
            await page.selectOption("#cut", String(cut));
            const want = ["base", "device", "seller", "both"].map((id) => {
              const r = c.results.find((row) => row.id === id);
              return [shown(r.screen, cut), r.checks.flatMap((e) => e.items).length];
            });
            assert.deepEqual(await display(), want);
          }
        }
      }
    await page.selectOption("#scenario", "twice");
    await page.selectOption("#cut", "200");
    await page.selectOption("#shop", "0");
    assert.deepEqual(await display(), [
      [0, 25],
      [20, 25],
      [0, 5],
      [5, 5],
    ]);
    await page.click('[data-view="timing"]');
    await page.selectOption("#duration", "1000");
    await fit();
    await snap("timing-");
    if (width === 1240)
      for (const [i, store] of timing.entries()) {
        await page.selectOption("#shop", String(i));
        for (const fee of [4000, 6000])
          for (const d of [1000, 2000])
            for (const cut of [0, 200, 500]) {
              await page.selectOption("#final", String(fee));
              await page.selectOption("#duration", String(d));
              await page.selectOption("#cut", String(cut));
              const want = ["early", "lead", "wait"].map((mode) => {
                const r = store.cases.find(
                  (x) => x.final === fee && x.duration === d && x.mode === mode,
                );
                return [r.record.sent, shown(r.screen, cut)];
              });
              assert.deepEqual(
                await page
                  .locator("#durations .row")
                  .evaluateAll((rows) =>
                    rows.map((r) => [+r.children[2].innerText, +r.children[3].innerText]),
                  ),
                want,
              );
            }
      }
    await page.click('[data-view="model"]');
    assert.deepEqual(await display(), [
      [0, 25],
      [20, 25],
      [0, 5],
      [5, 5],
    ]);
    await page.locator("#last").press("End");
    assert.equal(await page.textContent("#lastVal"), "8,000원");
    assert.deepEqual(await display(), [
      [0, 25],
      [0, 25],
      [0, 5],
      [0, 5],
    ]);
    await page.locator("#free").press("Home");
    assert.deepEqual(await display(), [
      [0, 25],
      [25, 25],
      [25, 25],
      [25, 25],
    ]);
    await page.locator("#budget").press("Home");
    assert.deepEqual(await display(), [
      [0, 0],
      [0, 0],
      [5, 5],
      [5, 5],
    ]);
    await fit();
    await page.click('[data-view="measured"]');
    assert.deepEqual(await display(), [
      [0, 25],
      [20, 25],
      [0, 5],
      [5, 5],
    ]);
    await page.click('[data-view="mix"]');
    await fit();
    const ratio = () => page.locator("#projection .row strong").last().textContent();
    await page.click("#observed");
    assert.equal(await ratio(), "2.83×");
    assert.deepEqual(await page.locator("#projection .row span").allTextContents(), [
      "300",
      "600",
      "800",
      "850",
    ]);
    await page.click("#single");
    await page.locator("#fixed").press("Home");
    assert.equal(await ratio(), "11.00×");
    await page.locator("#fixed").press("ArrowRight");
    assert.equal(await ratio(), "10.00×");
    await page.locator("#fixed").press("End");
    assert.equal(await ratio(), "1.00×");
    await page.locator("#fixed").press("Home");
    await page.locator("#repeat").press("End");
    assert.equal(await ratio(), "—");
    assert.equal(await page.locator("#projection .row span").last().textContent(), "250");
    await page.click('[data-view="measured"]');
    await fit();
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [source]);
    console.log("Offline", width, "OK");
  } finally {
    await page.close();
  }
}
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [320, 390, 768, 1240]) await check(browser, width);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
