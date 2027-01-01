"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const path = require("node:path"),
  fs = require("node:fs"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const m = require("../docs/lantern-bridge.js");
const d = JSON.parse(
  read("docs/lantern-bridge-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("240 groups, each browser receipt linked to PriceBuddy", () => {
  for (const name of ["first", "repeat"]) {
    const raw = JSON.parse(
      read(
        "results/measured/lantern-bridge" +
          (name === "repeat" ? "-repeat" : "") +
          ".json",
      ),
    );
    const data = d[name];
    for (const k of raw.shop.arms) {
      const cells = data.scores[k];
      assert.equal(cells.length, 12);
      raw.rounds.forEach((logs, i) => {
        const calls = logs.filter((x) => x.key === k);
        const cell = cells[i];
        assert.equal(cell.attempts, calls.length);
        assert.equal(cell.db, calls.filter((x) => x.notified).length);
        assert.equal(cell.origin, calls.flatMap((x) => x.requests).length);
        assert.equal(cell.duplicate, Number(cell.db > 1));
        let longest = 0;
        for (const x of calls.filter((x) => x.notified)) {
          const o = raw.screen.rows.find(
            (r) => r.key === x.key && r.at === x.sent,
          );
          assert.equal(o.title, x.title);
          let last = 0,
            duration = 0,
            seen = false;
          for (const [t, v] of o.samples) {
            assert.ok(t < o.end);
            duration = v && seen && t - last <= 100 ? duration + t - last : 0;
            longest = Math.max(longest, duration);
            seen = v;
            last = t;
          }
        }
        assert.equal(cell.visible_ms, longest);
        assert.equal(cell.success, Number(longest >= 500));
      });
    }
  }
  assert.equal(m.kind(d.first.scores.html_twice[0]), "dup");
  assert.equal(m.kind(d.repeat.scores.json_timer[2]), "late");
});
test("schedule merging, limits and missing deadlines", () => {
  const plan = (rows) => m.plan("start_ms,end_ms\n" + rows, 100, 200, 500);
  assert.equal(m.plan(d.sample, 100, 200, 500).length, 12);
  assert.deepEqual(plan("0,900\n850,950\n950,1000\n1200,2000"), [
    { start: 0, end: 1000, observe: 100, restore: null },
    { start: 1200, end: 2000, observe: null, restore: 2100 },
  ]);
  for (const bad of [
    "",
    "0,0",
    "1,2\n0,1",
    "0,10\n5,7\n1,6",
    "1,2,\n",
    "03,8",
    "1,9007199254740991",
    "0,1\n\n",
    "0.1,100",
    "1,-4",
    "<script>",
  ])
    assert.throws(() => plan(bad));
  for (let i = 1; i < 2000; i++) {
    const [x] = plan("0," + i + "\n" + 2 * i + ",5000");
    assert.equal(x.observe === null, i <= 800);
    assert.equal(x.restore === null, i <= 300);
  }
});
if (process.env.LANTERN_BRIDGE_BROWSER === "1")
  test("offline mobile, display traces and planner", async () => {
    const { chromium } = require("playwright"),
      browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        hasTouch: true,
        locale: "ko-KR",
      });
      const errors = [],
        requests = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      const single = Boolean(process.env.BRIDGE_SINGLE);
      const file = url.pathToFileURL(
        path.join(
          root,
          single
            ? "artifacts/OfferWatch-Bridge.ko.html"
            : "docs/lantern-bridge.ko.html",
        ),
      ).href;
      await page.goto(file);
      for (const run of ["first", "repeat"])
        for (const fmt of ["html", "json"]) {
          await page.selectOption("#runId", run);
          await page.selectOption("#fmt", fmt);
          assert.equal(await page.locator(".dot").count(), 60);
          assert.equal(
            await page.locator(".dot.dup").count(),
            run === "first" ? 1 : 0,
          );
          assert.equal(await page.locator(".dot.late").count(), 3);
          for (const k of Object.keys(m.policies)) {
            await page.tap("#" + k + "0");
            assert.match(
              await page.textContent("#reason"),
              new RegExp(m.policies[k]),
            );
          }
        }
      await page.tap("#timer2");
      assert.match(await page.textContent("#reason"), /표시 시간 부족/);
      assert.match(await page.textContent("#periodic"), /중 6건/);
      assert.match(await page.textContent("#shiftMean"), /4\.83건.*11\.86건/);
      await page.fill("#phase", "2100");
      assert.match(await page.textContent("#periodic"), /중 12건/);
      await page.selectOption("#cost", "1500");
      assert.match(await page.textContent("#periodic"), /중 6건/);
      await page.selectOption("#bound", "0");
      assert.match(await page.textContent("#shiftMean"), /12\.00건/);
      assert.ok(await page.isVisible("#answer"));
      await page.fill("#delay", "2400");
      assert.ok(await page.isHidden("#answer"));
      await page.tap("#run");
      assert.match(await page.textContent("#estimate"), /표시 여유 부족 12건/);
      await page.fill("#csv", "a,b");
      await page.tap("#run");
      assert.ok(await page.isVisible("#error"));
      await page.tap("#clear");
      assert.equal(await page.inputValue("#csv"), "");
      await page.tap("#sample");
      assert.equal(await page.locator("#tasks li").count(), 12);
      for (const width of [
        320, 360, 390, 540, 660, 740, 741, 820, 1024, 1300,
      ]) {
        await page.setViewportSize({ width, height: 940 });
        await page.evaluate(() => window.scrollTo(0, 0));
        if (single && [390, 1300].includes(width))
          await page.screenshot({
            path: "/tmp/ow-bridge-158-" + width + ".png",
            fullPage: true,
          });
        await page.evaluate(() =>
          document.querySelectorAll("details").forEach((e) => (e.open = true)),
        );
        assert.ok(
          await page.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth &&
              [...document.querySelectorAll(".dot")].every(
                (el) => el.scrollWidth <= el.clientWidth,
              ),
          ),
          "width " + width,
        );
        await page.evaluate(() =>
          document.querySelectorAll("details").forEach((e) => (e.open = false)),
        );
      }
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
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
