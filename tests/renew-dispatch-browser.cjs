"use strict";
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs"),
  { pathToFileURL } = require("node:url");
const root = path.join(__dirname, ".."),
  file = path.join(root, "docs/renew-dispatch.ko.html");
const html = fs.readFileSync(file, "utf8"),
  data = JSON.parse(html.match(/const data = (.+);/)[1]),
  kit = Buffer.from(
    html.match(/const bundle = "([a-zA-Z0-9+/=]+)";/)[1],
    "base64",
  );
assert.equal(data.episodes.length, 33);
assert(html.includes("connect-src 'none'"));
for (const k of [
  "examples/renew-dispatch/ui.js",
  ...["", "_pace", "_field", "_feed"].map(
    (x) => "tools/offerwatch_renew_dispatch" + x + ".js",
  ),
])
  assert(html.includes(fs.readFileSync(path.join(root, k), "utf8").trim()));
for (const k of ["", "artifacts"]) {
  const f = path.join(root, k, "OfferWatch-DeadlineReplay.zip");
  if (fs.existsSync(f)) assert.deepEqual(kit, fs.readFileSync(f));
}
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 720, 960, 1280]) {
      const standalone = width === 720 && process.env.OW_PACKED;
      const url = pathToFileURL(
        standalone ? path.join(process.env.OW_PACKED, "실습.html") : file,
      ).href;
      const p = await browser.newPage({
          viewport: { width, height: 900 },
          acceptDownloads: true,
        }),
        issues = [];
      p.setDefaultTimeout(9000);
      p.on("pageerror", (e) => issues.push(e.message));
      p.on("request", (r) => {
        if (r.url() !== url) issues.push(r.url());
      });
      const layout = async () =>
        assert(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "overflow " + width,
        );
      await p.goto(url);
      await layout();
      assert.deepEqual(issues, []);
      await p.waitForFunction(
        () =>
          !document.getElementById("canvas").hidden &&
          document
            .querySelector("canvas")
            .getContext("2d")
            .getImageData(0, 0, 620, 170)
            .data.some((v, i) => i % 4 !== 3 && v > 0),
      );
      if (process.env.OW_PREVIEW && [390, 1280].includes(width))
        await p.screenshot({
          path: path.join(process.env.OW_PREVIEW, "compare-" + width + ".png"),
          fullPage: true,
        });
      assert.equal(await p.inputValue("#case"), "735");
      const counts = async () => p.locator(".lane strong").allInnerTexts();
      assert.deepEqual(await counts(), ["1건 표시", "3건 표시"]);
      await p.locator(".slot button").nth(1).press("Enter");
      assert(await p.isHidden("#canvas"));
      assert.match(await p.innerText("#eventTitle"), /시간 부족/);
      for (const fmt of ["html", "json"]) {
        await p.selectOption("#format", fmt);
        for (const group of ["plain", "sorted", "slow", "pace"]) {
          await p.selectOption("#group", group);
          const cases = data.episodes.filter((e) => e.group === group);
          for (const e of width === 1280 ? cases : [cases.at(-1)]) {
            await p.selectOption("#case", e.case);
            await layout();
            assert.deepEqual(
              await counts(),
              (fmt === "html" ? [0, 1] : [2, 3]).map(
                (i) =>
                  e.slots.filter((s) => s.choices[i].screen).length + "건 표시",
              ),
            );
            assert.equal(await p.locator(".slot button").count(), 6);
            if (fmt === "json" && group === "plain" && e.case === "735")
              assert.equal(JSON.parse(await p.textContent("#raw")).sku, "OW-B");
          }
        }
      }
      await p.click("[data-go=shop]");
      assert.match(await p.innerText("#summary"), /OW-B → OW-C → OW-A/);
      await p.click("#date");
      assert(await p.isDisabled("#export"));
      assert.match(await p.innerText("#list"), /시각 없음/);
      await p.fill("#code", "<script>alert(1)</script>");
      await p.click("#check");
      assert.match(await p.innerText("#error"), /JSON/);
      const input = {
        "@graph": [
          {
            "@type": "Product",
            sku: "LIVE1",
            offers: {
              "@type": "Offer",
              validThrough: "2098-06-05T10:00:00+09:00",
            },
          },
        ],
      };
      await p.setInputFiles("#file", {
        name: "prices.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(input)),
      });
      await p.waitForFunction(() =>
        document.getElementById("summary").textContent.includes("LIVE1"),
      );
      if (width === 1280) {
        const waiting = p.waitForEvent("download");
        await p.click("#export");
        const d = await waiting;
        assert.deepEqual(JSON.parse(fs.readFileSync(await d.path(), "utf8")), [
          { sku: "LIVE1", until: "2098-06-05T01:00:00.000Z" },
        ]);
      }
      await p.click("[data-go=field]");
      assert.match(await p.innerText("#fieldResult"), /따라 달라/);
      await p.click("#observed");
      assert.match(await p.innerText("#fieldResult"), /어떻게/);
      await p.fill("#Bs", "40");
      assert.match(await p.innerText("#fieldResult"), /못합니다/);
      await p.fill("#Bn", "12");
      assert.match(await p.innerText("#fieldResult"), /클 수/);
      await p.fill("#Bs", "0");
      await p.fill("#Bu", "0");
      await p.fill("#Bn", "0");
      assert.match(await p.innerText("#fieldResult"), /판정할 수/);
      await layout();
      if (width === 1280) {
        const waiting = p.waitForEvent("download");
        await p.click("#kit");
        const d = await waiting;
        assert.equal(d.suggestedFilename(), "OfferWatch-DeadlineReplay.zip");
        assert.deepEqual(fs.readFileSync(await d.path()), kit);
      }
      if (standalone) assert.equal(await p.locator("#kit").count(), 0);
      assert.deepEqual(issues, []);
      await p.close();
      console.log("PASS", width, standalone ? "extracted" : "page");
    }
  } finally {
    await browser.close();
  }
}
console.log("Sources, measurements and embedded ZIP match.");
if (!process.argv.includes("--data-only"))
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
