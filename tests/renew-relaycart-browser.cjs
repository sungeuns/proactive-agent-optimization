"use strict";
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-relaycart.ko.html");
const html = fs.readFileSync(file, "utf8");
const source = fs.readFileSync(
  path.join(root, "examples/renew-relaycart/ui.js"),
  "utf8",
);
const archiveName = "OfferWatch-RelayCart.zip";
const zip = Buffer.from(html.match(/const bundle = "([^"]+)";/)[1], "base64");
assert.equal(zip.readUInt32LE(0), 0x04034b50);
assert(html.includes(source.trim()));
assert(!html.includes("@@SCRIPTS@@"));
assert(
  html.includes("connect-src 'none'") && html.includes("default-src 'none'"),
);
assert(!/innerHTML|<script\b[^>]*\bsrc\s*=/i.test(html));
for (const location of ["artifacts", ""]) {
  const name = path.join(root, location, archiveName);
  if (fs.existsSync(name)) assert.deepEqual(fs.readFileSync(name), zip);
}

async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 720, 960, 1280]) {
      const kit = width === 720 && process.env.OW_PACKED;
      const url = pathToFileURL(kit ? path.join(kit, "실습.html") : file).href;
      const page = await browser.newPage({
        viewport: { width, height: 940 },
        offline: true,
        acceptDownloads: true,
      });
      const errors = [];
      page.on("request", (req) => {
        if (req.url() !== url) errors.push(req.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const status = () => at("answer").getAttribute("data-status");
      const fits = async () =>
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= window.innerWidth,
          ),
        );
      const values = () =>
        at("rows").evaluate((body) =>
          Object.fromEntries(
            [...body.rows].map((row) => [
              row.dataset.mode,
              [...row.querySelectorAll("td")].map((cell) =>
                Number(cell.textContent.replaceAll(",", "")),
              ),
            ]),
          ),
        );
      assert.equal(await status(), "ok");
      assert.equal(await at("watchers").inputValue(), "2048");
      assert.equal(await at("baseline").textContent(), "8,192");
      assert.equal(await at("eligible").textContent(), "4,096");
      assert.equal(await at("sum1").textContent(), "99,000원");
      assert.equal(await at("sum3").textContent(), "99,001원");
      assert.deepEqual(await values(), {
        fresh: [4, 4096, 0, 0],
        first: [1, 4096, 4096, 0],
        shipping: [1, 4096, 4096, 0],
        full: [2, 4096, 0, 0],
      });
      await fits();
      if (process.env.OW_PREVIEW && [390, 1280].includes(width)) {
        await page.screenshot({
          path: path.join(process.env.OW_PREVIEW, width + ".png"),
        });
      }
      if (kit) assert(await at("kit").isHidden());
      else {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          at("kit").click(),
        ]);
        assert.equal(download.suggestedFilename(), archiveName);
        assert.deepEqual(fs.readFileSync(await download.path()), zip);
      }
      for (const [preset, eligible, checks, first] of [
        ["stable", 8192, 1, [1, 8192, 0, 0]],
        ["delivery", 4096, 3, [1, 4096, 4096, 0]],
        ["drop", 4096, 2, [1, 0, 0, 4096]],
        ["wrong", 8192, 2, [1, 4096, 4096, 4096]],
        ["fee", 4096, 2, [1, 4096, 4096, 0]],
      ]) {
        await at(preset).click();
        assert.equal(await at(preset).getAttribute("aria-pressed"), "true");
        assert.equal(await status(), "ok");
        const data = await values();
        assert.deepEqual(data.first, first);
        assert.deepEqual(data.fresh, [4, eligible, 0, 0]);
        assert.deepEqual(data.full, [checks, eligible, 0, 0]);
        if (preset !== "fee") assert.deepEqual(data.shipping, data.full);
        assert.equal(await at("fullChecks").textContent(), String(checks));
        await fits();
      }
      const row = (mode) =>
        at("rows").locator("[data-mode=" + mode + "] button");
      const cards = at("detail").locator("article");
      assert.equal(await cards.count(), 4);
      for (const [mode, cached, errors] of [
        ["first", 3, 2],
        ["full", 2, 0],
        ["fresh", 0, 0],
        ["shipping", 3, 2],
      ]) {
        await row(mode).click();
        assert.equal(await row(mode).getAttribute("aria-pressed"), "true");
        assert.equal(
          await at("rows").locator('button[aria-pressed="true"]').count(),
          1,
        );
        assert.equal(await at("detail").locator(".cached").count(), cached);
        assert.equal(
          await at("detail").locator("[data-alert=true]").count(),
          errors,
        );
      }
      await at("delivery").click();
      await row("full").click();
      assert.match(await cards.nth(2).innerText(), /2차 견적 사용/);
      assert.match(await cards.nth(3).innerText(), /새로 확인/);
      await at("revoke").check();
      assert.equal(await at("baseline").textContent(), "8,192");
      assert.equal(await at("eligible").textContent(), "4,095");
      assert.deepEqual((await values()).full, [3, 4095, 0, 0]);
      await at("watchers").fill("1");
      await at("stable").click();
      assert(await at("revoke").isChecked());
      assert.equal(await at("eligible").textContent(), "3");
      assert.equal(await at("baseline").textContent(), "4");
      assert.deepEqual((await values()).fresh, [4, 3, 0, 0]);
      assert.match(await cards.last().innerText(), /알림 대상 없음/);
      await at("revoke").uncheck();
      await at("shipping3").fill("3999");
      await at("fee3").fill("1");
      assert.equal(await at("sum3").textContent(), "99,000원");
      assert.deepEqual((await values()).full, [3, 4, 0, 0]);
      await at("fee3").fill("2");
      assert.deepEqual((await values()).first, [1, 3, 1, 0]);
      await fits();
      for (const [id, bad] of [
        ["fee3", ""],
        ["fee3", "1e3"],
        ["fee3", "01"],
        ["fee3", "-1"],
        ["fee3", "<img src=bad>"],
        ["shipping1", "4,000"],
        ["shipping1", "1000000000"],
        ["watchers", "0"],
        ["watchers", "2049"],
      ]) {
        const old = await at(id).inputValue();
        await at(id).fill(bad);
        assert.equal(await status(), "error");
        assert(await at("err").textContent());
        assert.deepEqual(await values(), {});
        assert.equal(await cards.count(), 0);
        assert.equal(await at("baseline").textContent(), "—");
        assert.equal(await page.locator("img").count(), 0);
        await fits();
        await at(id).fill(old);
        assert.equal(await status(), "ok");
      }
      await page
        .locator("details summary")
        .filter({ hasText: "조회 직후" })
        .click();
      await at("oldQuote").click();
      assert.match(await at("quiz").innerText(), /99,001원/);
      await at("verifyAgain").click();
      assert.match(await at("quiz").innerText(), /알림을 생략/);
      assert.equal(await at("oldQuote").getAttribute("aria-pressed"), "false");
      await fits();
      await page.close();
      assert.deepEqual(errors, []);
      console.log(width, "RelayCart offline checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (process.argv.includes("--data-only"))
  console.log("Checked offline RelayCart calculator and kit");
else
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
