"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-rival.ko.html");
const read = (x) => fs.readFileSync(path.join(root, x), "utf8");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const sample = read("examples/renew-rival/pair.csv");

const zip = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
assert(html.includes("connect-src 'none'") && !html.includes("innerHTML"));
for (const file of [
  "tools/offerwatch_renew_rival.js",
  "tools/offerwatch_renew_rival_anchor.js",
  "tools/offerwatch_renew_rival_audit.js",
  "tools/offerwatch_renew_rival_windows.js",
  "examples/renew-rival/ui.js",
])
  assert(html.includes(read(file).trim()));
for (const [set, key] of [
  ["base", ""],
  ["anchor", "-anchor"],
]) {
  const results = JSON.parse(
    read("results/measured/catch-renew-rival" + key + ".json"),
  ).totals;
  assert.deepEqual(data[set], results);
}
assert.equal(data.base.length + data.anchor.length, 20);
for (const name of ["artifacts/OfferWatch-Rival.zip", "OfferWatch-Rival.zip"]) {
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
      const isStatus = async (s) =>
        assert.equal(await at("answer").getAttribute("data-status"), s);
      await isStatus("candidate");
      assert.match(await at("best").innerText(), /A · 99,000/);
      assert.match(await at("windows").innerText(), /1,700ms/);
      assert.equal(await at("csv").inputValue(), sample.trim());
      assert.equal(await at("chart").locator(".track").count(), 2);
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
      await at("handoff").click();
      await isStatus("quiet");
      await at("cheaper").click();
      await isStatus("candidate");
      assert.match(await at("best").innerText(), /B · 98,000/);
      await at("mode").selectOption("return");
      await isStatus("quiet");
      await at("mode").selectOption("either");
      await isStatus("candidate");
      await at("missing").click();
      await isStatus("missing");
      await at("overlap").click();
      await at("skew").fill("350");
      await isStatus("candidate");
      assert.equal(await at("windows").innerText(), "1,000ms");
      await at("skew").fill("351");
      await isStatus("unproved");
      await at("overlap").click();
      await at("minimum").fill("1701");
      await isStatus("quiet");
      await at("cap").fill("97000");
      await isStatus("notEnrolled");
      await at("csv").fill("<img src=bad onerror=alert(1)>");
      await isStatus("error");
      assert.equal(await page.locator("img").count(), 0);
      await at("overlap").click();
      await at("approved").fill("A:MUG1,B:CUP9");
      await isStatus("error");
      await at("overlap").click();
      await page.locator("#market summary").click();
      const proof = await at("proof").innerText();
      assert.deepEqual(JSON.parse(proof).peaks, [[6800, 101000]]);
      await at("cap").fill("101000");
      await isStatus("quiet");
      await at("start").fill("2300");
      assert.equal(await at("proof").innerText(), proof);
      await at("missing").click();
      assert.equal(await at("proof").innerText(), "");
      await page.locator("#measures summary").click();
      assert.equal(await at("lab").locator("article").count(), 8);
      assert.match(await at("lab").innerText(), /16\/16/);
      assert.match(await at("lab").innerText(), /미확인 1/);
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
  console.log("20 paired policies and offline sample");
else
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
