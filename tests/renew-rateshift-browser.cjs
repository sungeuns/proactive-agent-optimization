"use strict";
const fs = require("node:fs");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { runInNewContext } = require("node:vm");
const file = path.resolve(__dirname, "../docs/renew-rateshift.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(html, /innerHTML|\b(?:href|src)=|localStorage|fetch\(/i);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const calculate = runInNewContext(model + "\nsimulate");
const prices = [
  99000, 96000, 95000, 97000, 98000, 94000, 94999, 98001, 99999, 100000, 100001,
  93000,
];
const modes = ["unit", "totals", "rule", "fixed"];
const listed = ({ rows, checks, hit, miss, error }) => [
  rows,
  checks,
  hit,
  miss,
  error,
];
const base = [
  [0, 0, 0, 4, 0],
  [7, 3, 3, 1, 0],
  [1, 3, 3, 1, 0],
  [1, 3, 3, 1, 0],
];
const stale = [
  [0, 0, 0, 4, 0],
  [7, 3, 3, 1, 0],
  [1, 3, 2, 2, 0],
  [3, 3, 3, 1, 0],
];
const already = [
  [0, 0, 0, 4, 0],
  [7, 4, 4, 0, 0],
  [1, 4, 3, 1, 1],
  [3, 4, 4, 0, 0],
];
const same = modes.map(() => [0, 0, 0, 0, 0]);
const cases = { base, stale, already, same };
// The exact KRW interval gives an independent oracle for eligibility.
let trials = 0;
for (let limit = 90000; limit <= 100000; limit += 500) {
  for (let cap = 92000; cap <= 105000; cap += 500) {
    for (let budget = 0; budget <= 12; budget++) {
      for (const drift of [false, true]) {
        trials++;
        const results = calculate(limit, cap, budget, drift);
        const eligible = (p) =>
          p >= Math.max(cap - 3999, limit) && p <= Math.min(cap, 99999);
        const matches = prices.filter(eligible).length;
        const changed = prices.filter((p) => p >= limit && p < 100000).length;
        const version = Number(limit < 100000);
        const rows = {
          unit: 0,
          totals: changed,
          rule: version,
          fixed: version + 2 * Number(drift),
        };
        for (const key of modes) {
          const result = results[key];
          assert.equal(result.results.length, 12);
          assert.equal(result.rows, rows[key]);
          assert.equal(result.hit + result.miss, matches);
          assert(result.checks <= budget);
          let checks = 0,
            hit = 0,
            error = 0;
          for (const [index, price] of prices.entries()) {
            const x = result.results[index];
            const memory = drift && index < 2 ? [95000, 99000][index] : price;
            assert.equal(x.memory, memory);
            assert.equal(x.price, price);
            assert.equal(x.eligible, eligible(price));
            const checked =
              key !== "unit" &&
              eligible(key === "rule" ? memory : price) &&
              checks < budget;
            const notify =
              checked && price <= (price >= limit ? cap : cap - 4000);
            assert.equal(x.checked, checked);
            assert.equal(x.alert, notify);
            if (checked) checks++;
            if (notify) {
              if (eligible(price)) hit++;
              else error++;
            }
          }
          assert.deepEqual(listed(result), [
            rows[key],
            checks,
            hit,
            matches - hit,
            error,
          ]);
          if (
            key === "totals" ||
            key === "fixed" ||
            (!drift && key === "rule")
          ) {
            assert.equal(hit, Math.min(matches, budget));
            assert.equal(error, 0);
          }
        }
      }
    }
  }
}
console.log(trials, "RateShift scenarios verified");
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 680, 820, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 940 },
        offline: true,
      });
      const url = pathToFileURL(process.env.OW_RATESHIFT_COPY || file).href;
      const errors = [];
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (msg) => {
        if (msg.type() === "error") errors.push(msg.text());
      });
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const read = () =>
        at("rows").evaluate((body) =>
          [...body.rows].map((row) =>
            [...row.querySelectorAll("td")].map((x) => Number(x.textContent)),
          ),
        );
      const fits = async () => {
        assert(
          await page.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth &&
              [...document.querySelectorAll("section,button")].every(
                (n) => n.scrollWidth <= n.clientWidth + 1,
              ),
          ),
          "unexpected overflow at " + width,
        );
      };
      assert.deepEqual(await read(), base);
      assert.equal(
        await at("band").innerText(),
        "새로 가능한 상품가 · 95,000원 ~ 98,000원",
      );
      assert.equal(await at("items").locator("tr").count(), 12);
      if (process.env.OW_PREVIEW && [390, 1280].includes(width)) {
        await page.screenshot({
          path: path.join(process.env.OW_PREVIEW, width + ".png"),
        });
      }
      for (const [preset, expected] of Object.entries(cases)) {
        await at(preset).click();
        assert.equal(await at(preset).getAttribute("aria-pressed"), "true");
        assert.deepEqual(await read(), expected);
        if (preset === "stale")
          assert.match(
            await at("hint").innerText(),
            /A 상품.*95,000원.*99,000원/,
          );
        if (preset === "already")
          assert.match(
            await at("hint").innerText(),
            /B 상품.*103,000원.*100,000원/,
          );
        if (process.env.OW_PREVIEW && preset === "already" && width === 1280)
          await page.screenshot({
            fullPage: true,
            path: path.join(process.env.OW_PREVIEW, "stale.png"),
          });
        await fits();
        for (const [index, key] of modes.entries()) {
          await at(key).click();
          assert.equal(await at(key).getAttribute("aria-pressed"), "true");
          assert.equal(
            await at("rows").locator("button[aria-pressed=true]").count(),
            1,
          );
          const [rows, checks, hit, miss, error] = expected[index];
          assert.match(
            await at("detailTitle").innerText(),
            new RegExp(rows + "행"),
          );
          assert.equal(await at("map").locator("li").count(), 12);
          for (const [state, count] of Object.entries({ hit, miss, error })) {
            assert.equal(
              await at("map")
                .locator("[data-state=" + state + "]")
                .count(),
              count,
            );
          }
          assert.equal(await at("hit").innerText(), String(hit));
          assert.equal(await at("total").innerText(), String(hit + miss));
          assert.match(
            await at("subtitle").innerText(),
            new RegExp(checks + "회 확인"),
          );
          await fits();
        }
      }
      await at("base").click();
      await at("drift").check();
      assert.deepEqual(await read(), stale);
      await at("budget").press("Home");
      assert.equal(await at("budgetText").innerText(), "0회");
      assert.deepEqual((await read())[3], [3, 0, 0, 4, 0]);
      await at("budget").press("End");
      await at("cap").press("ArrowUp");
      await at("limit").press("ArrowUp");
      assert.equal(await at("capText").innerText(), "98,500원");
      assert.equal(await at("limitText").innerText(), "95,500원");
      assert.equal(await at("budgetText").innerText(), "12회");
      assert.deepEqual((await read())[3], [3, 4, 4, 0, 0]);
      await at("limit").press("End");
      assert.match(await at("band").innerText(), /없음/);
      await page.locator("summary").click();
      assert(await page.locator("details ul").isVisible());
      await fits();
      await page.close();
      assert.deepEqual(errors, []);
      console.log(width, "RateShift offline checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((err) => {
    console.error(err);
    process.exitCode = 1;
  });
