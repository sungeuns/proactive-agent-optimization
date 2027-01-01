"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const path = require("node:path"),
  fs = require("node:fs"),
  url = require("node:url");
const root = path.join(__dirname, "..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const {
  total,
  keys,
  cases,
  exportNotice,
} = require("../docs/lantern-chime.js");
const groups = JSON.parse(
  read("docs/lantern-chime-data.js")
    .split("\n")[0]
    .split(" = ")[1]
    .trim()
    .slice(0, -1),
);
test("all candidate times, notifications and pixel receipts match the offline tables", () => {
  let n = 0;
  for (const again of [false, true]) {
    const raw = JSON.parse(
      read("results/measured/lantern-chime" + (again ? "-pull" : "") + ".json"),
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
          again
            ? c.wire
                .filter((x) => x[0] === k)
                .map((x) => (x[1] ? x[1] - c.epoch : null))
            : obs.map((x) => x.target),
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
  assert.equal(n, 162);
  const scores = groups.map((g) => keys.map((k) => total(g, k).shown));
  assert.deepEqual(scores, [
    [5, 3, 7, 7, 7, 7],
    [4, 3, 4, 3, 4, 5],
    [0, 0, 0, 0, 0, 0],
    [4, 4, 4, 4, 4, 4],
    [0, 0, 0, 0, 0, 0],
  ]);
});
const csv = read("examples/lantern/chime-seller.csv");
const clock = "2030-05-12T05:10:00Z";
const render = (s) => exportNotice(s, clock, true);
test("seller selects the approved sequence and matches both Python outputs", () => {
  const v = render(csv);
  const pinned = {
    ics: "dfdc45a9448ea3aa24a8588158b1da498e7a7e7c82bae932bd03c7543d0f9d2a",
    html: "8eb50475ee2713d2f5f34ed895acfe65cc8c7788c519825bedd89bef773d7dd0",
  };
  for (const kind of ["ics", "html"]) {
    assert.equal(
      require("node:crypto").createHash("sha256").update(v[kind]).digest("hex"),
      pinned[kind],
    );
    if (process.env.LANTERN_CHIME_BROWSER !== "1") continue;
    const { execFileSync } = require("node:child_process");
    const args = ["-I", "-B", "tools/lantern_chime_seller.py"];
    if (kind === "html") args.push("--html");
    assert.equal(
      v[kind],
      execFileSync("python3", args, { cwd: root, encoding: "utf8" }),
    );
  }
  assert.throws(() => exportNotice(csv, clock, false));
  for (const broken of [
    csv.replace("05:00:00", "09:00:00"),
    csv.replace("05:45:00", "05:05:00"),
    csv.replace(",3,", ",2,"),
    csv.replace("shop.invalid", "shop.local"),
    csv.replace(",1\n", ",0\n"),
    csv.replace("05-12", "02-30"),
    csv.replace("ow-", "<b>"),
    csv.repeat(2),
  ])
    assert.throws(() => render(broken));
  const cancelled = csv.replace("05:45:00Z,CONFIRMED", "05:30:00Z,CANCELLED");
  assert.match(render(cancelled).ics, /STATUS:CANCELLED/);
});
if (process.env.LANTERN_CHIME_BROWSER === "1")
  test("compare 27 cases in both offline editions", async () => {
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
              ? "artifacts/OfferWatch-Chime.ko.html"
              : "docs/lantern-chime.ko.html",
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
              "유지 3건 · 새로 표시 1건 · 놓침 1건 · 둘 다 누락 2건",
            );
            await page.tap('#jumps [data-kind="lost"]');
            assert.equal(await page.inputValue("#case"), "1");
            await page.selectOption("#next", "plain");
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
                path: "/tmp/ow-chime-161-" + width + ".png",
                fullPage: true,
              });
          }
        }
        await page.tap("#seller summary");
        await page.tap("#build");
        assert.ok(await page.isVisible("#error"));
        await page.check("#approval");
        await page.tap("#build");
        assert.match(await page.textContent("#status"), /제3판/);
        for (const [id, kind] of [
          ["#ics", "ics"],
          ["#sentence", "html"],
        ]) {
          const [file] = await Promise.all([
            page.waitForEvent("download"),
            page.click(id),
          ]);
          assert.equal(
            fs.readFileSync(await file.path(), "utf8"),
            render(csv)[kind],
          );
          await file.delete();
        }
        await page.fill("#csv", "invalid");
        assert.ok(!(await page.isChecked("#approval")));
        assert.equal(await page.getAttribute("#ics", "href"), null);
        await page.check("#approval");
        await page.tap("#build");
        assert.ok(await page.isVisible("#error"));
        await page.tap("#reset");
        assert.equal(await page.inputValue("#csv"), csv);
        await page.setViewportSize({ width: 320, height: 900 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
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
