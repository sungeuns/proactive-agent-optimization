"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const path = require("node:path"),
  fs = require("node:fs"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const { render } = require("../docs/lantern-forecast.js");
const groups = JSON.parse(
  read("docs/lantern-forecast-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("merchant outputs match the offline host and UTC convention", () => {
  const sample = render("LEAD-B", "2030-05-12T15:00", true);
  assert.equal(sample.markup, read("examples/lantern/forecast.html").trimEnd());
  assert.equal(
    render("A", "2032-01-01T01:42:01", true).instant,
    "2031-12-31T16:42:01Z",
  );
  for (const sku of ["", "x ", "x/", "a'", "x<", "a".repeat(49), null])
    assert.throws(() => render(sku, "2031-05-03T12:01", true));
  for (const time of [
    "2031-02-29T12:01",
    "2028-09-17",
    "1999-10-02T00:00",
    "2023-05-02T24:00",
    "2030-06-27T14:45Z",
    "2030-05-13T13:75",
  ])
    assert.throws(() => render("A", time, true));
  assert.throws(() => render("A", "2030-05-12T15:00", false));
});
test("recount private displays from original pixel receipts", () => {
  let n = 0;
  for (const folder of ["first", "repeat", "extra"]) {
    const d = JSON.parse(
      read(
        "results/measured/lantern-forecast" +
          (folder === "first" ? "" : "-repeat") +
          ".json",
      ),
    );
    const g = groups[folder];
    const cases = folder === "extra" ? d.cases.slice(12) : d.cases.slice(0, 12);
    for (const k of d.pricebuddy.arms) {
      let shown = 0,
        db = 0,
        reads = 0;
      for (const [i, c] of cases.entries()) {
        n++;
        const row = g.rows[i][k];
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
        reads += obs.length;
        const notified = obs.filter((x) => x.db.notified);
        assert.equal(notified.length, row.db);
        db += row.db;
        const screen = notified[0]?.screen;
        if (!screen) {
          assert.equal(row.ok, 0);
          continue;
        }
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
        shown++;
      }
      assert.deepEqual(g.total[k], { reads, shown, db, false: 0 });
    }
  }
  assert.equal(n, 168);
});
if (process.env.LANTERN_FORECAST_BROWSER === "1")
  test("inspect all three studies and create an approved snippet offline", async () => {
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
              ? "artifacts/OfferWatch-Forecast.ko.html"
              : "docs/lantern-forecast.ko.html",
          ),
        ).href;
        await page.goto(file);
        for (const [group, count, baseline, hints] of [
          ["first", 12, 3, 8],
          ["repeat", 12, 5, 9],
          ["extra", 4, 2, 1],
        ]) {
          await page.tap("#" + group);
          assert.equal(await page.locator(".cell").count(), count * 6);
          for (const k of ["p", "t", "j"])
            assert.equal(
              await page.textContent("#" + k),
              (k === "p" ? baseline : hints) + " / " + (count === 4 ? 4 : 9),
            );
          await page.tap("#time" + (count - 1));
          assert.match(await page.textContent("#which"), /시각 태그/);
          if (count === 4)
            assert.match(await page.textContent("#details"), /종료 시각/);
          for (const width of [
            320, 360, 390, 449, 450, 451, 600, 750, 751, 820, 1024, 1300,
          ]) {
            await page.setViewportSize({ width, height: 950 });
            assert.ok(
              await page.evaluate(
                () =>
                  document.documentElement.scrollWidth <= innerWidth &&
                  [...document.querySelectorAll(".cell")].every(
                    (b) => b.scrollWidth <= b.clientWidth,
                  ),
              ),
              "width " + width,
            );
            if (single && group === "first" && [390, 1300].includes(width))
              await page.screenshot({
                path: "/tmp/ow-forecast-159-" + width + ".png",
                fullPage: true,
              });
          }
        }
        await page.tap("#generate");
        assert.ok(await page.isVisible("#error"));
        await page.check("#consent");
        await page.tap("#generate");
        assert.equal(
          await page.inputValue("#snippet"),
          read("examples/lantern/forecast.html").trim(),
        );
        await page.uncheck("#consent");
        assert.equal(await page.inputValue("#snippet"), "");
        await page.fill("#sku", "<script>");
        await page.check("#consent");
        await page.tap("#generate");
        assert.ok(await page.isVisible("#error"));
        assert.ok(await page.isHidden("#ready"));
        await page.tap("button[type=reset]");
        assert.equal(await page.inputValue("#sku"), "LEAD-B");
        assert.ok(!(await page.isChecked("#consent")));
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
