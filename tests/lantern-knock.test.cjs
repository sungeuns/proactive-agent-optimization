"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const path = require("node:path"),
  fs = require("node:fs"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const { total, keys, cases } = require("../docs/lantern-knock.js");
const groups = JSON.parse(
  read("docs/lantern-knock-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("all candidate times, notifications and pixel receipts match the offline tables", () => {
  let n = 0;
  for (const again of [false, true]) {
    const raw = JSON.parse(
      read(
        "results/measured/lantern-knock" + (again ? "-repeat" : "") + ".json",
      ),
    );
    const rows = again ? groups.slice(3).flat() : groups.slice(0, 3).flat();
    assert.equal(rows.length, raw.cases.length);
    for (const [i, c] of raw.cases.entries()) {
      assert.equal(rows[i].case, c.case);
      assert.ok(cases[c.case]);
      for (const k of keys) {
        n++;
        const row = rows[i].scores[k];
        const obs = c.reads.flatMap((x) =>
          x.users
            .filter((q) => q.db.key === k)
            .map((q) => ({
              target: x.target ? x.target - c.epoch : null,
              ...q,
            })),
        );
        assert.deepEqual(
          row.checks,
          obs.map((x) => x.target),
        );
        assert.ok(row.checks.length >= 1 && row.checks.length <= 3);
        const notified = obs.filter((x) => x.db.notified);
        assert.equal(notified.length, row.db);
        const screen = notified[0]?.screen;
        if (!screen) {
          assert.equal(row.ok, 0);
          continue;
        }
        assert.equal(
          row.first,
          screen[1].find((a) => a[1] === "exact")[2] - c.epoch,
        );
        assert.equal(notified[0].cart[1].total, 100000);
        assert.ok(!["cancel", "over", "revoke"].includes(c.case));
        const stop = c.end[1].due * 1000;
        let last = 0,
          elapsed = 0,
          maximum = 0,
          visible = false,
          cleared = false;
        for (const [start, state, finish] of screen[1]) {
          if (state === "exact") {
            assert.ok(!cleared && finish < stop);
            if (visible && finish - last <= 100) elapsed += start - last;
            else elapsed = 0;
            visible = true;
            maximum = Math.max(maximum, elapsed);
            elapsed += finish - start;
          } else {
            if (state === "blank" && maximum > 0 && finish < stop)
              cleared = true;
            visible = false;
          }
          last = start;
        }
        assert.ok(cleared && maximum >= 500);
        assert.equal(row.ok, 1);
      }
    }
  }
  assert.equal(n, 168);
  const scores = groups.map((g) => keys.map((k) => total(g, k).shown));
  assert.deepEqual(scores, [
    [5, 7, 5, 9, 9, 9],
    [1, 2, 0, 2, 3, 3],
    [0, 0, 0, 0, 0, 0],
    [2, 7, 6, 4, 5, 4],
    [0, 0, 0, 0, 0, 0],
  ]);
});
if (process.env.LANTERN_KNOCK_BROWSER === "1")
  test("compare 28 cases in both offline editions", async () => {
    const { chromium } = require("playwright"),
      browser = await chromium.launch();
    try {
      for (const single of [false, true]) {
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
              ? "artifacts/OfferWatch-Knock.ko.html"
              : "docs/lantern-knock.ko.html",
          ),
        ).href;
        await page.goto(file);

        for (const [i, g] of groups.entries()) {
          await page.locator("nav button").nth(i).tap();
          assert.equal(await page.locator("article").count(), 6);
          assert.equal(await page.locator("#case option").count(), g.length);
          assert.equal(await page.isVisible("#pair"), i !== 2 && i !== 4);
          if (i === 3) {
            assert.equal(
              await page.textContent("#change"),
              "유지 5건 · 새로 표시 2건 · 놓침 1건 · 둘 다 누락 0건",
            );
            await page.tap('#jumps [data-kind="lost"]');
            assert.equal(await page.inputValue("#case"), "2");
            await page.selectOption("#next", "korean");
            assert.equal(await page.locator("#jumps button").count(), 0);
            await page.selectOption("#next", "early");
          }
          assert.deepEqual(
            await page.locator(".row strong").allTextContents(),
            keys.map((k) => total(g, k).shown + " / " + g.length),
          );
          for (const [j, c] of g.entries()) {
            await page.selectOption("#case", String(j));
            assert.equal(
              await page.locator("article.success").count(),
              keys.filter((k) => c.scores[k].ok).length,
            );
          }
          await page.selectOption("#case", "0");
          for (const width of [
            320, 360, 390, 449, 450, 451, 600, 750, 751, 820, 1024, 1300,
          ]) {
            await page.setViewportSize({ width, height: 950 });
            assert.ok(
              await page.evaluate(
                () =>
                  document.documentElement.scrollWidth <= innerWidth &&
                  [...document.querySelectorAll(".row, article")].every(
                    (b) => b.scrollWidth <= b.clientWidth,
                  ),
              ),
              "width " + width,
            );
            if (single && i === 0 && [390, 1300].includes(width))
              await page.screenshot({
                path: "/tmp/ow-knock-160-" + width + ".png",
                fullPage: true,
              });
          }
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
