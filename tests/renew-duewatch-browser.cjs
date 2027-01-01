"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-duewatch.ko.html");
const copy = process.env.OW_DUEWATCH_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const program = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { PRESET, GOODS, create, simulate, advance, nextWake } = runInNewContext(
  program + "\n;({PRESET,GOODS,create,simulate,advance,nextWake})",
);
const clean = (v) => JSON.parse(JSON.stringify(v));
const run = (options) => simulate({ ...PRESET, ...options });
const totals = (opts) =>
  clean(run(opts).ways.map((w) => [w.hits, w.wakes.length, w.checks]));
assert.deepEqual(totals({}), [
  [3, 4, 5],
  [2, 3, 3],
  [4, 5, 6],
  [2, 7, 23],
]);
assert.deepEqual(totals({ lag: -1 })[2], [3, 4, 5]);
assert.deepEqual(totals({ lag: 1000 })[1], [0, 1, 1]);
assert.deepEqual(totals({ cost: 800 })[2], [3, 5, 6]);
assert.deepEqual(totals({ cap: 40000 })[2], [1, 5, 6]);
assert.deepEqual(totals({ cap: 60000 })[2], [5, 5, 6]);
assert.deepEqual(totals({ period: 500 })[3], [3, 14, 45]);
assert.deepEqual(totals({ period: 2000 })[3], [1, 3, 9]);
for (const [key, val] of [
  ["cap", "50000"],
  ["period", 0],
  ["cost", -1],
  ["lag", true],
])
  assert.throws(() => run({ [key]: val }));
assert.throws(() => simulate(PRESET, 8001));
const active = create(PRESET);
advance(active, 1750);
assert.equal(active.ways[2].items[3].due, 5100);
assert.equal(active.ways[0].items[3].due, 3200);
advance(active, 2400);
assert.equal(nextWake(active.ways[0]), 3200);
assert.equal(nextWake(active.ways[2]), 4400);
advance(active, 3950);
assert.equal(nextWake(active.ways[2]), 5100);
assert.throws(() => advance(active, 3900));
assert.throws(() => advance(active, NaN));
const deadline = create(PRESET);
advance(deadline, 1700);
advance(deadline, 2000);
assert.equal(deadline.ways[2].items[2].outcome, "검산 중 마감");
assert.equal(deadline.ways[2].hits, 0);
const jump = create(PRESET);
advance(jump, 8000);
assert.ok(jump.ways.every((w) => w.hits === 0 && w.wakes.length === 0));
let comparisons = 0;
for (const cap of [40000, 50000, 60000])
  for (const lag of [0, -1, 1000])
    for (const cost of [300, 800])
      for (const period of [500, 1000, 2000])
        for (const step of [50, 87, 213, 620]) {
          const state = create({ cap, lag, cost, period });
          for (let t = step; t < 8000; t += step) advance(state, t);
          advance(state, 8000);
          for (const [method, w] of state.ways.entries()) {
            const checks = Array.from(GOODS, () => []);
            let last = 0;
            for (const wake of w.wakes) {
              assert.ok(wake.time > last);
              last = wake.time;
              assert.ok(wake.checked.length > 0);
              assert.equal(new Set(wake.checked).size, wake.checked.length);
              for (const id of wake.checked) {
                const g = GOODS[id];
                assert.ok(
                  wake.time < g.close && wake.time < (g.revoke ?? Infinity),
                );
                checks[id].push(wake.time);
              }
            }
            assert.equal(w.checks, checks.flat().length);
            assert.equal(
              w.hits,
              w.items.filter((it) => it.outcome === "포착").length,
            );
            for (const [id, g] of GOODS.entries()) {
              const it = w.items[id];
              assert.ok(it.outcome);
              assert.equal(it.tries, checks[id].length);
              if (it.outcome === "포착") {
                const check = checks[id].at(-1);
                assert.ok(
                  check >= g.open &&
                    check + cost <= it.when &&
                    it.when < g.close,
                );
                assert.ok(g.cost + 3000 <= cap && !g.revoke);
              }
              if (g.id === "bag") assert.equal(it.outcome, "철회");
              if (method === 1 && !g.event) assert.equal(it.tries, 0);
              if (g.id === "buds" && lag === -1 && method !== 3)
                assert.notEqual(it.outcome, "포착");
              comparisons++;
            }
          }
        }
