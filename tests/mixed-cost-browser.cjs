"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const url = pathToFileURL(path.resolve(__dirname, "../research/mixed-cost.ko.html")).href;
const rows = require("../results/mixed-lists.json");
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [360, 820, 1280]) {
      const p = await browser.newPage({ offline: true, viewport: { width, height: 920 } });
      const requests = [],
        errors = [];
      p.on("request", (r) => requests.push(r.url()));
      p.on("pageerror", (e) => errors.push(e.message));
      await p.goto(url);
      assert.equal(await p.textContent("#ratio"), "1.99배");
      if (width === 1280 && process.argv.includes("--preview"))
        await p.screenshot({ path: "artifacts/OfferWatch-cost.ko.png", fullPage: true });
      await p.selectOption("#base", "currentHtml10");
      assert.equal(await p.textContent("#ratio"), "20.69배");
      await p.uncheck("#shared");
      assert.equal(await p.textContent("#ratio"), "10.38배");
      await p.selectOption("#forecast", "tooHigh4");
      assert.equal(await p.textContent("#ratio"), "발견 수 감소");
      await p.fill("#part", "0");
      assert.equal(await p.textContent("#ratio"), "발견 기회 없음");
      const cases = await p.evaluate((rows) => {
        const el = (k) => document.getElementById(k);
        let n = 0;
        for (const p of [0, 1, 10, 50, 100])
          for (const l of [100000, 101000])
            for (const m of ["pricedHtml10", "currentHtml10", "predictedHtml4"])
              for (const f of ["projected4", "tooLow4", "tooHigh4", "once4"])
                for (const shared of [false, true]) {
                  el("part").value = p;
                  el("limit").value = l;
                  el("base").value = m;
                  el("forecast").value = f;
                  el("shared").checked = shared;
                  el("part").dispatchEvent(new Event("input", { bubbles: true }));
                  const get = (mode, key) =>
                    p * rows[l][mode][key] + (100 - p) * rows[99999][mode][key];
                  const k = shared ? "shared" : "requests";
                  const want = !p
                    ? "발견 기회 없음"
                    : get(m, "first") !== get(f, "first")
                      ? "발견 수 감소"
                      : (get(m, k) / get(f, k)).toFixed(2) + "배";
                  if (
                    el("ratio").textContent !== want ||
                    document.documentElement.scrollWidth > innerWidth
                  )
                    throw Error("inconsistent scenario " + n);
                  n++;
                }
        return n;
      }, rows);
      assert.equal(cases, 240);
      assert.deepEqual(requests, [url]);
      assert.deepEqual(errors, []);
      console.log(width, cases, "cost and parity scenarios passed offline");
      await p.close();
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
