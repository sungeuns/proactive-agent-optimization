"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(root, f), "utf8");
const { count, project, mark } = require("../docs/lantern-bell.js");
const { trace, plan, panel, keys } = JSON.parse(
  read("docs/lantern-bell-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("both live sequences against app calls, screens and carts", () => {
  for (let round = 0; round < 2; round++) {
    const [{ reads, epoch }] = JSON.parse(
      read(
        "results/measured/lantern-bell" + (round ? "-repeat" : "") + ".json",
      ),
    ).cases;
    assert.equal(reads.length, plan.length + 1);
    const group = trace[round];
    for (const [i, r] of reads.entries()) {
      const checks = Object.fromEntries(keys.map((k) => [k, []]));
      for (const item of r.users) {
        const [key, id] = item.db.key.split("-");
        checks[key].push([
          id,
          item.db.price,
          item.db.history,
          item.db.notified,
        ]);
      }
      if (i) assert.equal(plan[i - 1], r.move[1].target);
      for (const k of keys) {
        const item = group[k][i];
        assert.deepEqual(item.check, checks[k]);
        const units =
          k === "local"
            ? r.local
            : k === "only" && round
              ? r.native
              : r.users.filter((a) => a.db.key.startsWith(k + "-"));
        assert.equal(item.cart, units.filter((x) => x.cart).length);
        const hits = units.filter((x) => x.screen);
        assert.equal(Number(item.shown), hits.length);
        if (hits.length) {
          const row = hits[0];
          assert.equal(item.sku, row.cart[1].after.sku);
          assert.equal(
            item.first,
            row.screen[1].find((x) => x[1] === item.sku)[2] -
              (epoch + 6500 * (i - 1)),
          );
          assert.ok(item.new && item.visible >= 500 && item.cleared < 6500);
        }
      }
    }
    for (const k of keys) assert.equal(count(group[k], "wrong"), 0);
    assert.deepEqual(
      keys.map((k) => count(group[k], "shown")),
      round ? [11, 19, 0, 19, 19, 19] : [9, 17, 0, 10, 19, 19],
    );
    assert.deepEqual(
      keys.map((k) => count(group[k], "reads")),
      round ? [84, 134, 27, 144, 122, 84] : [66, 117, 27, 77, 122, 84],
    );
    assert.deepEqual(
      keys.map((k) => count(group[k], "total")),
      round ? [110, 160, 27 + 27, 144, 149, 85] : [92, 143, 54, 104, 149, 85],
    );
    const styles = plan.map((_, i) => mark(group.local, i + 1));
    assert.equal(styles.filter((s) => s === "repeat").length, 9);
    assert.equal(styles.filter((s) => s === "offer").length, 10);
  }
});
test("request scenarios use both historical panels and registration costs", () => {
  const evidence = JSON.parse(read("results/lantern-bell-panel.json")).results;
  for (const k of Object.keys(panel[0]))
    for (const mode of ["all_changes", "per_item", "pages16", "group16"])
      for (const signup of [true, false]) {
        const estimate = project(panel, k, mode, signup);
        for (const [i, e] of estimate.entries()) {
          const d = evidence[i + 1].costs["1"][k];
          assert.equal(
            e.base,
            d.base[signup ? "naive_with_registration" : "naive"],
          );
          assert.equal(
            e.reads,
            d[mode][signup ? "with_registration" : "requests"],
          );
          assert.equal(e.ratio, e.base / e.reads);
        }
      }
  assert.deepEqual(
    project(panel, 20, "all_changes", false).map((e) => e.ratio.toFixed(2)),
    ["11.95", "10.52"],
  );
});
if (process.env.LANTERN_BELL_BROWSER === "1")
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
              ? "artifacts/OfferWatch-TagList.ko.html"
              : "docs/lantern-bell.ko.html",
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

          await page.tap("#second");
          await page.selectOption("#metric", "shown");
          await page.evaluate(() => scrollTo(0, 0));
          await fits();
          if (single && process.env.BELL_CAPTURE === "1")
            await page.screenshot({
              path: "/tmp/bell167-" + width + ".png",
              fullPage: true,
            });
          for (const [index, id] of ["first", "second"].entries()) {
            await page.tap("#" + id);
            for (const m of [
              "cart",
              "reads",
              "setup",
              "total",
              "gzip",
              "stale",
              "wrong",
              "shown",
            ]) {
              await page.selectOption("#metric", m);
              const values = await page
                .locator(".bar strong")
                .allTextContents();
              assert.deepEqual(
                values.map((x) => parseInt(x.replaceAll(",", ""), 10)),
                keys.map((k) => count(trace[index][k], m)),
              );
              await fits();
            }
            await page.locator("#strip button").nth(14).tap();
            assert.match(await page.textContent("#item"), /LOC07/);
            assert.match(
              await page.locator("#detail .card").nth(1).textContent(),
              index ? /후 표시/ : /놓침/,
            );
            for (const [j, key] of [
              [2, /중복/],
              [6, /1원/],
              [7, /철회/],
              [25, /직전 할인/],
            ]) {
              await page.locator("#strip button").nth(j).tap();
              assert.match(await page.textContent("#story"), key);
              await fits();
            }
          }
          const more = page.locator("summary");
          await more.tap();
          await fits();
          await more.tap();
          await page.selectOption("#watches", "1");
          await page.selectOption("#mode", "all_changes");
          await page.selectOption("#basis", "returns");
          assert.match(await page.textContent("#estimate"), /증가/);
          await page.selectOption("#watches", "20");
          assert.match(await page.textContent("#estimate"), /10\.52/);
          await page.selectOption("#mode", "pages16");
          assert.match(await page.textContent("#estimate"), /9\.89/);
          await page.selectOption("#basis", "signup");
          assert.match(await page.textContent("#estimate"), /8\.71/);
          await fits();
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
