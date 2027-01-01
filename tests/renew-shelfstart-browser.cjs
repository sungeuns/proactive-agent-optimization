"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const s = require("../tools/offerwatch_renew_shelfstart.js");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-shelfstart.ko.html");
const html = fs.readFileSync(file, "utf8");
const evidence = JSON.parse(html.match(/const evidence = (.+);/)[1]);
const zip = Buffer.from(html.match(/const zip = "([\w+/=]+)";/)[1], "base64");
const archive = path.join(root, "OfferWatch-ShopStart.zip");
if (fs.existsSync(archive)) assert.deepEqual(zip, fs.readFileSync(archive));
const phases = ["before", "inside", "current"];
const paths = phases.map((p) =>
  path.join(root, "examples/renew-shelfstart/woo/" + p + ".csv"),
);
const raw = paths.map((p) => fs.readFileSync(p, "utf8"));
const source = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-shelfstart-woo.json"),
    "utf8",
  ),
);
assert.deepEqual(
  evidence.files,
  raw.map((x) => x.slice(1)),
);
const items = s.ingest(raw);
assert.deepEqual(
  s.ingest(
    raw.map((x) => {
      const [h, ...rows] = x.trimEnd().split("\n");
      return [h, ...rows.reverse()].join("\n");
    }),
  ),
  items,
);
const one = s.ingest([raw[2]]);
assert.equal(one.length, 8);
assert(s.compare(one, [4000], 100000).every((x) => x.guessed === null));
const approved = s.approval(items, new Set([11, 10]), "My.shop", "04524");
assert.equal(
  approved,
  "shop,sku,zone,id\nMy.shop,OW-A,04524,10\nMy.shop,OW-B,04524,11\n",
);
for (const shop of ["=sum", "-go", "foo\n", "x,y", "a".repeat(49)])
  assert.throws(() => s.approval(items, new Set([10]), shop, "04524"));
for (const [a, b] of [
  ["OW-B", "ow-a"],
  ["OW-B", "=x"],
  ["OW-B", "NEW"],
  ["OW-B", "<x>"],
  ["11,simple", "10,simple"],
  ["visible,,,", "visible,2026-01-02,,"],
  ["95000", "95000.1"],
  ["none,1,1", "none,1,0"],
  ["simple", "variable"],
]) {
  assert.throws(() => s.ingest([raw[0].replace(a, b), ...raw.slice(1)]));
}
for (const n of [-1, NaN, 4.3, Infinity, 1e10])
  assert.throws(() => s.compare(items, [4000, n, 4000], 100000));
const states = {
  plain: ["ACDE", "ABCDE"],
  reserved: ["AE", "ABE"],
  fee: ["BCDE", "BCDE"],
};
let checked = 0;
for (const [world, expected] of Object.entries(states)) {
  for (const [i, zone] of ["04524", "63122"].entries()) {
    const cart = evidence.worlds[world][zone];
    const rates = [4000, 4000 + i, 4000];
    const all = s.compare(items, rates, 100000, cart);
    assert.equal(
      all
        .filter((r) => r.matched)
        .map((r) => r.sku.slice(-1))
        .join(""),
      expected[i],
    );
    for (const run of source.runs)
      for (const x of items) {
        const costs = phases.map(
          (p) => run.worlds[world][p].carts[zone][x.sku].total ?? null,
        );
        assert.deepEqual(cart[x.sku], costs);
        const [a, b, c] = costs;
        for (const cap of [
          0, 98999, 99000, 99999, 100000, 100001, 100999, 101000, 101001,
          140000,
        ]) {
          const r = s.compare([x], rates, cap, cart)[0];
          assert.equal(
            r.matched,
            c !== null && c <= cap && (a > cap || b > cap),
          );
          checked++;
        }
      }
  }
}
console.log(checked, "cart comparisons checked");
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 720, 820, 1280]) {
      const page = await browser.newPage({ viewport: { width, height: 930 } });
      const errors = [];
      const url = pathToFileURL(file).href;
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.setDefaultTimeout(5000);
      await page.goto(url);
      async function layout(tag) {
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth,
        );
        assert(overflow <= 0, width + " " + tag);
        if (process.env.OW_PREVIEW && [390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "shop" + width + tag + ".png",
            ),
            fullPage: true,
          });
      }
      const counts = () => page.locator("#metrics strong").allTextContents();
      assert.deepEqual(await counts(), ["4개", "3개", "1개", "2개"]);
      await layout("main");
      await page.locator("#paired summary").press("Enter");
      assert.match(await page.innerText("#comparison"), /3,720바이트/);
      await page.selectOption("#format", "json");
      assert.match(await page.innerText("#comparison"), /1,536바이트/);
      assert.deepEqual(
        await page.locator("#comparison strong").allTextContents(),
        ["12 / 44건", "42 / 44건", "42 / 44건", "44 / 44건"],
      );
      await layout("paired");
      await page.selectOption("#variant", "fee");
      assert.deepEqual(await counts(), ["4개", "3개", "1개", "4개"]);
      assert.match(await page.innerText("#explain"), /OW-A.*OW-B/);
      await page.selectOption("#zone", "63122");
      await page.selectOption("#variant", "plain");
      assert.deepEqual(await counts(), ["5개", "5개", "1개", "5개"]);
      await page.fill("#cap", "99999");
      assert((await counts()).every((x) => x === "0개"));
      await page.fill("#cap", "-1");
      assert.equal(await page.locator("#rows li").count(), 0);
      await page.click("#reset");
      await page.click("#importer");
      await page.setInputFiles("#current", paths[2]);
      await page.click("#read");
      await page.locator("#terms").filter({ hasText: "상품 단가만" }).waitFor();
      await page.fill("#lastRate", "4000");
      assert.equal(await page.locator("#rows li").count(), 8);
      assert.match(await page.innerText("#explain"), /한 장/);
      await page.fill("#area", "04524");
      await page.fill("#shop", "My.shop");
      for (const i of [0, 1]) await page.locator("#rows input").nth(i).check();
      await page.check("#confirm");
      await layout("local");
      const get = async (id, name, bytes) => {
        const [d] = await Promise.all([
          page.waitForEvent("download"),
          page.click("#" + id),
        ]);
        assert.equal(d.suggestedFilename(), name);
        assert.deepEqual(fs.readFileSync(await d.path()), bytes);
      };
      await get("save", "approved.csv", Buffer.from(approved));
      await page.fill("#shop", "Other");
      assert(await page.isDisabled("#save"));
      await page.setInputFiles("#inside", paths[1]);
      assert(await page.locator("#review").isHidden());
      await page.click("#read");
      assert.match(await page.innerText("#warning"), /세 장/);
      await page.setInputFiles("#before", paths[0]);
      await page.click("#read");
      for (const id of ["firstRate", "midRate", "lastRate"])
        await page.fill("#" + id, "4000");
      assert.deepEqual(await counts(), ["4개"]);
      await page.check("#all");
      await page.check("#confirm");
      assert.equal(await page.locator("#rows input:checked").count(), 8);
      await page.setInputFiles("#current", {
        name: "x.csv",
        mimeType: "text/csv",
        buffer: Buffer.from([0xff]),
      });
      await page.click("#read");
      await page.locator("#warning").filter({ hasText: "UTF-8" }).waitFor();
      assert.match(await page.innerText("#warning"), /UTF-8/);
      assert(await page.isDisabled("#save"));
      await page.click("#reset");
      await get("kit", "OfferWatch-ShopStart.zip", zip);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log(
    "ShopStart · 5 widths, no uploads, fixtures, approval and ZIP passed",
  );
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
