"use strict";
const fs = require("node:fs"),
  path = require("node:path");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const base = path.resolve(__dirname, "..");
const file = path.join(base, "docs/renew-finishline.ko.html");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const zip = Buffer.from(
  html.match(/const bundle = "([\w+/=]+)";/)[1],
  "base64",
);
const packed = path.join(base, "OfferWatch-FinishLine.zip");
if (fs.existsSync(packed)) assert.deepEqual(zip, fs.readFileSync(packed));
const methods = require("../tools/offerwatch_renew_finishline.js");
let groups = 0;
for (const [idx, suffix] of ["", "-race"].entries()) {
  const record = JSON.parse(
    fs.readFileSync(
      path.join(
        base,
        "results/measured/catch-renew-finishline" + suffix + ".json",
      ),
      "utf8",
    ),
  );
  let group = 0;
  for (const [rep, run] of record.runs.entries()) {
    for (const [key, scene] of Object.entries(run.worlds)) {
      for (const [zone, comparison] of Object.entries(scene.groups)) {
        // JavaScript enumerates integer-like keys ahead of zero-padded postal codes.
        const title =
          rep +
          1 +
          "차 · " +
          zone +
          " · " +
          { plain: "일반", reserved: "재고 보류", fee: "1원 수수료" }[key];
        const index = data.cases.indexOf(title);
        assert(index >= 0);
        const oracle = scene.frames.map((x) => x.carts[zone]);
        const eligible = Object.keys(oracle[0]).filter(
          (k) =>
            oracle[2][k].total <= 100000 &&
            (oracle[0][k].total > 100000 || oracle[1][k].total > 100000),
        );
        for (const item of comparison) {
          const r = data.trials[idx][item.method][index];
          assert.equal(r.n, eligible.length);
          const samples = Object.entries(item.page.visible);
          assert.equal(samples.length, r.rows.length);
          for (const [sku, first, met] of r.rows) {
            assert(eligible.includes(sku));
            const points =
              item.page.visible[sku + " · " + oracle[2][sku].total + "원"][0];
            assert.equal(points[0], first);
            for (const t of [1300, 1400, 1600, 2000])
              assert.equal(
                methods.continuous(points, t) >= 1000,
                met !== null && met < t,
              );
          }
          groups++;
        }
        group++;
      }
    }
  }
  assert.equal(group, 12);
}
assert.equal(groups, 120);
console.log(groups, "live panels verified");
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    await Promise.all(
      [320, 390, 720, 920, 1280].map(async (width) => {
        const url = pathToFileURL(file).href;
        const page = await browser.newPage({
          viewport: { width, height: 840 },
        });
        const errors = [];
        page.on("request", (r) => {
          if (r.url() !== url) errors.push(r.url());
        });
        page.on("pageerror", (e) => errors.push(e.message));
        page.setDefaultTimeout(8000);
        await page.goto(url);
        async function layout(tag) {
          assert(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= window.innerWidth,
            ),
            width + " " + tag,
          );
          if (process.env.OW_PREVIEW && [390, 1280].includes(width))
            await page.screenshot({
              path: path.join(
                process.env.OW_PREVIEW,
                "finish" + width + tag + ".png",
              ),
              fullPage: true,
            });
        }
        const scores = () =>
          page
            .locator(".chart strong")
            .evaluateAll((list) => list.map((x) => parseInt(x.innerText)));
        assert.deepEqual(await scores(), [12, 12, 44, 44, 44, 37]);
        await layout("default");
        await page.locator("#quick").press("Enter");
        assert.deepEqual(await scores(), [12, 12, 38, 38, 18, 18]);
        await page.click("#short");
        assert.deepEqual(await scores(), [16, 36, 44, 44]);
        await layout("race");
        await page.locator("summary").press("Space");
        await page.selectOption("#case", "0");
        assert.deepEqual(await scores(), [2, 4, 4, 4]);
        await page.click("#restore");
        await page.click("#long");
        await page.click("#start");
        await page.waitForFunction(
          () =>
            document.querySelectorAll("#pane div:not([aria-hidden])").length ===
            3,
        );
        const pos = () =>
          page
            .locator("#pane div")
            .nth(2)
            .evaluate((el) => el.getBoundingClientRect().top);
        const before = await pos();
        await page.click("#cancel");
        assert.equal(await pos(), before);
        assert(!/OW-A/.test(await page.innerText("#pane")));
        await layout("pane");
        await page.click("#start");
        await page.click("#stop");
        await page.waitForTimeout(650);
        assert.equal(await page.innerText("#pane"), "");
        await page.click("#start");
        if (width === 390) {
          await page
            .locator("#notice")
            .filter({ hasText: "시간이 지나" })
            .waitFor();
          assert.equal(await page.innerText("#pane"), "");
        } else {
          await page.click("#cancel");
          await page.waitForTimeout(700);
          assert(!/OW-A/.test(await page.innerText("#pane")));
          await page.click("#stop");
        }
        const [d] = await Promise.all([
          page.waitForEvent("download"),
          page.click("#kit"),
        ]);
        assert.equal(d.suggestedFilename(), "OfferWatch-FinishLine.zip");
        assert.deepEqual(fs.readFileSync(await d.path()), zip);
        assert.deepEqual(errors, []);
        await page.close();
      }),
    );
  } finally {
    await browser.close();
  }
  console.log(
    "Five screen widths, late response, revocation, position, expiry, no network, ZIP OK",
  );
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
