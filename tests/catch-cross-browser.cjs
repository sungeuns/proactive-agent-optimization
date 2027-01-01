"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const url = pathToFileURL(path.join(root, "docs/catch-cross.ko.html")).href;
const market = require("../results/measured/catch-cross.json").fuels;
const engine = require("../tools/catch-cross.js");
(async () => {
  const b = await chromium.launch();
  try {
    const page = await b.newPage({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(6200);
    const issues = [];
    page.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:")) issues.push(r.url());
    });
    page.on("pageerror", (e) => issues.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") issues.push(m.text());
    });
    const id = (k) => page.locator("#" + k);
    const text = (k) => id(k).innerText();
    const download = async (k, name) => {
      const [d] = await Promise.all([
        page.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(d.suggestedFilename(), name);
      const body = fs.readFileSync(await d.path());
      await d.delete();
      return body;
    };
    await page.goto(url);
    const fit = async () => {
      for (const w of [1440, 1100, 800, 680, 480, 390, 360, 320]) {
        await page.setViewportSize({ width: w, height: 860 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth + 1,
          ),
          String(w),
        );
      }
    };
    await fit();
    const sample = await text("json");
    assert.equal(await text("verdict"), "검토 후보");
    await id("limit").fill("102000");
    assert.equal(await text("verdict"), "보류");
    assert.equal(await text("json"), sample);
    await id("limit").fill("");
    assert.equal(await id("results").isVisible(), false);
    await id("reset").click();
    assert.deepEqual(
      await download("reader", "catch-cross.js"),
      fs.readFileSync(path.join(root, "tools/catch-cross.js")),
    );
    assert.deepEqual(
      JSON.parse(await download("download", "price-window.json")),
      JSON.parse(sample),
    );
    const markup = (await download("htmlfile", "price-window.html")).toString();
    const decoded = await page.evaluate((src) => {
      const doc = new DOMParser().parseFromString(src, "text/html");
      const node = doc.querySelector("dl");
      const packet = OfferWatchCross.fromElement(node);
      node.querySelector("dd").textContent = "099000";
      try {
        OfferWatchCross.fromElement(node);
      } catch {
        return packet;
      }
      return null;
    }, markup);
    assert.deepEqual(decoded, JSON.parse(sample));
    for (const [k, s] of Object.entries(market.Unleaded.examples)) {
      await id("case").selectOption(k);
      const start = s.wake - 1440;
      for (const gap of [0, 15, 60]) {
        await id("delay").selectOption(String(gap));
        const rows = s.rows
          .filter(([t]) => t <= s.wake + gap)
          .map(([t, v]) => [t - start, v]);
        const p = engine.publish("QLD:ULP:tenth-cent", rows, 1440 + gap);
        assert.deepEqual(JSON.parse(await text("json")), p);
        assert.equal(await id("markup").textContent(), engine.html(p));
        assert.equal(
          await text("verdict"),
          engine.read(p, p.scope, 0, s.cap, p.through) === "review"
            ? "검토 후보"
            : "보류",
        );
      }
    }
    for (const [f, source] of Object.entries(market)) {
      await id("fuel").selectOption(f);
      for (const [cut, grid] of Object.entries(source.grid)) {
        await id("cut").selectOption(cut);
        for (const [lag, v] of Object.entries(grid)) {
          await id("lag").selectOption(lag);
          const rows = await id("scores")
            .locator("tr")
            .evaluateAll((list) =>
              list.map((tr) =>
                [...tr.querySelectorAll("td")].map((td) =>
                  Number(td.textContent.replaceAll(",", "")),
                ),
              ),
            );
          const expected = ["seen", "pair", "high", "full", "late_high"].map(
            (a) => [
              ...v.outcomes[a],
              v.eligible - v.outcomes[a][0] - v.outcomes[a][2],
            ],
          );
          assert.deepEqual(rows, expected);
        }
      }
    }
    await id("case").selectOption("custom");
    await fit();
    const template = (
      await download("template", "price-example.csv")
    ).toString();
    assert.equal(template, await id("csv").inputValue());
    const submit = async () => {
      await id("agree").check();
      await id("apply").click();
    };
    await id("apply").click();
    assert.ok(await id("err").isVisible());
    await submit();
    assert.equal(await text("verdict"), "검토 후보");
    await id("csv").fill("minute,total\n0,99\n2,3\n2,4");
    await submit();
    assert.equal(await id("results").isVisible(), false);
    await id("file").setInputFiles({
      name: "sample.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("minute,total\n0,93217\n1300,88001\n"),
    });
    await page.waitForFunction(() =>
      document.querySelector("#csv").value.includes("93217"),
    );
    await id("limit").fill("90000");
    await submit();
    assert.equal(await text("verdict"), "검토 후보");
    await id("delay").selectOption("60");
    assert.equal(await text("verdict"), "보류");
    await id("wake").fill("179");
    await submit();
    assert.ok(await id("err").isVisible());
    await id("reset").click();
    assert.equal(await id("csv").inputValue(), "");
    assert.equal(await id("file").inputValue(), "");
    assert.ok(!(await page.locator("body").textContent()).includes("93217"));
    assert.deepEqual(issues, []);
    console.log(
      "PASS price window DOM, JSON, local file, all 18 panels, four histories and eight widths",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
