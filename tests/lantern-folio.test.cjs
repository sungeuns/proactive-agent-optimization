"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(root, f), "utf8");
const { position, amount, groups } = require("../docs/lantern-folio.js");
const { keys, pairs, scores, movement } = JSON.parse(
  read("docs/lantern-folio-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("26 actual page crossings and all six policies agree with screen pixels", () => {
  const doc = JSON.parse(read("results/measured/lantern-folio.json")).cases[0];
  assert.equal(doc.stages.length, 26);
  let checked = 0;
  for (const [i, stage] of doc.stages.entries()) {
    const batch = doc.reads[i + 1];
    const sku = stage.branch;
    const q = stage.catalog[1];
    const cut = [...q.one.rows, ...q.fixed.rows],
      after = [...q.check.rows, ...q.two.rows];
    assert.equal(cut.length, 180);
    assert.equal(after.length, 180);
    assert.equal(q.one.modified === q.two.modified, movement[i].same);
    if (i >= 2) {
      assert.deepEqual(
        [
          cut.findIndex((r) => r.sku === sku),
          after.findIndex((r) => r.sku === sku),
        ],
        pairs[i],
      );
    }
    for (const k of keys) {
      const row = batch.users.find((r) => r.db.key === k + "-" + sku);
      const trace = scores[k].traces[sku];
      assert.equal(Boolean(row?.screen), Boolean(trace?.shown));
      if (row?.screen) {
        const first = row.screen[1].find((x) => x[1] === sku);
        assert.equal(first[2] - stage.epoch, trace.first);
        assert.equal(row.cart[1].total, 100000);
        assert.ok(trace.visible >= 500 && trace.cleared < 7000);
      }
      checked++;
    }
    if (i >= 4) {
      const p = position(...pairs[i].map((n) => n + 1));
      for (const k of keys) {
        assert.equal(
          Boolean(scores[k].traces[sku]?.shown),
          ["html", "api"].includes(k)
            ? p.normal
            : k === "overlap"
              ? p.overlap
              : true,
        );
      }
    }
  }
  assert.equal(checked, 156);
  assert.deepEqual(
    keys.map((k) => scores[k].shown),
    [10, 10, 18, 22, 22, 22],
  );
  assert.deepEqual(
    keys.map((k) => amount(scores[k], "all")),
    [92, 92, 128, 144, 118, 118],
  );
});
test("position simulator and sampling without replacement", () => {
  for (let a = 61; a < 120; a++)
    for (let b = 61; b < 120; b++) {
      const p = position(a, b);
      assert.equal(p.normal, !(a > 100 && b < 101));
      assert.equal(p.overlap, !(a > 100 && b < 81));
    }
  assert.equal(groups(10000, 25).toFixed(3), "22.241");
  assert.equal(groups(1000000, 1000).toFixed(3), "952.123");
});
if (process.env.LANTERN_FOLIO_BROWSER === "1")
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
              ? "artifacts/OfferWatch-Folio.ko.html"
              : "docs/lantern-folio.ko.html",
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
          await page.tap("#home");
          await page.selectOption("#metric", "shown");
          await fits();
          assert.match(
            await page.textContent("#receipt"),
            /LOC15.*중복 0건.*같음.*1개 누락/,
          );
          if (single && process.env.FOLIO_CAPTURE === "1")
            await page.screenshot({ path: "/tmp/folio163-" + width + ".png" });
          await page.tap("#jump");
          assert.match(
            await page.textContent("#status"),
            /겹쳐 읽어도 놓칩니다/,
          );
          await page.tap("#steady");
          assert.match(await page.textContent("#status"), /찾습니다/);
          await page.focus("#before");
          await page.keyboard.press("ArrowRight");
          assert.equal(await page.inputValue("#case"), "-1");
          assert.match(await page.textContent("#receipt"), /가상/);
          for (let i = 4; i < 26; i++) {
            await page.selectOption("#case", String(i));
            assert.equal(
              Number(await page.inputValue("#before")),
              pairs[i][0] + 1,
            );
            assert.equal(
              Number(await page.inputValue("#after")),
              pairs[i][1] + 1,
            );
          }
          for (const m of ["shown", "boards", "all", "target", "body"]) {
            await page.selectOption("#metric", m);
            const values = await page.locator(".bar strong").allTextContents();
            assert.deepEqual(
              values.map((t) => Number(t.split(" ")[0].replace(/[^0-9]/g, ""))),
              keys.map((k) => amount(scores[k], m)),
            );
            await fits();
          }
          await page.selectOption("#model", "1000000,300000,1000");
          assert.match(await page.textContent("#estimate"), /952.12/);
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