assert.equal(comparisons, 5184);
console.log(comparisons + " timing and eligibility comparisons passed");
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [320, 390, 411, 700, 701, 950, 951, 1280]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 900 },
      });
      const errors = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (k) => page.locator("#" + k),
        content = (k) => at(k).textContent(),
        click = (k) => at(k).click();
      const fit = async () => {
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,select,label,ol,li,div,small,b,span,h1,h2,strong,footer",
            ),
          ]
            .filter(
              (x) =>
                x.scrollWidth > x.clientWidth + 1 &&
                getComputedStyle(x).display !== "inline",
            )
            .map((x) => [x.tagName, x.id, x.className]),
        );
        assert.deepEqual(
          over,
          [],
          width + "px overflow " + JSON.stringify(over),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "duewatch-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      const count = async (i) =>
        clean(
          (
            await at("way" + i)
              .locator(".count")
              .allTextContents()
          ).map((s) => s.replace(/\s+/g, "")),
        );
      assert.equal(await at("way2").getAttribute("aria-pressed"), "true");
      assert.deepEqual(await count(2), ["0", "0", "0/4"]);
      await preview("start");
      await at("instant").press("Enter");
      assert.deepEqual(await count(2), ["5", "6", "4/4"]);
      assert.deepEqual(await count(3), ["7", "23", "2/4"]);
      assert.match(await content("plug"), /한도 초과/);
      assert.match(await content("bag"), /철회/);
      assert.equal(await at("history").locator("li").count(), 5);
      await preview("result");
      await at("way0").press("Space");
      assert.match(await content("buds"), /놓침/);
      await click("way2");
      await at("lag").selectOption("-1");
      assert.match(await content("buds"), /누락/);
      await at("lag").selectOption("1000");
      assert.match(await content("buds"), /마감 뒤/);
      await at("cost").selectOption("800");
      assert.match(await content("lamp"), /검산 중 마감/);
      await at("cap").selectOption("60000");
      assert.match(await content("plug"), /포착/);
      await at("period").selectOption("500");
      await click("way3");
      await at("receipts").locator("summary").click();
      await at("guide").locator("summary").click();
      await fit();
      await click("reset");
      assert.equal(await at("cap").inputValue(), "50000");
      assert.deepEqual(await count(2), ["0", "0", "0/4"]);
      await at("play").press("Enter");
      assert.ok(await at("lag").isDisabled());
      await at("play").press("Enter");
      assert.match(await content("state"), /중단/);
      assert.equal(await content("elapsed"), "0.0");
      await click("play");
      await page.evaluate(() => {
        Object.defineProperty(document, "hidden", {
          configurable: true,
          value: true,
        });
        document.dispatchEvent(new Event("visibilitychange"));
        delete document.hidden;
      });
      assert.match(await content("state"), /벗어나/);
      assert.deepEqual(await count(2), ["0", "0", "0/4"]);
      await click("play");
      await click("instant");
      assert.deepEqual(await count(2), ["5", "6", "4/4"]);
      if (width === 1280) {
        await click("play");
        await page.waitForFunction(
          () =>
            document.getElementById("state").textContent === "8초 재생 완료",
          null,
          { timeout: 12000 },
        );
        assert.equal(await content("elapsed"), "8.0");
        assert.match(await content("bag"), /철회/);
        assert.ok(await at("lag").isEnabled());
        assert.ok((await at("history").locator("li").count()) >= 2);
        await fit();
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-DueWatchTools.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px duewatch interaction checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
