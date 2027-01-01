"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-floor.ko.html");
const read = (x) => fs.readFileSync(path.join(root, x), "utf8");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const sample = read("examples/renew-floor/shadow.csv");
const agent = require("../tools/offerwatch_renew_floor.js");
const zip = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
assert(html.includes("connect-src 'none'") && !html.includes("innerHTML"));
for (const file of [
  "tools/offerwatch_renew_floor.js",
  "examples/renew-floor/ui.js",
])
  assert(html.includes(read(file).trim()));
for (const [set, key] of [
  ["base", ""],
  ["bands", "-bands"],
]) {
  const results = JSON.parse(
    read("results/measured/catch-renew-floor" + key + ".json"),
  ).results;
  for (const x of results) delete x.cartNs;
  assert.deepEqual(data[set], results);
}
assert.equal(data.base.length + data.bands.length, 108);
for (const name of ["artifacts/OfferWatch-Queue.zip", "OfferWatch-Queue.zip"]) {
  const p = path.join(root, name);
  if (fs.existsSync(p)) assert.deepEqual(fs.readFileSync(p), zip);
}
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 720, 960, 1280]) {
      const kit = width === 720 && process.env.OW_PACKED;
      const url = pathToFileURL(
        kit ? path.join(process.env.OW_PACKED, "실습.html") : file,
      ).href;
      const page = await browser.newPage({
        viewport: { width, height: 940 },
        offline: true,
        acceptDownloads: true,
      });
      const errors = [];
      page.on("request", (req) => {
        if (req.url() !== url) errors.push(req.url());
      });
      page.on("pageerror", (err) => errors.push(err.message));
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const fits = async () =>
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= window.innerWidth,
          ),
        );
      await fits();
      assert.match(await at("cards").innerText(), /80 \/ 80/);
      if (process.env.OW_PREVIEW && [390, 1280].includes(width))
        await page.screenshot({
          path: path.join(process.env.OW_PREVIEW, width + ".png"),
        });
      if (!kit) {
        const [d] = await Promise.all([
          page.waitForEvent("download"),
          at("kit").click(),
        ]);
        assert.deepEqual(fs.readFileSync(await d.path()), zip);
      }
      for (const key of [
        "rare",
        "medium",
        "dense",
        "burst",
        "stale",
        "off",
        "fee",
        "edit",
      ]) {
        await at("scene").selectOption(key);
        for (const f of ["ld", "html", "all"]) {
          await at("format").selectOption(f);
          assert.equal(await at("cards").locator("article").count(), 3);
          assert(!/NaN|undefined/.test(await at("cards").innerText()));
          await fits();
        }
      }
      assert.match(await at("cards").innerText(), /33 · 37/);
      await at("offset").selectOption("1");
      assert.match(await at("ranking").innerText(), /40 \/ 40/);
      await at("experiment").selectOption("spread");
      await at("offset").selectOption("951");
      assert.match(
        await at("ranking").locator("article").last().innerText(),
        /0 \/ 40/,
      );
      await fits();
      await at("jump").click();
      assert(await at("csv").evaluate((e) => e === document.activeElement));
      await at("bad").click();
      assert.match(await at("answer").innerText(), /중단/);
      await at("csv").fill("=/bad");
      assert(await at("save").isDisabled());
      assert.equal(await at("answer").innerText(), "");
      await at("file").setInputFiles({
        name: "local.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(sample),
      });
      await at("save").click({ trial: true });
      assert.match(await at("answer").innerText(), /100배/);
      await at("reset").click();
      const [d] = await Promise.all([
        page.waitForEvent("download"),
        at("save").click(),
      ]);
      assert.deepEqual(
        JSON.parse(fs.readFileSync(await d.path())),
        agent.audit(sample),
      );
      await fits();
      await page.close();
      assert.deepEqual(errors, []);
      console.log(width, "offline checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (process.argv.includes("--data-only"))
  console.log("108 matching queue trials and offline sample");
else
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
