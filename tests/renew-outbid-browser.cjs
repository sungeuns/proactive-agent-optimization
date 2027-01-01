"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-outbid.ko.html");
const read = (x) => fs.readFileSync(path.join(root, x), "utf8");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);

const zip = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
assert(html.includes("connect-src 'none'") && !html.includes("innerHTML"));
for (const file of [
  "tools/offerwatch_renew_outbid.js",
  "tools/offerwatch_renew_outbid_choice.js",
  "tools/offerwatch_renew_outbid_check.js",
  "examples/renew-outbid/ui.js",
])
  assert(html.includes(read(file).trim()));
const d = JSON.parse(read("results/measured/catch-renew-outbid.json"));
for (const k of ["main", "choice"]) assert.deepEqual(data[k], d[k]);
assert.equal(data.mapper.length, 13);
for (const name of [
  "artifacts/OfferWatch-OneCart.zip",
  "OfferWatch-OneCart.zip",
]) {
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
      if (width > 850) {
        assert(
          await page.locator(".shop:first-child label").evaluateAll((labels) =>
            labels.every((label) => {
              const title = label.querySelector("span").getBoundingClientRect();
              const field = label
                .querySelector("input")
                .getBoundingClientRect();
              return (
                Math.abs(title.left - field.left) < 1 &&
                title.bottom <= field.top
              );
            }),
          ),
        );
      }
      const isStatus = async (s) =>
        assert.equal(await at("answer").getAttribute("data-status"), s);

      await isStatus("hit");
      assert.match(await at("best").innerText(), /99,000/);
      assert.equal(
        await at("rows")
          .locator("[data-path=unit]")
          .getAttribute("data-status"),
        "miss",
      );
      assert.equal(
        await at("rows").locator("[data-path=try]").getAttribute("data-pick"),
        "A",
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

      for (const [preset, state] of [
        ["tiny", "miss"],
        ["tie", "quiet"],
        ["overpay", "extra"],
        ["stale", "miss"],
      ]) {
        await at(preset).click();
        await isStatus(state);
        await fits();
      }
      await at("itemA").fill("0");
      await isStatus("error");
      await at("itemB").fill("<img src=bad>");
      await isStatus("error");
      assert.equal(await page.locator("img").count(), 0);
      await at("reset").click();
      await isStatus("hit");
      await at("publishedA").fill("");
      await isStatus("miss");
      await page.locator("#measures summary").click();
      assert.equal(await at("lab").locator("article").count(), 10);
      assert.match(await at("lab").innerText(), /30\s*\/\s*30/);
      assert.equal(await at("sample").inputValue(), "4");
      assert.equal(await at("amount").innerText(), "4원");
      await page.locator("#proposal summary").click();
      for (const [i, m] of data.mapper.entries()) {
        await at("sample").selectOption(String(i));
        const type =
          m.scope === "postcodes" ? "zone" : i > 1 ? "amount" : "sample";
        assert.equal(await at("check").getAttribute("data-status"), type);
        const rows = JSON.parse(
          await at("preview").innerText(),
        ).shippingDetails;
        assert.deepEqual(
          rows.map((r) => r.shippingRate.value),
          type === "zone" ? m.carts : [m.carts[0]],
        );
        await fits();
      }
      await at("cartB").fill("125");
      assert.equal(await at("check").getAttribute("data-status"), "conflict");
      assert.equal(await at("preview").innerText(), "");
      await at("micros").fill("1,000");
      assert.equal(await at("check").getAttribute("data-status"), "error");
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
  console.log("20 policy summaries, 13 shipping scenarios");
else
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
