"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const A = require("../tools/aisle.js"),
  C = require("../tools/carry.js"),
  { subscribe } = require("../tools/carry_agent.cjs");
const root = path.resolve(__dirname, "..");
const pagePath = fs.existsSync(path.join(root, "docs/aisle.ko.html"))
  ? "docs/aisle.ko.html"
  : "aisle.ko.html";
const url = pathToFileURL(path.join(root, pagePath)).href;
const scope = { store: "local", country: "KR", currency: "KRW", edition: "one" };
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [360, 800, 1280]) {
      const p = await browser.newPage({
        viewport: { width, height: 980 },
        offline: true,
        serviceWorkers: "block",
        timezoneId: "Asia/Seoul",
      });
      const errors = [],
        requests = [];
      p.on("pageerror", (err) => errors.push(err.message));
      p.on("request", (req) => requests.push(req.url()));
      p.setDefaultTimeout(6500);
      const t = 1800000000;
      await p.clock.install({ time: new Date(t * 1000) });
      await p.goto(url + "#carry");
      await p.waitForSelector("#carryQuote");
      assert.equal(await p.textContent("#carryQuote"), "100,000원");
      await p.selectOption("#carryKind", "drops");
      assert.equal(await p.textContent("#carryRows"), "가방");
      assert.equal(await p.textContent("#carryQuote"), "생략");
      await p.selectOption("#carryKind", "below");
      await p.selectOption("#carryBag", "90000");
      assert.equal(await p.textContent("#carryBytes"), "0 B");
      await p.check("#carryTerms");
      assert.equal(await p.textContent("#carryQuote"), "100,000원");
      await p.selectOption("#carryFee", "3000");
      assert.equal(await p.textContent("#carryRows"), "없음");
      await p.check("#carryAgain");
      assert.equal(await p.textContent("#carryQuote"), "101,000원");
      await p.selectOption("#carryPrice", "");
      assert.equal(await p.textContent("#carryQuote"), "생략");
      const data = [110000, 96000, 98000].map((v, i) => {
        const observedAt = t - 200 + i * 100;
        return A.create({
          scope,
          parts: 1,
          step: observedAt,
          observedAt,
          validUntil: observedAt + 100,
          prices: [
            ["LAMP", String(v)],
            ["BAG", "91000"],
          ],
          approved: true,
        });
      });
      const load = (list) =>
        p.setInputFiles(
          "#carryFiles",
          list.map((s, i) => ({
            name: "PRIVATE-" + i + ".txt",
            mimeType: "text/plain",
            buffer: Buffer.from(s),
          })),
        );
      await load([...data].reverse());
      await p.click("#carryBuild");
      await p.waitForFunction(() =>
        document.querySelector("#carryStatus").textContent.includes("없습니다"),
      );
      await p.check("#carryTermsChanged");
      await p.click("#carryBuild");
      await p.waitForSelector("#carryOutput");
      assert.ok(await p.isDisabled("#carrySave"));
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await p.check("#carryConsent");
      const [file] = await Promise.all([p.waitForEvent("download"), p.click("#carrySave")]);
      const text = fs.readFileSync(await file.path(), "utf8");
      await file.delete();
      assert.doesNotMatch(text, /PRIVATE|91000|96000|110000/);
      assert.deepEqual(C.read(text, { scope, parts: 1, index: 0 }).prices, [["LAMP", "98000"]]);
      const grant = {
        scope,
        parts: 1,
        index: 0,
        registeredStep: t - 200,
        registeredAt: t - 200,
        until: t + 200,
        reserve: 5,
        maxAge: 100,
        maxMessages: 2,
        maxReads: 0,
        approved: true,
        localId: "demo",
        items: [{ item: "LAMP", price: "110000", ceiling: "100000", approved: true }],
      };
      const agent = subscribe(grant);
      const [task] = agent.receive(text, t + 1).tasks;
      const quote = {
        ...scope,
        forTask: task,
        step: t,
        item: "LAMP",
        available: true,
        quantity: 1,
        observedAt: t + 2,
        price: "98000",
        extra: "2000",
        total: "100000",
      };
      assert.ok(agent.accepts(task, quote, t + 2));
      assert.equal(subscribe(grant, agent.checkpoint()).receive(text, t + 3).state, "closed");
      await p.clock.fastForward(101000);
      assert.ok(await p.isDisabled("#carrySave"));
      assert.ok(await p.isHidden("#carryOutput"));
      await load([data[0], data[0]]);
      assert.ok(!(await p.isChecked("#carryTermsChanged")));
      await p.click("#carryBuild");
      await p.waitForSelector("#carryStatus.error");
      await p.click("#whenTab");
      await p.waitForSelector("#timeline");
      assert.equal(await p.inputValue("#carryFiles"), "");
      await p.click("#todayTab");
      await p.waitForSelector("#output");
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
      await p.close();
      console.log(
        "offline seller review, delivery fee, expiry, private quote and restart passed",
        width,
      );
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
