"use strict";
// Exercise the real local page without requesting a network resource.
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const source = require("../results/dispatch-demand.json");
const target = pathToFileURL(path.resolve(__dirname, "../docs/dispatch.ko.html")).href;
const plain = (text) => Number(text.replaceAll(",", ""));
const label = (key) => {
  const [order, size] = key.split("-");
  return (
    (order === "popular" ? "인기순" : "번호순") +
    " · " +
    Number(size).toLocaleString("ko-KR") +
    "행"
  );
};
const names = ["popular", "id"].flatMap((sort) => [100, 500, 2000].map((n) => sort + "-" + n));

async function test(browser, width) {
  const page = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 940 },
  });
  const requests = [],
    errors = [];
  page.on("request", (req) => requests.push(req.url()));
  page.on("pageerror", (err) => errors.push(String(err)));
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(msg.text());
  });
  page.setDefaultTimeout(7000);
  const checkFit = async () => {
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert(extra <= 0, "page overflow at " + width + " by " + extra);
    assert.deepEqual(errors, []);
  };
  try {
    await page.goto(target);
    await page.waitForSelector("#results");
    await page.evaluate(() => document.fonts.ready.then(() => true));
    assert.equal(await page.textContent("#winner"), label("popular-100"));
    assert.equal(await page.textContent("#cost"), "343,530");
    assert.equal(await page.textContent("#factor"), "8.47배");
    assert.equal(await page.getAttribute("header a", "href"), "patrol.ko.html#rung");
    await checkFit();
    if (process.argv.includes("--preview") && [390, 1240].includes(width)) {
      await page.screenshot({
        path: path.resolve(__dirname, "../artifacts/OfferWatch-dispatch-" + width + ".png"),
        fullPage: true,
      });
    }
    await page.click('[data-id="popular-2000"]');
    assert.equal(await page.textContent("#factor"), "111.11배");
    assert.equal(await page.textContent('[data-cut="512"] td:last-child'), "1,170");
    await page.selectOption("#basis", "productsPerDoc");
    assert.equal(await page.textContent('[data-cut="100"] td:last-child'), "1,867");
    for (const [n, expected] of [
      ["56.684", "popular-100"],
      ["56.685", "popular-500"],
      ["56.942", "popular-500"],
      ["56.943", "popular-2000"],
    ]) {
      await page.fill("#fixed", n);
      assert.equal(await page.textContent("#winner"), label(expected));
    }
    await page.selectOption("#rate", "100");
    await page.fill("#fixed", "31.25");
    assert.equal(await page.locator("#choices em:visible").count(), 2);
    assert(await page.isVisible("#tied"));
    await page.selectOption("#host", "device");
    await page.fill("#fixed", "1000000");
    await page.click('[data-id="id-500"]');
    await page.click("summary");
    await checkFit();
    for (const entry of ["", "-1", "7.7.7", "0.0001", "1e2", "1000000.001", "<script>"]) {
      await page.fill("#fixed", entry);
      assert(await page.isHidden("#results"));
      assert.equal(await page.getAttribute("#fixed", "aria-invalid"), "true");
      assert((await page.textContent("#alert")).length > 0);
      await checkFit();
    }
    await page.click("#reset");
    assert.equal(await page.inputValue("#fixed"), "10");
    assert.equal(await page.inputValue("#basis"), "watchesPerDoc");
    assert.equal(await page.textContent("#cost"), "343,530");
    assert.equal(await page.textContent("#alert"), "");
    for (const k of [0, 10, 100, 500]) {
      await page.click('[data-k="' + k + '"]');
      assert.equal(await page.inputValue("#fixed"), String(k));
      assert.equal(await page.getAttribute('[data-k="' + k + '"]', "aria-pressed"), "true");
    }

    // Check every layout and both distributions, including zero-hit days.
    let total = 0;
    for (const [store, sample] of Object.entries(source))
      for (const rate of ["1", "10", "100"])
        for (const host of ["device", "split", "shared"]) {
          const k = width === 390 ? 100 : width === 320 ? 0 : width === 768 ? 500 : 10;
          const out = await page.evaluate(
            ({ store, rate, host, k }) => {
              const get = (id) => document.getElementById(id);
              function change(id, val, event = "change") {
                get(id).value = val;
                get(id).dispatchEvent(new Event(event, { bubbles: true }));
              }
              change("store", store);
              change("rate", rate);
              change("host", host);
              change("fixed", k, "input");
              const rows = Array.from(get("choices").children, (b) => {
                b.click();
                const tables = {};
                for (const key of ["watchesPerDoc", "productsPerDoc"]) {
                  change("basis", key);
                  tables[key] = Array.from(get("cuts").rows, (r) =>
                    Array.from(r.cells, (td) => td.textContent),
                  );
                }
                return {
                  valid: b.getAttribute("aria-pressed") === "true",
                  item: b.dataset.id,
                  title: get("chosen").textContent,
                  calls: get("calls").textContent,
                  value: b.querySelector("strong").textContent,
                  low: !b.querySelector("em").hidden,
                  warning: get("warning").textContent,
                  tables,
                };
              });
              return { rows, best: get("winner").textContent, cost: get("cost").textContent };
            },
            { store, rate, host, k },
          );
          assert.deepEqual(
            out.rows.map((row) => row.item),
            names,
          );
          const cases = names.map((key) => sample.cases[rate + "-" + key][host]);
          const values = cases.map((c) => c.rows + c.docs * k);
          const low = Math.min(...values);
          assert.equal(plain(out.cost), low);
          assert.equal(out.best, label(names[values.indexOf(low)]));
          for (const [i, row] of out.rows.entries()) {
            total++;
            const c = cases[i];
            assert(row.valid);
            assert.equal(row.title, label(names[i]));
            assert.equal(row.low, values[i] === low);
            assert.equal(plain(row.value), values[i]);
            assert.equal(
              row.calls,
              c.watches.toLocaleString("ko-KR") + " → " + c.docs.toLocaleString("ko-KR") + "회",
            );
            if (!c.firsts) assert.match(row.warning, /관측되지/);
            for (const [metric, rows] of Object.entries(row.tables)) {
              const expected = [8, 16, 100, 128, 512].map((n) => [
                n + "개 이상",
                c[metric][n].docs,
                c[metric][n].firsts,
              ]);
              expected.push(["전체", c.docs, c.firsts]);
              assert.deepEqual(
                rows.map(([key, d, h]) => [key, plain(d), plain(h)]),
                expected,
              );
            }
          }
          await checkFit();
        }
    assert.equal(total, 162);
    assert.deepEqual(requests, [target]);
    console.log("Dispatch offline", width, total, "layouts OK");
  } finally {
    await page.close();
  }
}
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [1240, 390, 320, 768]) await test(browser, width);
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
