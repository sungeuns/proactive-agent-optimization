"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(root, f), "utf8");
const { groups, count, cost } = require("../docs/lantern-catchup.js");
const { keys, events, scores, actual, healthy, follow } = JSON.parse(
  read("docs/lantern-catchup-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("all simultaneous measurements, prices, receipts and restarts", () => {
  for (const [suffix, record] of [
    ["", { scores, events }],
    ["-guard", follow],
  ]) {
    const { events, scores } = record;
    const doc = JSON.parse(
      read("results/measured/lantern-catchup" + suffix + ".json"),
    ).cases[0];
    assert.equal(events.length, 26);
    for (const [i, e] of events.entries()) {
      const s = doc.stages[i];
      assert.equal(s.branch, e.sku);
      assert.equal(e.gap, s.catalog[1].editions.length);
      assert.equal(e.end - e.start, e.gap);
      assert.equal(e.start, s.prior[0]);
      assert.deepEqual(
        e.returns,
        s.commits.map((v) => v[0]),
      );
      assert.equal(e.route, s.receipts.resume[2]);
      for (const k of keys) {
        assert.equal(e.calls[k], s.receipts[k][1].length);
        const row = doc.reads[i + 1].users.find(
            (r) => r.db.key === k + "-" + e.sku,
          ),
          trace = scores[k].traces[e.sku];
        assert.equal(Boolean(row?.screen), Boolean(trace?.shown));
        assert.equal(Boolean(row), Boolean(trace));
        if (row?.screen) {
          assert.equal(
            row.screen[1].find((x) => x[1] === e.sku)[2] - s.epoch,
            trace.first,
          );
          assert.equal(row.cart[1].total, 100000);
          assert.ok(trace.visible >= 500 && trace.cleared < 7000);
        }
      }
    }
  }
});
test("controls excluded, retained spans, overhead and healthy alternatives", () => {
  for (const [id, n] of Object.entries({
    all: 22,
    clean: 12,
    stale: 2,
    missing: 2,
    restart: 4,
    shared: 2,
  })) {
    const list = groups(events, id);
    assert.equal(list.length, n);
    assert.equal(
      count(list, "resume", "shown", scores),
      id === "shared" ? 0 : id === "all" ? 20 : n,
    );
  }
  assert.deepEqual(
    keys.map((k) => count(groups(events, "all"), k, "shown", scores)),
    [22, 22, 3, 8, 20, 22],
  );
  for (const [k, v] of Object.entries(healthy)) {
    if (k !== "full")
      assert.equal(
        v.calls,
        26 + 2 * events.filter((e) => e.gap > Number(k)).length,
      );
    assert.equal(cost(v, 256), v.plus256);
  }
  for (const k of keys)
    assert.equal(count(events, k, "calls", scores), actual[k].calls);
  assert.ok(cost(healthy[8], 256) < cost(healthy[3], 256));
});
if (process.env.LANTERN_CATCHUP_BROWSER === "1")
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
              ? "artifacts/OfferWatch-Catchup.ko.html"
              : "docs/lantern-catchup.ko.html",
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
          await page.selectOption("#keep", "3");
          await page.selectOption("#extra", "256");
          await fits();
          assert.match(await page.textContent("#receipt"), /LOC08.*두 쪽/);
          if (single && process.env.CATCHUP_CAPTURE === "1")
            await page.screenshot({
              path: "/tmp/catchup164-" + width + ".png",
            });
          for (const g of [
            "clean",
            "restart",
            "shared",
            "missing",
            "stale",
            "all",
          ]) {
            await page.tap("#" + g);
            const list = groups(events, g);
            for (const m of ["calls", "checks", "shown"]) {
              await page.selectOption("#metric", m);
              const values = await page
                .locator(".bar strong")
                .allTextContents();
              assert.deepEqual(
                values.map((v) => parseInt(v, 10)),
                keys.map((k) => count(list, k, m, scores)),
              );
            }
            await fits();
          }
          for (const e of groups(events, "all")) {
            await page.selectOption("#case", e.sku);
            assert.equal(
              await page.locator("#rail .lost").count(),
              Math.max(e.gap - 3, 0),
            );
            assert.ok((await page.textContent("#receipt")).startsWith(e.sku));
          }
          await page.selectOption("#keep", "8");
          await page.selectOption("#extra", "512");
          assert.match(
            await page.textContent("#estimate"),
            /0회.*26회.*18,536/,
          );
          await page.tap("#shared");
          assert.match(await page.textContent("#receipt"), /양쪽에서/);
          await page.selectOption("#run", "guard");
          assert.match(await page.textContent("#receipt"), /별도 API/);
          assert.deepEqual(
            (await page.locator(".bar strong").allTextContents()).map((s) =>
              parseInt(s, 10),
            ),
            keys.map((k) =>
              count(groups(follow.events, "shared"), k, "shown", follow.scores),
            ),
          );
          await page.tap("#all");
          assert.match(await page.textContent("#status"), /1차 20건에서 2차/);
          await fits();
          await page.selectOption("#run", "original");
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
