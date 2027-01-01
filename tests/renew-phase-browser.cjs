"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-phase.ko.html");
const html = fs.readFileSync(file, "utf8"),
  data = JSON.parse(html.match(/const data = (.+);/)[1]);
const kit = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
const sample = fs.readFileSync(
  path.join(root, "examples/renew-phase/timing.csv"),
  "utf8",
);
const engine = require("../tools/offerwatch_renew_phase_estimate.js");
const results = JSON.parse(
  fs.readFileSync(path.join(root, "results/measured/catch-renew-phase.json")),
);
for (const [k, v] of Object.entries(data))
  assert.deepEqual(v.result, results[k]);
assert.equal(Object.values(data).flatMap((g) => g.groups).length, 264);
assert(html.includes("connect-src 'none'") && !html.includes("innerHTML"));
for (const name of [
  "examples/renew-phase/ui.js",
  ...["dispatch", "phase", "phase_overlap", "phase_estimate"].map(
    (t) => "tools/offerwatch_renew_" + t + ".js",
  ),
])
  assert(html.includes(fs.readFileSync(path.join(root, name), "utf8").trim()));
for (const folder of ["artifacts", ""]) {
  const zip = path.join(root, folder, "OfferWatch-FirstCheck.zip");
  if (fs.existsSync(zip)) assert.deepEqual(kit, fs.readFileSync(zip));
}
async function exercise() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 720, 960, 1280]) {
      const standalone = width === 720 && process.env.OW_PACKED;
      const url = pathToFileURL(
        standalone ? path.join(process.env.OW_PACKED, "실습.html") : file,
      ).href;
      const p = await browser.newPage({
        viewport: { width, height: 910 },
        acceptDownloads: true,
        offline: true,
      });
      const errors = [];
      p.on("request", (req) => {
        if (req.url() !== url) errors.push("request");
      });
      p.on("pageerror", (e) => errors.push(String(e)));
      await p.goto(url);
      const at = (id) => p.locator("#" + id);
      const fits = async () =>
        assert(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          width + " overflow",
        );
      assert.equal(await at("mode").inputValue(), "factor");
      assert.match(await at("summary").textContent(), /36 \/ 36/);
      await fits();
      if (process.env.OW_PREVIEW && [390, 1280].includes(width))
        await p.screenshot({
          path: path.join(process.env.OW_PREVIEW, width + ".png"),
          fullPage: true,
        });
      for (const mode of ["time", "terms", "swap", "overlap", "factor"]) {
        await at("mode").selectOption(mode);
        for (const [i, fmt] of [
          [0, "html"],
          [2, "json"],
        ]) {
          await at(fmt).click();
          const r = results[mode].arms[i + 1].primary;
          assert.match(
            await at("summary").locator("article").nth(1).innerText(),
            new RegExp(r.shown + " / 36"),
          );
          await at("cases").selectOption("slow357");
          assert.equal(await at("timeline").locator(".unit").count(), 6);
          await fits();
        }
      }
      if (standalone) assert.equal(await at("kit").count(), 0);
      else if (width === 1280) {
        const [d] = await Promise.all([
          p.waitForEvent("download"),
          at("kit").click(),
        ]);
        assert.deepEqual(fs.readFileSync(await d.path()), kit);
      }
      await at("jump").click();
      assert(await at("wait").evaluate((e) => document.activeElement === e));
      await at("wait").fill("840");
      assert.match(
        await at("pred").locator("article").last().innerText(),
        /9 \/ 18/,
      );
      await at("edit").locator("summary").click();
      await fits();
      await at("csv").fill("<img src=x>");
      assert(await at("save").isDisabled());
      assert.equal(await at("pred").innerText(), "");
      assert.match(await at("err").innerText(), /정수/);
      await at("csv").fill(sample.trim().split("\n").slice(0, 2).join("\n"));
      assert.equal(await at("pred").locator("article").count(), 4);
      await at("reset").click();
      const [d] = await Promise.all([
        p.waitForEvent("download"),
        at("save").click(),
      ]);
      assert.deepEqual(
        JSON.parse(fs.readFileSync(await d.path())),
        engine.compare(sample, 100),
      );
      await fits();
      await p.close();
      assert.deepEqual(errors, []);
      console.log("Passed", width, standalone ? "extracted" : "page");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  exercise().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
else
  console.log(
    "Verified five experiments, timing model, inline scripts and archive",
  );
