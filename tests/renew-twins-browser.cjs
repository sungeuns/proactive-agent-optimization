"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-twins.ko.html");
const read = (x) => fs.readFileSync(path.join(root, x), "utf8");
const html = fs.readFileSync(file, "utf8");

const zip = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
assert(html.includes("connect-src 'none'") && !html.includes("innerHTML"));
for (const file of [
  "tools/offerwatch_renew_twins.js",
  "examples/renew-twins/ui.js",
])
  assert(html.includes(read(file).trim()));
for (const name of ["artifacts/OfferWatch-Twins.zip", "OfferWatch-Twins.zip"]) {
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
      const status = () => at("answer").getAttribute("data-status");
      const picks = () =>
        at("rows")
          .locator("[data-mode]")
          .evaluateAll((rows) => rows.map((x) => x.dataset.pick).join(""));
      assert.equal(await status(), "hit");
      assert.equal(await picks(), "AABB");
      assert.equal(await at("sumA").innerText(), "100,000원");
      assert.equal(await at("sumB").innerText(), "99,000원");
      assert.equal(
        await page.locator("[data-mode=unit]").getAttribute("data-status"),
        "miss",
      );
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
      } else assert(await at("kit").isHidden());

      for (const [preset, state, order] of [
        ["swap", "hit", "BBAA"],
        ["boundary", "hit", "BAAA"],
        ["quiet", "quiet", "AABA"],
        ["both", "hit", "AAAB"],
        ["reset", "hit", "AABB"],
      ]) {
        await at(preset).click();
        assert.equal(await status(), state);
        assert.equal(await picks(), order);
        await fits();
      }
      await at("probe").locator("summary").click();
      const state = () => at("probeResult").getAttribute("data-status");
      assert.equal(await state(), "blank");
      await at("freeDefault").click();
      assert.equal(await state(), "match");
      assert.match(await at("probeResult").innerText(), /3\s*\/\s*3/);
      await at("paidDefault").click();
      assert.equal(await state(), "conflict");
      assert.match(await at("probeResult").innerText(), /1\s*\/\s*3/);
      await at("atFee").fill("01");
      assert.equal(await state(), "error");
      await at("clearFees").click();
      await at("aboveFee").fill("100");
      assert.equal(await state(), "conflict");
      await at("aboveFee").fill("0");
      assert.equal(await state(), "partial");
      await at("minimumA").fill("1");
      assert.equal(await state(), "range");
      await at("reset").click();
      await at("paidDefault").click();
      await at("paidA").fill("4999");
      assert.equal(await state(), "blank");
      await at("freeDefault").click();
      await at("reset").click();
      assert.equal(await state(), "blank");
      await fits();
      await at("belowA").click();
      assert.equal(await at("sumA").innerText(), "104,999원");
      await at("belowA").click();
      assert.equal(await at("feeA").innerText(), "무료");
      await at("formats").locator("summary").click();
      const api = require("../tools/offerwatch_renew_twins.js");
      for (const shop of "AB") {
        const example = { minimum: 100000, paid: shop === "A" ? 5000 : 2000 };
        for (const fmt of ["html", "json"]) {
          const file = await at(fmt + shop).textContent();
          assert.deepEqual(api.read(file, fmt), example);
        }
      }
      await fits();
      for (const invalid of [
        "",
        "-1",
        "1e5",
        "10,000",
        "<img src=bad>",
        "9999999999",
      ]) {
        await at("paidA").fill(invalid);
        assert.equal(await status(), "error");
        assert.equal(await at("jsonA").textContent(), "");
        assert.equal(await picks(), "");
        assert.equal(await page.locator("img").count(), 0);
        await fits();
      }
      await at("reset").click();
      await at("minimumB").fill("1");
      assert(await at("belowB").isDisabled());
      await at("paidA").fill("0");
      assert.equal(await at("feeA").innerText(), "무료");
      await at("minimumA").fill("1000000000");
      await at("paidA").fill("999999999");
      assert.equal(await status(), "error");
      await at("reset").click();
      assert.equal(await picks(), "AABB");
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
  console.log("Checked offline shipping comparison and kit");
else
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
