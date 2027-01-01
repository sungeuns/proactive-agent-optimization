"use strict";
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs"),
  { pathToFileURL } = require("node:url");
const root = path.join(__dirname, ".."),
  pagePath = path.join(root, "docs/renew-bank.ko.html"),
  html = fs.readFileSync(pagePath, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const bundle = Buffer.from(
  html.match(/const bundle = "([a-zA-Z0-9+/=]+)";/)[1],
  "base64",
);
for (const k of ["early", "settled"])
  assert.equal(
    data[k],
    fs.readFileSync(
      path.join(root, "examples/renew-bank/woo", k + ".csv"),
      "utf8",
    ),
  );
for (const file of [
  "examples/renew-bank/ui.js",
  "tools/offerwatch_renew_bank.js",
  "examples/renew-bank/replay.js",
])
  assert(html.includes(fs.readFileSync(path.join(root, file), "utf8").trim()));
for (const folder of ["artifacts", ""]) {
  const file = path.join(root, folder, "OfferWatch-Bank.zip");
  if (fs.existsSync(file)) assert.deepEqual(fs.readFileSync(file), bundle);
}
assert(html.includes("connect-src 'none'"));
const app = require("../examples/renew-bank/replay.js");
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    await Promise.all(
      [320, 390, 720, 930, 1280].map(async (width) => {
        const p = await browser.newPage({
          viewport: { width, height: 900 },
          acceptDownloads: true,
        });
        p.setDefaultTimeout(9000);
        const issues = [],
          url = pathToFileURL(pagePath).href;
        p.on("request", (r) => {
          if (r.url() !== url) issues.push(r.url());
        });
        p.on("pageerror", (e) => issues.push(e.message));
        const layout = async () =>
          assert(
            await p.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            "width " + width,
          );
        await p.goto(url);
        assert.deepEqual(issues, []);
        if (process.env.OW_PREVIEW && [390, 1280].includes(width))
          await p.screenshot({
            path: path.join(process.env.OW_PREVIEW, "bank-" + width + ".png"),
            fullPage: true,
          });
        const buttons = p.locator(".mode");
        const all = async (expected) =>
          assert.deepEqual(
            await buttons.locator("strong").allInnerTexts(),
            expected.map((i) => i + " / 37건"),
          );
        await all([18, 25, 27, 30]);
        await p.click("#more");
        assert.match(await p.innerText("#marks"), /재할인 확인/);
        await p.click("#missing");
        assert.match(await p.innerText("#marks"), /잔액 없음/);
        await p.click("#problem");
        assert.match(await p.innerText("#marks"), /카트 거절/);
        await p.selectOption("#source", "early");
        await all([17, 21, 21, 24]);
        await p.selectOption("#format", "html");
        await p.locator("details").first().locator("summary").click();
        for (const [i, mode] of [
          "expire",
          "save",
          "excess",
          "joint",
        ].entries()) {
          await buttons.nth(i).click();
          await layout();
          const r = app.replay(data.early, mode, "html");
          assert.equal(
            await buttons.nth(i).getAttribute("aria-pressed"),
            "true",
          );
          for (const t of width === 1280 ? r.timeline : r.timeline.slice(-2)) {
            await p.locator("#scale").evaluate((x, d) => {
              x.value = d;
              x.dispatchEvent(new Event("input"));
            }, t.day);
            assert.equal(await p.innerText("#day"), t.day + "일차");
            assert.equal(await p.textContent("#raw"), t.text);
            assert.equal(await p.locator(".record").count(), t.marks.length);
          }
        }
        await p.locator("#scale").press("Home");
        assert.equal(await p.inputValue("#scale"), "1");
        await p.click("#editor summary");
        await p.fill("#csv", "bad");
        await p.click("#run");
        assert.match(await p.innerText("#error"), /적용하지/);
        const sample = [
          "day,sku,total,cart",
          ...[100001, 99999, 100002, 99999, 100001, 99000, 99999].map((n, i) =>
            [i + 1, "Mug", n, n].join(","),
          ),
        ].join("\n");
        await p.fill("#csv", sample);
        await p.click("#run");
        assert.equal(await p.inputValue("#source"), "custom");
        assert.equal(await p.innerText("#error"), "");
        assert.equal(
          await buttons.first().locator("strong").innerText(),
          "1 / 3건",
        );
        await p.click("#reset");
        await all([18, 25, 27, 30]);
        await layout();
        if (width === 1280) {
          const event = p.waitForEvent("download");
          await p.click("#kit");
          const download = await event;
          assert.equal(download.suggestedFilename(), "OfferWatch-Bank.zip");
          assert.deepEqual(fs.readFileSync(await download.path()), bundle);
        }
        assert.deepEqual(issues, []);
        await p.close();
      }),
    );
  } finally {
    await browser.close();
  }
  console.log(
    "5 viewports. CSV input, 112 day/mode comparisons, keyboard, reset, offline download verified.",
  );
}
console.log("Offline comparison sources and data checked.");
if (!process.argv.includes("--data-only"))
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
