"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(root, f), "utf8");
const { pick, count, project, cost } = require("../docs/lantern-tag.js");
const { keys, scores, panel, traffic } = JSON.parse(
  read("docs/lantern-tag-data.js").split(" = ")[1].trim().slice(0, -1),
);
const ids = Object.keys(scores.plain.traces);
test("every tracker sample, cart and screen", () => {
  const [{ reads, stages }] = JSON.parse(
    read("results/measured/lantern-tag.json"),
  ).cases;
  let n = 0;
  for (const [i, b] of reads.entries())
    for (const row of b.users) {
      const [k, sku] = row.db.key.split("-"),
        e = scores[k].traces[sku][i % 3];
      assert.equal(e.entry, row.db.price);
      assert.equal(e.notified, row.db.notified);
      assert.equal(e.bytes, b.pages[row.view][1].bytes);
      assert.equal(e.gzip, b.pages[row.view][1].gzip);
      assert.equal(e.cart, Boolean(row.cart));
      assert.equal(Boolean(e.shown), Boolean(row.screen));
      if (row.screen) {
        assert.equal(
          e.first,
          row.screen[1].find((r) => r[1] === sku)[2] -
            stages[Math.floor(i / 3)].epoch,
        );
        assert.equal(row.cart[1].total, 100000);
        assert.ok(e.visible >= 500 && e.cleared < 5000);
      }
      n++;
    }
  assert.equal(n, 462);
  for (const m of ["shown", "cart", "errors", "gzip", "bytes"])
    for (const k of keys) assert.equal(count(scores[k], ids, m), scores[k][m]);
  assert.deepEqual(
    keys.map((k) => count(scores[k], ids, "shown")),
    [2, 6, 20, 20, 20, 20],
  );
  assert.deepEqual(
    keys.map((k) => count(scores[k], ids, "cart")),
    [2, 6, 20, 20, 20, 77],
  );
});
test("reconstructed cart bytes and sensitivity to request overhead", () => {
  const rates = JSON.parse(read("results/measured/lantern-tag-rates.json"));
  assert.deepEqual(traffic, rates.combined);
  for (const k of keys)
    assert.equal(traffic[k].gzip, scores[k].gzip + traffic[k].cart_gzip);
  assert.equal(cost(traffic, 0).toFixed(1), "32.5");
  assert.ok(cost(traffic, 1080) >= 10 && cost(traffic, 1081) < 10);
});
test("all mixes and group sizes", () => {
  assert.deepEqual(
    ["all", "fees", "discount", "hold"].map((k) => pick(ids, k).length),
    [26, 18, 2, 6],
  );
  for (let i = 0; i <= 100; i++)
    assert.deepEqual(project(scores, ids, i), [100 - i, 100]);
  assert.deepEqual(
    panel.map((p) => [p.fee_only, p.qualifying]),
    [
      [1583, 22430],
      [149, 3120],
    ],
  );
});
if (process.env.LANTERN_TAG_BROWSER === "1")
  test("static and bundled editions in offline Chromium", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      for (const single of [true, false]) {
        const page = await browser.newPage({
          offline: true,
          hasTouch: true,
          serviceWorkers: "block",
          locale: "ko-KR",
        });
        const errors = [],
          requests = [];
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("console", (e) => {
          if (e.type() === "error") errors.push(e.text());
        });
        page.on("request", (r) => requests.push(r.url()));
        const file = url.pathToFileURL(
          path.join(
            root,
            single
              ? "artifacts/OfferWatch-Tag.ko.html"
              : "docs/lantern-tag.ko.html",
          ),
        ).href;
        await page.goto(file);
        for (const width of [1120, 375, 320]) {
          await page.setViewportSize({ width, height: 990 });
          const fits = async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
            );

          await page.tap("#all");
          await page.selectOption("#metric", "shown");
          await page.evaluate(() => scrollTo(0, 0));
          await fits();
          if (single && process.env.TAG_CAPTURE === "1")
            await page.screenshot({ path: "/tmp/tag166-" + width + ".png" });
          for (const g of ["hold", "fees", "discount", "all"]) {
            await page.tap("#" + g);
            for (const m of ["cart", "errors", "gzip", "bytes", "shown"]) {
              await page.selectOption("#metric", m);
              const a = await page.locator(".bar strong").allTextContents();
              assert.deepEqual(
                a.map((x) => parseInt(x.replaceAll(",", ""), 10)),
                keys.map((k) => count(scores[k], pick(ids, g), m)),
              );
              await fits();
            }
          }
          const detail = page.locator("section summary").first();
          await detail.tap();
          await page.selectOption("#sku", "LOC04");
          assert.match(await page.textContent("#item"), /철회/);
          await page.selectOption("#sku", "LOC07");
          assert.match(await page.textContent("#detail"), /200,000/);
          await fits();
          await detail.tap();
          await page.fill("#mix", "0");
          assert.equal(await page.textContent("#old"), "100건");
          await page.fill("#mix", "100");
          assert.match(await page.textContent("#ratio"), /계산할 수 없/);
          await page.tap("#reset");
          await page.fill("#extra", "1024");
          assert.match(await page.textContent("#scale"), /10\.35/);
          await page.fill("#extra", "4096");
          assert.match(await page.textContent("#scale"), /4\.01/);
          await page.locator("section summary").nth(1).tap();
          await fits();
          await page.locator("section summary").nth(1).tap();
          assert.equal(await page.textContent("#old"), "10건");
          await page.locator("section summary").last().tap();
          await fits();
          await page.locator("section summary").last().tap();
        }
        assert.deepEqual(errors, []);
        assert.deepEqual(
          requests.sort(),
          (single
            ? [file]
            : [
                file,
                file.replace(".ko.html", ".js"),
                file.replace(".ko.html", "-data.js"),
              ]
          ).sort(),
        );
        await page.close();
      }
    } finally {
      await browser.close();
    }
  });
