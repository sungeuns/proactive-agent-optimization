"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-evidence.ko.html");
const html = fs.readFileSync(file, "utf8"),
  data = JSON.parse(html.match(/const data = (.+);/)[1]);
const kit = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
const proof = require("../tools/offerwatch_renew_evidence.js");
assert.equal(proof.audit(...data).status, "possible");
assert(html.includes("connect-src 'none'") && !html.includes("innerHTML"));
for (const name of [
  "examples/renew-evidence/ui.js",
  "tools/offerwatch_renew_dispatch_field.js",
  "tools/offerwatch_renew_evidence.js",
])
  assert(html.includes(fs.readFileSync(path.join(root, name), "utf8").trim()));
for (const folder of ["artifacts", ""]) {
  const zip = path.join(root, folder, "OfferWatch-ReceiptProof.zip");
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
        viewport: { width, height: 920 },
        acceptDownloads: true,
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
      assert.match(await at("ten").textContent(), /미확인으로 판단 보류/);
      await fits();
      if (process.env.OW_PREVIEW && [390, 1280].includes(width))
        await p.screenshot({
          path: path.join(process.env.OW_PREVIEW, width + ".png"),
          fullPage: true,
        });
      await at("device").click();
      assert.match(await at("ten").innerText(), /충족/);
      assert.match(await at("hundred").innerText(), /미확인으로 판단 보류/);
      await fits();
      if (standalone) assert.equal(await at("kit").count(), 0);
      else if (width === 1280) {
        const [d] = await Promise.all([
          p.waitForEvent("download"),
          at("kit").click(),
        ]);
        assert.deepEqual(fs.readFileSync(await d.path()), kit);
      }
      await at("choose").click();
      await fits();
      const submit = (id, value) =>
        at(id).setInputFiles({
          name: "dummy.json",
          mimeType: "application/json",
          buffer: Buffer.from(JSON.stringify(value)),
        });
      await submit("store", data[0]);
      await submit("evidence", data[1]);
      await at("run").click();
      await at("report").waitFor();
      await fits();
      const [d] = await Promise.all([
        p.waitForEvent("download"),
        at("save").click(),
      ]);
      const result = JSON.parse(fs.readFileSync(await d.path()));
      assert.equal(result.source, "local");
      delete result.source;
      delete result.metric;
      assert.deepEqual(result, proof.audit(...data));
      await submit("evidence", [1, "<bad>", []]);
      assert(!(await at("report").isVisible()));
      assert(await at("save").isDisabled());
      await at("run").click();
      await p.waitForFunction(
        () => document.querySelector("#mode").textContent === "입력 확인",
      );
      assert(!(await p.locator("body").innerText()).includes("<bad>"));
      await submit("evidence", data[1]);
      await p.evaluate(() => {
        const orig = File.prototype.arrayBuffer;
        File.prototype.arrayBuffer = async function () {
          await new Promise((ok) => setTimeout(ok, 80));
          return orig.call(this);
        };
        document.querySelector("#run").click();
        document.querySelector("#clear").click();
      });
      await p.waitForTimeout(160);
      assert(!(await at("report").isVisible()));
      assert.equal(await at("store").inputValue(), "");
      assert.equal(await at("cards").innerText(), "");
      await at("sample").click();
      await fits();
      await p.close();
      assert.deepEqual(errors, []);
      console.log("Verified", width, standalone ? "offline" : "page");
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
else console.log("Validated receipt demo, inline tools and ZIP");
