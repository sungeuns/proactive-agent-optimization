"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const root = path.join(__dirname, ".."),
  web = path.join(root, "docs/renew-crossing.ko.html");
const html = fs.readFileSync(web, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const zip = Buffer.from(
  html.match(/const bundle = "([\w+/=]+)";/)[1],
  "base64",
);
for (const dir of ["", "artifacts"]) {
  const kit = path.join(root, dir, "OfferWatch-Crossing.zip");
  if (fs.existsSync(kit)) assert.deepEqual(zip, fs.readFileSync(kit));
}
const read = (s) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-crossing" + s + ".json"),
    ),
  );
const {
  validate,
  report,
} = require("../optional/catch_renew_crossing_change.cjs");
const { continuous } = require("../tools/offerwatch_renew_finishline.js");
assert.deepEqual(data.change, report(validate(read("-change"))));
for (const mutate of [
  (d) => d.cases[0].wire.pop(),
  (d) => (d.cases[0].wire[0].etag = "different"),
  (d) => (d.cases[0].page.views[0].seen[0][1] = "..."),
  (d) => (d.cases[1].changed = 400),
  (d) => (d.cases[4].page.revoked = null),
  (d) => (d.cases[5].page.arrived = 100),
]) {
  const d = read("-change");
  mutate(d);
  assert.throws(() => validate(d));
}
let count = 0;
for (const [suffix, sets] of [
  ["", data.scores],
  ["-pair", [data.pair]],
]) {
  const log = read(suffix);
  for (const [index, summary] of sets.entries()) {
    for (const [name, expected] of Object.entries(summary)) {
      let correct = 0,
        eligible = 0,
        brief = 0,
        requests = 0,
        bytes = 0;
      for (const { worlds } of log.runs)
        for (const { frames, groups } of Object.values(worlds))
          for (const [zone, g] of Object.entries(groups)) {
            if (index && Number(g.fail) !== index - 1) continue;
            const [before, mid, last] = frames.map((f) => f.carts[zone]);
            const truth = Object.keys(last).filter(
              (k) =>
                last[k].total <= 100000 &&
                (before[k].total > 100000 || mid[k].total > 100000),
            );
            for (const r of g.records)
              if (r.method === name) {
                if (!index) count++;
                requests += r.page.trips.length;
                bytes += r.wire.reduce((n, x) => n + x.bytes, 0);
                eligible += truth.length;
                for (const [label, [points]] of Object.entries(
                  r.page.visible,
                )) {
                  const key = label.split(" ")[0];
                  assert(truth.includes(key));
                  assert.equal(label, key + " · " + last[key].total + "원");
                  if (continuous(points, 1750) >= 1000) correct++;
                  else brief++;
                }
              }
          }
      assert.deepEqual(
        [correct, eligible, brief, requests, bytes],
        [
          expected.correct,
          expected.eligible,
          expected.brief,
          expected.requests,
          expected.bytes,
        ],
      );
    }
  }
}
assert.equal(count, 144);
console.log(
  "144 primary and repeat screens, 48 change conditions, embedded kit checked",
);
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    await Promise.all(
      [320, 390, 720, 920, 1280].map(async (width) => {
        const url = pathToFileURL(web).href,
          errors = [];
        const page = await browser.newPage({
          viewport: { width, height: 890 },
        });
        page.setDefaultTimeout(10000);
        page.on("request", (r) => {
          if (r.url() !== url) errors.push(r.url());
        });
        page.on("pageerror", (e) => errors.push(e.message));
        await page.goto(url);
        const layout = async () =>
          assert(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            width + "px overflow",
          );
        await layout();
        if (process.env.OW_PREVIEW && [390, 1280].includes(width))
          await page.screenshot({
            path: path.join(process.env.OW_PREVIEW, "cross-" + width + ".png"),
            fullPage: true,
          });
        for (const i of [2, 1, 0]) {
          await page.locator("#conditions button").nth(i).click();
          assert.deepEqual(
            await page.locator(".meter strong").allTextContents(),
            Object.values(data.scores[i]).map(
              (r) => r.correct + " / " + r.eligible,
            ),
          );
          await layout();
        }
        for (const [i, r] of data.demand.rows.entries()) {
          await page.selectOption("#demand", String(i));
          assert.deepEqual(
            await page.locator("#costs strong").allTextContents(),
            [r.individual, r.merged, r.possible].map((n) =>
              n.toLocaleString("ko-KR"),
            ),
          );
        }
        for (const [k, v] of Object.entries(data.change)) {
          await page.selectOption("#guard", k);
          assert.equal(
            await page.locator("#safety strong").first().textContent(),
            v.wrong + " / 8",
          );
        }
        for (const el of await page.locator("summary").all()) await el.click();
        assert.match(await page.innerText("#audit"), /8건 중 3건/);
        await page.fill("#log", "x,account");
        await page.click("#runAudit");
        assert.match(await page.innerText("#audit"), /공통 조건/);
        await page.check("#confirm");
        await page.click("#runAudit");
        assert.match(await page.innerText("#audit"), /열 이름/);
        await page.fill(
          "#log",
          "sku,zone,revision,begin_ms,end_ms,terms\nA,04524,1,0,60,public\nA,04524,1,10,20,public",
        );
        await page.check("#confirm");
        await page.click("#runAudit");
        assert.match(await page.innerText("#audit"), /2건 중 1건/);
        await page.click("#clear");
        assert.equal(await page.inputValue("#log"), "");
        assert.equal(await page.isChecked("#confirm"), false);
        await page.click("#sample");
        await layout();
        if (width === 1280) {
          const dl = page.waitForEvent("download");
          await page.click("#kit");
          const item = await dl;
          assert.equal(item.suggestedFilename(), "OfferWatch-Crossing.zip");
          assert.deepEqual(fs.readFileSync(await item.path()), zip);
        }
        assert.deepEqual(errors, []);
        await page.close();
      }),
    );
    console.log(
      "Five widths, ZIP download, controls and offline operation verified",
    );
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
