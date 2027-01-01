"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const root = path.join(__dirname, ".."),
  web = path.join(root, "docs/renew-honour.ko.html");
const html = fs.readFileSync(web, "utf8");
const data = JSON.parse(html.match(/const data = (.+);/)[1]);
const zip = Buffer.from(
  html.match(/const bundle = "([\w+/=]+)";/)[1],
  "base64",
);
for (const dir of ["", "artifacts"]) {
  const kit = path.join(root, dir, "OfferWatch-Honour.zip");
  if (fs.existsSync(kit)) assert.deepEqual(zip, fs.readFileSync(kit));
}
const { continuous } = require("../tools/offerwatch_renew_finishline.js");
const { audit } = require("../tools/offerwatch_renew_honour_compare.js");
const read = (s) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-honour" + s + ".json"),
    ),
  );
const counts = audit(data.csv);
assert.equal(counts.pairs, 28);
assert.deepEqual(
  counts.rows.map((r) => [r.within, r.outside, r.expired, r.subsidy]),
  [
    [4, 0, 0, 0],
    [10, 12, 2, 10000],
    [10, 12, 2, 2702],
    [10, 0, 0, 2702],
  ],
);
const trials = read("").runs.flatMap((r) => r.trials);
for (const [i, m] of Object.values(data.main).entries()) {
  let hit = 0,
    exact = 0,
    fail = 0,
    eligible = 0,
    invalid = 0;
  for (const t of trials) {
    const v = t.page.rows[i],
      r = i < 4 ? "base" : "cap",
      bill = t.actual[r].bill;
    const ok = t.name !== "revoke" && bill && bill.total <= 100000;
    if (t.name !== "revoke" && t.actual.cap.bill?.total <= 100000) eligible++;
    const bad = v.seen.some(([at]) => at + t.page.start >= t.change.at && !ok);
    if (bad) invalid++;
    const ms = continuous(
      v.seen.map((x) => x[0]),
      t.page.act,
    );
    if (t.page.requested.includes(i)) {
      if (!ok) fail++;
      else if (ms >= 1000 && !bad) {
        hit++;
        if (bill.total === 100000) exact++;
      }
    }
  }
  assert.deepEqual(
    [hit, exact, fail, eligible, invalid],
    [m.success, m.exact, m.failed, m.eligible, m.unsafe],
  );
}
for (const [suffix, set] of [
  ["-notice", data.watch],
  ["-single", data.single[0]],
]) {
  const records = read(suffix).runs.flatMap((x) => x.trials);
  for (const [i, s] of Object.values(set).entries()) {
    let errors = 0,
      stale = 0;
    for (const t of records) {
      const bad =
        t.actual.cap.bill?.total > 100000 || t.actual.cap.status !== 201;
      const wrong = t.page.rows[i].seen.filter(
        (x) => x[0] + t.page.start >= t.change.at && bad,
      );
      errors += wrong.length;
      if (wrong.length) stale++;
    }
    assert.equal(errors, s.badFrames);
    assert.equal(stale, s.stale);
  }
}
assert.equal(
  read("-retry")
    .runs.flatMap((x) => x.trials)
    .filter((t) => t.page.rows[2].firstClose != null).length,
  4,
);
console.log("112 cart records, 532 display conditions and package verified");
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
            path: path.join(process.env.OW_PREVIEW, "honour-" + width + ".png"),
            fullPage: true,
          });
        for (const [i, k] of ["eligible", "routeEligible"].entries()) {
          await page.locator("#conditions button").nth(i).click();
          assert.deepEqual(
            await page.locator(".meter strong").allTextContents(),
            Object.values(data.main).map((r) => r.success + " / " + r[k]),
          );
          await layout();
        }
        for (const [n, a] of data.single.entries()) {
          await page.selectOption("#mode", String(n));
          for (const [k, r] of Object.entries(a)) {
            await page.selectOption("#policy", k);
            assert.deepEqual(
              await page.locator("#changes strong").allTextContents(),
              [
                r.eligible ? r.success + " / " + r.eligible : "대상 없음",
                r.failed + "건",
                r.stale + "건",
              ],
            );
          }
        }
        await page.click("#exceptions > summary");
        await page.locator("#rows summary").nth(1).click();
        assert.match(await page.innerText("#rows"), /r1_edge/);
        await page.click("#own > summary");
        await page.fill("#log", "sku,who");
        await page.click("#runAudit");
        assert.match(await page.innerText("#msg"), /보류/);
        assert.equal(await page.locator("#output tr").count(), 0);
        await page.fill("#log", data.csv);
        await page.click("#runAudit");
        assert.equal(await page.locator("#output tr").count(), 5);
        await page.click("#clear");
        assert.equal(await page.inputValue("#log"), "");
        await page.click("#sample");
        await layout();
        if (width === 1280)
          for (const [id, name, content] of [
            ["#kit", "OfferWatch-Honour.zip", zip],
            ["#getCSV", "carts.csv", Buffer.from(data.csv)],
          ]) {
            const dl = page.waitForEvent("download");
            await page.click(id);
            const item = await dl;
            assert.equal(item.suggestedFilename(), name);
            assert.deepEqual(fs.readFileSync(await item.path()), content);
          }
        assert.deepEqual(errors, []);
        await page.close();
      }),
    );
    console.log(
      "Five widths, ZIP and CSV downloads, controls, input and offline operation verified",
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
