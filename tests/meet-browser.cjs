"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const W = require("../tools/when.js"),
  M = require("../tools/meet.js");
const t = 1800000000,
  scope = { store: "local", country: "KR", currency: "KRW", edition: "one" };
const first = W.publish({ scope, created: t, windows: [["LAMP", t + 240, t + 480]], approved: true });
const utc = (s) => new Date((t + s) * 1000).toISOString();
const url = pathToFileURL(path.resolve(__dirname, "../docs/aisle.ko.html")).href;
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [360, 800, 1280]) {
      const p = await browser.newPage({
        viewport: { width, height: 960 },
        offline: true,
        serviceWorkers: "block",
        timezoneId: "Asia/Seoul",
      });
      p.setDefaultTimeout(5500);
      const errors = [],
        net = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("request", (r) => net.push(r.url()));
      await p.clock.install({ time: new Date(t * 1000) });
      await p.goto(url + "#meet");
      await p.waitForSelector("#meetGrid span");
      const score = () => p.textContent("#meetScore");
      assert.equal(await score(), "4 / 4");
      assert.ok(
        await p.evaluate(() =>
          Array.from(document.querySelectorAll("#meetGrid .low, #meetGrid .sale")).every(
            (el) => el.getBoundingClientRect().height > 20,
          ),
        ),
      );
      assert.match(await p.textContent("#meetSale"), /2개/);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (process.argv[2] === "--preview" && width === 1280)
        await p.screenshot({ fullPage: true, path: "artifacts/OfferWatch-meet.ko.png" });
      await p.check("#meetSleep");
      assert.equal(await score(), "3 / 4");
      await p.uncheck("#meetSleep");
      await p.check("#meetLate");
      assert.equal(await score(), "3 / 3");
      await p.selectOption("#meetBudget", "1");
      assert.equal(await score(), "1 / 3");
      await p.setInputFiles("#meetFile", {
        name: "not-for-publication.json",
        mimeType: "application/json",
        buffer: Buffer.from(first),
      });
      await p.fill("#meetPeriods", utc(360) + " / " + utc(300));
      await p.click("#meetBuild");
      assert.ok(await p.isHidden("#meetReview"));
      await p.fill("#meetPeriods", utc(300) + " / " + utc(520));
      await p.click("#meetBuild");
      await p.waitForSelector("#meetList tr");
      assert.ok(await p.isDisabled("#meetSave"));
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await p.check("#meetApprove");
      const [download] = await Promise.all([p.waitForEvent("download"), p.click("#meetSave")]);
      const data = fs.readFileSync(await download.path(), "utf8");
      await download.delete();
      assert.equal(
        data,
        M.publish({ notice: first, benefits: [[t + 300, t + 520]], approved: true }),
      );
      const review = M.review(data, {
        scope,
        approved: true,
        items: ["LAMP"],
        registeredAt: t,
        created: t,
        until: t + 700,
        reserve: 10,
        budget: 1,
        slots: [t + 240, t + 300, t + 400],
      });
      assert.deepEqual(review.combined.times, [t + 300]);
      await p.fill("#meetPeriods", "");
      assert.ok(await p.isHidden("#meetReview"));
      await p.click("#carryTab");
      await p.selectOption("#carryKind", "onceBelow");
      assert.equal(await p.textContent("#carryQuote"), "100,000원");
      await p.click("#todayTab");
      await p.waitForSelector("#fitRows tr", { state: "attached" });
      await p.click("#preflightTitle");
      assert.equal(await p.locator("#fitRows tr").count(), 5);
      assert.equal(await p.locator("#fitRows tr.picked td").first().textContent(), "4");
      await p.selectOption("#parts", "1");
      await p.waitForFunction(
        () => document.querySelector("#fitRows .picked td")?.textContent === "1",
      );
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await p.click("#meetTab");
      assert.equal(await p.inputValue("#meetFile"), "");
      assert.deepEqual(errors, []);
      assert.deepEqual(
        net.map((x) => x.split("#")[0]),
        [url],
      );
      console.log(width, "schedule, private preview, file export, grouped preflight, offline passed");
      await p.close();
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
