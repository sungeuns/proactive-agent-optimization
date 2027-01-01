"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(root, f), "utf8");
const { choose, amount, render, setup } = require("../docs/lantern-terms.js");
const { keys, scores, imports, profile } = JSON.parse(
  read("docs/lantern-terms-data.js").split(" = ")[1].trim().slice(0, -1),
);
const all = Object.keys(scores.line.traces);
test("462 tracker updates and independent screen observations", () => {
  const recorded = JSON.parse(read("results/measured/lantern-terms.json"))
    .cases[0];
  let count = 0;
  for (const [i, batch] of recorded.reads.entries()) {
    for (const row of batch.users) {
      const [k, sku] = row.db.key.split("-"),
        e = scores[k].traces[sku][i % 3];
      assert.equal(e.entry, row.db.price);
      assert.equal(e.raw, row.db.raw);
      assert.equal(e.notified, row.db.notified);
      assert.equal(Boolean(e.shown), Boolean(row.screen));
      if (row.screen) {
        const delta =
          row.screen[1].find((r) => r[1] === sku)[2] -
          recorded.stages[Math.floor(i / 3)].epoch;
        assert.equal(e.first, delta);
        assert.equal(row.cart[1].total, 100000);
        assert.ok(e.visible >= 500 && e.cleared < 5000);
      }
      count++;
    }
  }
  assert.equal(count, 462);
  for (const m of ["shown", "cart", "invalid", "errors"]) {
    for (const k of keys)
      assert.equal(amount(scores[k], all, m, k === "rates"), scores[k][m]);
  }
  assert.deepEqual(
    keys.map((k) => amount(scores[k], all, "calls", k === "rates")),
    [98, 137, 134, 77, 214, 308],
  );
  assert.deepEqual(
    keys.map((k) => amount(scores[k], all, "shown", k === "rates")),
    [4, 14, 16, 0, 20, 20],
  );
});
test("all rapid and separate price alerts, not just each final price", () => {
  for (const [j, name] of ["import", "spacing"].entries()) {
    const { rows } = JSON.parse(
      read("results/measured/lantern-terms-" + name + ".json"),
    );
    for (const [k, s] of Object.entries(imports[j])) {
      for (let n = 0; n < 26; n++) {
        const hits = rows.filter((r) => r.key === k + "-" + all[n]);
        assert.equal(hits.length, 3);
        assert.deepEqual(
          hits.slice(1).map((v) => v.notified),
          s.both[n],
        );
        assert.equal(hits[1].fee, s.values[n]);
      }
    }
  }
});
test("store setup and the visible amount agree with local checkout cases", () => {
  for (const x of read("examples/lantern/terms-valid.csv")
    .trim()
    .split("\n")
    .slice(1)) {
    const fields = x.split(",").slice(1),
      r = render(fields);
    assert.equal(r.hold, false);
    assert.equal(r.ld.shippingRate.value, Number(fields[3]));
    assert.ok(r.snippet.includes('data-krw="' + fields[3] + '"'));
  }
  assert.equal(render(["100", "0", "0100", "0", "100"]), null);
  assert.equal(render(["100", "0", "100", "1", "101"]).hold, true);
  for (const d of [
    "localhost",
    "https://foo.com",
    "user@here.com",
    "store.example.com/fake",
  ])
    assert.equal(setup(profile, d), null);
  assert.deepEqual(setup(profile, "shop.example.com"), profile);
});
if (process.env.LANTERN_TERMS_BROWSER === "1")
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
              ? "artifacts/OfferWatch-Terms.ko.html"
              : "docs/lantern-terms.ko.html",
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
          if (single && process.env.TERMS_CAPTURE === "1")
            await page.screenshot({ path: "/tmp/terms165-" + width + ".png" });
          for (const g of ["normal", "before", "late", "all"]) {
            await page.tap("#" + g);
            for (const m of ["cart", "invalid", "calls", "errors", "shown"]) {
              await page.selectOption("#metric", m);
              const values = await page
                .locator(".bar strong")
                .allTextContents();
              assert.deepEqual(
                values.map((s) => parseInt(s, 10)),
                keys.map((k) =>
                  amount(scores[k], choose(all, g), m, k === "rates"),
                ),
              );
            }
            await fits();
          }
          await page.locator("summary").first().tap();
          await page.selectOption("#case", "LOC04");
          assert.match(await page.textContent("#detail"), /관심 철회/);
          await page.selectOption("#case", "LOC07");
          assert.match(await page.textContent("#detail"), /200,000/);
          await fits();
          await page.locator("summary").first().tap();
          await page.selectOption("#default", "3");
          assert.match(await page.textContent("#result"), /0건.*26건/);
          await page.selectOption("#default", "0");
          assert.match(await page.textContent("#result"), /26건.* 0건/);
          await page.selectOption("#spacing", "0");
          assert.match(await page.textContent("#result"), /21건/);
          await page.selectOption("#spacing", "1");
          await page.fill("#total", "1");
          assert.equal(await page.isHidden("#output"), true);
          await page.fill("#total", "100000");
          assert.equal(await page.isVisible("#output"), true);
          await page.fill("#domain", "bad@shop.com");
          assert.equal(await page.isDisabled("#profile"), true);
          await page.fill("#domain", "shop.example.com");
          await fits();
          const [download] = await Promise.all([
            page.waitForEvent("download"),
            page.tap("#profile"),
          ]);
          assert.equal(download.suggestedFilename(), "pricebuddy.json");
          assert.deepEqual(
            JSON.parse(fs.readFileSync(await download.path(), "utf8")),
            profile,
          );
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
