"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { recorder } = require("../tools/patrol.cjs");
const { methods } = require("../tools/stamp.js");
const trials = require("../results/measured/stamp-store.json");
const cases = require("../results/measured/stamp-screen.json");
const lab = require("../results/stamp.json");
const limits = require("../results/stamp-limits.json");
const panels = require("../results/stamp-history.json");
const target = pathToFileURL(path.resolve(__dirname, "../docs/patrol.ko.html")).href + "#return";
const fields = ["timely", "found", "checks"];
async function test(browser, width) {
  const page = await browser.newPage({
    viewport: { width, height: 940 },
    offline: true,
    serviceWorkers: "block",
  });
  const errors = [],
    requests = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (req) => requests.push(req.url().split("#")[0]));
  const fits = async () =>
    assert(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      "overflow " + width,
    );
  const val = (id) => page.textContent("#" + id);
  const download = async () => {
    const pending = page.waitForEvent("download");
    await page.click("#saveGap");
    const file = await pending;
    assert.equal(file.suggestedFilename(), "offerwatch-recovery.json");
    const raw = fs.readFileSync(await file.path(), "utf8");
    assert(!/example[.]|P01|sample.json|X34|X40|63122|04524|[.]jsonl|item_id|https?:/i.test(raw));
    return JSON.parse(raw);
  };
  const select = (id, k) => page.selectOption("#" + id, k);
  const rows = (id) =>
    page.locator("#" + id + " tr").evaluateAll((list) =>
      list.map((r) =>
        Array.from(r.cells)
          .slice(1)
          .map((cell) => Number(cell.textContent.replaceAll(",", ""))),
      ),
    );
  page.setDefaultTimeout(7000);
  try {
    await page.goto(target);
    await page.waitForSelector("#resume");
    assert.equal(await val("available"), "9,701원");
    assert.equal(await val("duration"), "1.967초");
    await fits();
    if (process.argv.includes("--preview") && [1240, 390].includes(width))
      await page.screenshot({
        path: path.resolve(__dirname, "../artifacts/OfferWatch-stamp-" + width + ".png"),
        fullPage: true,
      });
    assert.deepEqual(
      (await rows("labTable")).map((r) => r[1]),
      [6, 6, 5, 6, 7, 12, 12, 13],
    );
    for (const cap of [1, 2, 3, 4, 5, 6, 15]) {
      await select("labLimit", String(cap));
      const group = limits.stores[0];
      assert.deepEqual(
        await rows("labTable"),
        methods.map((k) =>
          fields.map((f) => group.special.mixed[cap][k][f] + group.default.mixed[cap][k][f]),
        ),
      );
      await fits();
    }
    for (const [index, shop] of cases.stores.entries()) {
      await select("device", { index });
      for (const each of shop.cases) {
        await select("case", each.role);
        const byMethod = Object.fromEntries(
          each.methods.map((k, i) => [k, each.screens[i].runs[0]]),
        );
        assert.deepEqual(
          await page.locator(".receiptBar small").allTextContents(),
          methods.map((key) => {
            const r = byMethod[key];
            return !r ? "없음" : ((r[3] - r[2]) / 1000).toFixed(3) + "초";
          }),
        );
        for (const key of ["json", "item", "stamp", "full", "change", "bit"]) {
          await select("wire", key);
          assert((await val("sampleWire")).includes(each.item));
          assert((await val("wireWhy")).length > 10);
          await fits();
        }
      }
      for (const [mask, indices] of Object.entries(trials.masks)) {
        if (width !== 1240 && !["mixed", "endpoints"].includes(mask)) continue;
        await select("mask", mask);
        assert.equal(await page.locator("#maskLine b:not(.missing)").count(), indices.length);
        for (const zone of ["special", "both", "default"]) {
          await select("zones", zone);
          const items = (zone === "both" ? ["special", "default"] : [zone]).map(
            (k) => lab.stores[index][k][mask],
          );
          assert.deepEqual(
            await rows("labTable"),
            methods.map((k) => fields.map((v) => items.reduce((n, r) => n + r.policies[k][v], 0))),
          );
        }
        await fits();
      }
    }
    for (const [index, file] of Object.values(panels.files).entries()) {
      await select("vintage", { index });
      for (const [pattern, samples] of Object.entries(file.full)) {
        if (pattern === "counts") continue;
        await select("pattern", pattern);
        assert.equal(await page.locator("#phase option").count(), samples.length);
        for (const [i, sample] of samples.entries()) {
          if (width !== 1240 && i !== samples.length - 1) continue;
          if (samples.length > 1) await select("phase", String(i));
          assert.deepEqual(
            await rows("historyTable"),
            ["price", "changed", "bit", "reset", "edit", "stamp", "exact"].map((key) =>
              fields.map((v) => sample[key][v]),
            ),
          );
        }
        await fits();
      }
    }
    await page.click('[data-mode="input"]');
    await page.click("#mock");
    await page.click("#privateGap summary");
    await page.waitForSelector("#privateTable tr");
    assert.match(await val("privateSummary"), /대상 4개/);
    const demo = await download();
    assert.equal(demo.source, "가상 예시");
    assert.equal(demo.totals.known, 4);
    assert.equal(demo.budgetMinor, 2000);
    await page.fill("#budget", "1.2");
    assert(await page.isDisabled("#saveGap"));
    await page.fill("#budget", "17.99");
    assert.match(await val("privateSummary"), /첫 구간 0건/);
    await select("gone", "0");
    await select("back", "3");
    assert((await rows("privateTable")).flat().every((x) => x === 0));
    const offline = await download();
    assert.equal(offline.firstMissed, 1);
    assert.equal(offline.resumedAt, null);
    assert.equal(offline.totals.visible, 0);
    await page.click("#clear");
    assert.equal(await val("privateSummary"), "");
    assert.equal(await val("privateTable"), "");
    await select("format", "trace");
    const r = recorder();
    trials.stores[0].samples.forEach(r.push);
    await page.setInputFiles("#files", {
      name: "sample.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(r.finish())),
    });
    await page.click("#read");
    await page.click("#privateGap summary");
    await page.waitForSelector("#privateTable tr");
    for (const zone of ["special", "default"]) {
      await select("area", zone);
      const result = lab.stores[0][zone].firstGap;
      const out = await download();
      assert.deepEqual(out, {
        version: "stamp-report-1",
        source: "내 관측",
        format: zone,
        budgetMinor: 10000,
        checksPerDevice: 15,
        firstMissed: 2,
        resumedAt: 3,
        totals: result,
      });
      assert.deepEqual(
        await rows("privateTable"),
        methods.map((k) => fields.map((v) => result.policies[k][v])),
      );
    }
    await fits();
    await select("privateLimit", "2");
    const capped = await download();
    assert.equal(capped.checksPerDevice, 2);
    assert.deepEqual(
      await rows("privateTable"),
      methods.map((k) => fields.map((f) => limits.stores[0].default.firstGap[2][k][f])),
    );
    await page.click('[data-mode="return"]');
    assert.equal(await val("privateSummary"), "");
    assert.equal(await page.inputValue("#files"), "");
    assert.deepEqual(requests, [target.split("#")[0]]);
    assert.deepEqual(errors, []);
    console.log("Stamp offline", width, "OK");
  } finally {
    await page.close();
    if (errors.length) console.error(errors);
  }
}
(async () => {
  const browser = await chromium.launch();
  try {
    for (const w of [1240, 390, 320, 768]) await test(browser, w);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
