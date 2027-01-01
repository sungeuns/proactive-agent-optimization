"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const { recorder } = require("../tools/patrol.cjs");
const { report } = require("../tools/patrol_report.cjs");
const trial = require("../results/measured/patrol-store.json");
const dataset = require("../results/patrol-hour.json");
const summaries = require("../results/patrol.json");
const url = pathToFileURL(path.resolve(__dirname, "../docs/patrol.ko.html")).href;
const examples = [1, 2, 3].map((k) =>
  path.resolve(__dirname, "../examples/patrol/us-" + k + ".jsonl"),
);
const raw = (name, text) => ({ name, mimeType: "text/plain", buffer: Buffer.from(text) });
async function test(browser, width) {
  const p = await browser.newPage({
    viewport: { width, height: 940 },
    offline: true,
    serviceWorkers: "block",
  });
  const requests = [],
    errors = [];
  p.on("request", (r) => requests.push(r.url()));
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(3500);
  const text = (id) => p.locator("#" + id).textContent();
  const fits = async () =>
    assert(
      await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      "overflow " + width,
    );
  const shot = async (mode) => {
    await fits();
    if (process.argv.includes("--preview") && [390, 1240].includes(width))
      await p.screenshot({
        path: path.resolve(
          __dirname,
          "../artifacts/OfferWatch-patrol-" + mode + "-" + width + ".png",
        ),
        fullPage: true,
      });
  };
  const summary = async () => {
    // Avoid the Chromium burst limit for successive scripted downloads.
    await p.waitForTimeout(200);
    const dl = p.waitForEvent("download");
    await p.click("#save");
    const data = await dl;
    const bytes = fs.readFileSync(await data.path(), "utf8");
    assert(
      !/example[.]|item_id|watch\.json|X3[4-9]|63122|P01|\.jsonl|price|\bhttps?:/i.test(bytes),
    );
    return JSON.parse(bytes);
  };
  const update = async () => {
    await p.click("#read");
    await p.waitForSelector("#results");
  };
  try {
    await p.goto(url);
    assert.deepEqual(errors, []);
    assert.equal(await text("nFirst"), "5 / 8");
    assert.match(await text("detail"), /X38.*9,738원.*301원/);
    await shot("shop");
    for (const i of [0, 1]) {
      await p.selectOption("#shop", String(i));
      for (const k of ["special", "default"]) {
        await p.selectOption("#area", k);
        for (const budget of ["10000", "9999", "10001"]) {
          await p.fill("#budget", budget);
          const expected = summaries.stores[i].budgets[budget][k];
          assert.equal(await text("nFirst"), expected.firsts + " / 8");
          assert.equal(await text("nFee"), expected.tally.shipping + "개");
          assert.equal(await p.locator("#lines .first").count(), expected.firsts);
          assert.deepEqual(
            await p.locator("#compare tr").evaluateAll((all) =>
              all.map((r) =>
                Array.from(r.cells)
                  .slice(1)
                  .map((c) => +c.innerText),
              ),
            ),
            ["once", "changes", "best", "flag", "complete"].map((x) => [
              expected[x].timely,
              expected[x].found,
              expected[x].checks,
            ]),
          );
          if (width === 1240) {
            const { budgetMinor, source, version, format, ...out } = await summary();
            assert.equal(format, k);
            assert.equal(budgetMinor, +budget);
            assert.deepEqual(out, expected);
          }
        }
      }
    }
    await p.fill("#budget", "0");
    assert(await p.isHidden("#results"));
    await p.click("#reset");
    await p.click("#lines button");
    assert.match(await text("detail"), /X34/);
    await p.click('[data-mode="input"]');
    await p.click("#mock");
    assert.equal(await text("nFirst"), "4 / 4");
    assert.match(await text("note"), /미기재 1건/);
    await shot("feed");
    await p.setInputFiles("#files", [examples[1], examples[0]]);
    await p.setInputFiles("#files", examples[2]);
    await p.click("#ordered li:nth-child(2) button:first-of-type");
    await update();
    const { source, ...replay } = await summary();
    assert.deepEqual(replay, report(["usd", "20.00", ...examples]));
    await p.fill("#budget", "17.99");
    assert.equal(await text("nFirst"), "0 / 4");
    await p.fill("#budget", "1.2");
    assert(await p.isHidden("#results"));
    await p.click("#reset");
    await p.setInputFiles("#files", [
      raw("before.jsonl", fs.readFileSync(examples[0])),
      raw("invalid.jsonl", '{"private":"NEVER_ECHO"}'),
    ]);
    assert(await p.isHidden("#work"));
    await p.click("#read");
    await p.waitForSelector("#status");
    assert(!(await p.locator("body").innerText()).includes("NEVER_ECHO"));
    assert(await p.isHidden("#work"));
    await p.selectOption("#format", "trace");
    const r = recorder();
    trial.stores[0].samples.forEach(r.push);
    await p.setInputFiles("#files", raw("observations.json", JSON.stringify(r.finish())));
    await update();
    await p.selectOption("#area", "special");
    assert.equal(await text("nFirst"), "5 / 8");
    await p.setInputFiles("#files", raw("wrong.json", "private identifier 123"));
    await p.click("#read");
    await p.waitForSelector("#status");
    assert(!(await text("status")).includes("private"));
    assert(await p.isHidden("#work"));
    if (width === 320 || width === 1240) {
      const item = JSON.parse(fs.readFileSync(examples[0], "utf8").split("\n")[0]);
      const large = Array.from({ length: 2000 }, (_, i) =>
        JSON.stringify({ ...item, item_id: "Z" + i, url: item.url + "-" + i }),
      ).join("\n");
      await p.selectOption("#format", "feed");
      await p.setInputFiles("#files", [
        raw("z".repeat(170) + ".jsonl", large),
        raw("batch-2.jsonl", large),
      ]);
      await fits();
      await update();
      await p.click("#next");
      assert.match(await text("range"), /^9–16/);
      await p.selectOption("#inspect", "2000");
      assert.match(await text("range"), /^1993–2000/);
      await fits();
    }
    await p.click("#clear");
    assert(!(await p.isVisible("#work")));
    await p.click('[data-mode="panel"]');
    await shot("panel");
    for (const [i, src] of Object.entries(dataset.files)) {
      await p.selectOption("#year", i === "1" ? "2014" : "2015");
      for (const pct of ["1", "5", "10"]) {
        const e = src.full[pct];
        await p.selectOption("#discount", pct + "%");
        assert.equal((await text("pubHits")).replace(/[^0-9]/g, ""), String(e.hits));
        assert.deepEqual(
          await p
            .locator("#schedule button")
            .evaluateAll((bs) => bs.map((b) => Number(b.title.split(" · ")[1].replace(/\D/g, "")))),
          e.schedule[24],
        );
        await p.locator("#schedule button").nth(4).click();
        assert.match(await text("answer"), /^4시대/);
        await fits();
      }
    }
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
    console.log("Patrol offline", width, "OK");
  } finally {
    await p.close();
  }
}
(async () => {
  const b = await chromium.launch();
  try {
    for (const w of [1240, 390, 320, 768]) await test(b, w);
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
