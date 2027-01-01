"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const core = require("../tools/offerwatch_renew_encore.js");
const root = path.join(__dirname, ".."),
  web = path.join(root, "docs/renew-encore.ko.html");
const text = fs.readFileSync(web, "utf8");
const data = JSON.parse(text.match(/const data = (.+);/)[1]);
const zip = Buffer.from(
  text.match(/const bundle = "([\w+/=]+)";/)[1],
  "base64",
);
for (const prefix of ["", "artifacts"]) {
  const file = path.join(root, prefix, "OfferWatch-Encore.zip");
  if (fs.existsSync(file)) assert.deepEqual(fs.readFileSync(file), zip);
}
assert.equal(
  data.csv,
  fs.readFileSync(
    path.join(root, "examples/renew-encore/woo/current.csv"),
    "utf8",
  ),
);
const t = core.series(data.csv),
  d = core.publish(t);
const first = core.remember(
  core.read(core.serialize(core.publish(t, 2))),
  fs.readFileSync(
    path.join(root, "examples/renew-encore/woo/limits.csv"),
    "utf8",
  ),
);
const expected = require("../results/measured/catch-renew-encore.json").woo;
for (const html of [true, false]) {
  const result = core.review(core.read(core.serialize(d, html)), first);
  assert.deepEqual(
    result.filter((x) => x.one).map((x) => x.sku),
    expected.ids,
  );
}
console.log("Matched public data, embedded archive, HTML and JSON.");
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    await Promise.all(
      [320, 390, 720, 920, 1280].map(async (width) => {
        const page = await browser.newPage({
            viewport: { width, height: 880 },
          }),
          url = pathToFileURL(web).href,
          errors = [];
        page.setDefaultTimeout(7500);
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("request", (r) => {
          if (r.url() !== url) errors.push(r.url());
        });
        await page.goto(url);
        const layout = async () =>
          assert(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            "overflow " + width,
          );
        const bars = async (a) =>
          assert.deepEqual(
            await page.locator(".bar strong").allTextContents(),
            a.map((x) => x + "개"),
          );
        assert.deepEqual(errors, []);
        await layout();
        await bars([0, 8, 8, 8]);
        assert.equal(await page.innerText("#number"), "8개 / 16개");
        if (process.env.OW_PREVIEW && [390, 1280].includes(width))
          await page.screenshot({
            path: path.join(process.env.OW_PREVIEW, "encore-" + width + ".png"),
            fullPage: true,
          });
        const download = async (id, name, payload) => {
          const next = page.waitForEvent("download");
          await page.click(id);
          const saved = await next;
          assert.equal(saved.suggestedFilename(), name);
          assert.deepEqual(
            fs.readFileSync(await saved.path()),
            Buffer.from(payload),
          );
        };
        if (width === 1280) {
          await download("#kit", "OfferWatch-Encore.zip", zip);
          await download("#csv", "current.csv", data.csv);
          await download("#html", "public.html", core.serialize(d, true));
          await download("#json", "public.json", core.serialize(d));
        }
        await page.fill("#cap", "102000");
        await bars([0, 0, 0, 0]);
        if (width === 1280)
          await download("#json", "public.json", core.serialize(d));
        await page.fill("#cap", "99999");
        assert.equal(await page.innerText("#number"), "0개 / 0개");
        await page.click("#pair");
        await bars([0, 0, 2, 3]);
        await page.selectOption("#rule", "two");
        await bars([0, 0, 0, 1]);
        await page.selectOption("#product", "Cup");
        assert.match(await page.innerText("#timeline"), /품절/);
        await page.fill("#anchor", "6");
        assert(await page.isHidden("#result"));
        await page.click("#clear");
        assert(await page.isDisabled("#cap"));
        await page.click("#own summary");
        const load = async (s) =>
          page.setInputFiles("#file", {
            name: "data.csv",
            mimeType: "text/csv",
            buffer: Buffer.from(s),
          });
        await load(data.csv.replace("CL-101", "<b>"));
        await page.waitForFunction(() =>
          document.querySelector("#status").textContent.includes("보류"),
        );
        assert(await page.isHidden("#result"));
        await load(data.csv);
        await page.waitForSelector("#number");
        await bars([0, 8, 8, 8]);
        await layout();
        assert.deepEqual(errors, []);
        const study =
          require("../results/measured/catch-renew-encore-wake.json").q2;
        assert.deepEqual(study, data.weekly);
        for (const key of ["drop", "five", "cross", "changed", "observed"]) {
          await page.selectOption("#policy", key);
          for (const lag of ["", "_late"]) {
            await page.selectOption("#delay", lag);
            const r = study.arms[key + lag];
            assert(
              (await page.innerText("#rate")).includes(
                r.found.toLocaleString("ko-KR"),
              ),
            );
            assert(
              (await page.innerText("#trade")).includes(
                r.lost.toLocaleString("ko-KR"),
              ),
            );
            await layout();
          }
        }
        assert.deepEqual(errors, []);
        await page.close();
      }),
    );
    console.log(
      "5 offline viewports passed with file import, caps, repeated checks and downloads.",
    );
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
