"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const path = require("node:path"),
  fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const source = pathToFileURL(path.resolve(__dirname, "../docs/fold.ko.html")).href;
async function check(browser, width, images) {
  const page = await browser.newPage({
    viewport: { width, height: 930 },
    offline: true,
    serviceWorkers: "block",
  });
  const requests = [],
    errors = [];
  page.on("request", (req) => requests.push(req.url()));
  page.on("pageerror", (e) => errors.push(e.message));
  try {
    await page.goto(source);
    assert.equal(await page.textContent("#value"), "200 ms");
    assert.deepEqual(await page.locator(".n strong").allTextContents(), ["0", "25", "25", "0"]);
    if (images && width >= 390 && width !== 768)
      await page.screenshot({
        path: path.join(images, "OfferWatch-fold-" + width + ".png"),
        fullPage: true,
      });
    await page.click("button[data-ms='0']");
    assert.equal(await page.locator(".pass").count(), 101);
    await page.click("button[data-ms='500']");
    assert.equal(await page.textContent("#value"), "500 ms");
    await page.locator("#cut").press("ArrowRight");
    assert.equal(await page.textContent("#value"), "501 ms");
    let checks = 0;
    for (const name of ["fold", "fold-pace"]) {
      const { stores } = require("../results/measured/" + name + ".json");
      for (const [i, shop] of stores.entries()) {
        await page.selectOption("#shop", String(i));
        for (const [key, scene] of Object.entries(shop.cases)) {
          await page.selectOption("#scenario", key);
          const order =
            name === "fold"
              ? ["hs", "hb", "js", "jb"]
              : ["paced", "long"].includes(key)
                ? ["hb", "jb", "pb", "xb"]
                : ["js", "j3", "j5", "jb"];
          const rows = order.map((id) => scene.results.find((x) => x.id === id));
          const cuts = [0, 1, 199, 200, 201, 300, 500, 1000];
          const measured = await page.evaluate((cuts) => {
            const each = (fn) => Array.from(document.querySelectorAll(".track"), fn);
            return cuts.map((cut) => {
              const input = document.querySelector("#cut");
              input.value = cut;
              input.dispatchEvent(new Event("input"));
              const sets = each((el) => [
                Number(el.querySelector(".n strong").textContent),
                Array.from(el.querySelectorAll(".cells span"), (x) => x.className),
              ]);
              if (document.documentElement.scrollWidth > innerWidth) throw Error("overflow");
              return sets;
            });
          }, cuts);
          for (const [j, cut] of cuts.entries())
            for (const [k, row] of rows.entries()) {
              const spans = new Map(row.screen.runs.map(([sku, , t, l]) => [sku, l - t]));
              const state = scene.live.map(([sku]) =>
                !spans.has(sku) ? "blank" : spans.get(sku) >= cut ? "pass" : "brief",
              );
              assert.deepEqual(measured[j][k], [state.filter((x) => x === "pass").length, state]);
              checks++;
            }
          const details = await page.evaluate(() => {
            const pick = document.getElementById("sku");
            return Array.from(pick.options, (o) => {
              pick.value = o.value;
              pick.dispatchEvent(new Event("input"));
              return [
                o.textContent,
                Array.from(document.querySelectorAll(".stat strong"), (s) => s.textContent),
              ];
            });
          });
          for (const [idx, [sku, text]] of details.entries()) {
            assert.equal(sku, scene.live[idx][0]);
            assert.deepEqual(
              text,
              rows.map((r) => {
                const a = r.screen.runs.find((y) => y[0] === sku);
                return a ? a[3] - a[2] + " ms" : idx < r.discarded ? "첫 보고 누락" : "표시 없음";
              }),
            );
          }
        }
      }
    }
    await page.click("summary");
    assert.deepEqual(requests, [source]);
    assert.deepEqual(errors, []);
    console.log(width, checks, "rows and 2200 item details");
  } finally {
    await page.close();
  }
}
async function main() {
  const images = process.argv[2] === "--preview" ? path.resolve(__dirname, "../artifacts") : null;
  if (images) assert(fs.statSync(images).isDirectory());
  const browser = await chromium.launch();
  try {
    for (const w of [1240, 768, 390, 320]) await check(browser, w, images);
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
