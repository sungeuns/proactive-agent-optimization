"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const path = require("node:path"),
  url = require("node:url"),
  fs = require("node:fs");
const root = path.join(__dirname, "..");
const m = require("../docs/lantern-circle.js");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const data = JSON.parse(
  read("docs/lantern-circle-data.js").split(" = ")[1].trim().slice(0, -1),
);
test("compare independent paired audit fixture and bad inputs", () => {
  const text = read("examples/lantern/circle-audit.csv");
  assert.equal(text, data.sample);
  assert.deepEqual(m.audit(text), data.audit);
  assert.deepEqual(
    m.audit("\uFEFF" + text.replaceAll("\n", "\r\n")),
    data.audit,
  );
  for (const bad of [
    null,
    "",
    text + "\n",
    text.replace("w00000003", "w00000001"),
    text.replace("297700", "-1"),
    text.replace("297700", "9007199254740992"),
    text.replace("w00000001", "<img>"),
    text.replace("1000", "1000.0"),
    text.replace("31000", "1000"),
    text.replace("1000", "01000"),
    text + " ".repeat(2097153),
  ])
    assert.throws(() => m.audit(bad));
  const [header, line] = text.split("\n");
  const variants = [
    "1,1200,297700,1",
    "1,999,297700,1",
    "1,31000,297700,1",
    "1,1200,297699,1",
    "1,1200,297700,0",
    "2,1200,297700,1",
    "0,,,",
  ];
  for (const old of variants)
    for (const now of variants)
      for (const a of [0, 1])
        for (const b of [0, 1]) {
          const row =
            line.split(",").slice(0, 5).join(",") +
            [",", a, ",", old, ",", b, ",", now].join("");
          const report = m.audit(header + "\n" + row);
          assert.equal(report.paired_eligible, a * b);
          assert.equal(
            report.paired.lost,
            Number(old === variants[0] && now !== variants[0] && a * b === 1),
          );
        }
});
test("all 80 scenario cells reproduce the observed work and screen counts", () => {
  const doc = JSON.parse(read("results/measured/lantern-circle.json"));
  assert.deepEqual(
    doc.rows.map((r) => r.kind),
    Object.keys(m.cases).slice(1),
  );
  for (const row of doc.rows) {
    for (const fmt of ["html", "json"])
      for (const policy of Object.keys(m.policies)) {
        const k = fmt + "_" + policy;
        const a = row.rounds.slice(1).map((t) => t.arms[k]);
        const ms = row.rounds.map((x) => x.lanes?.[k].ms || 0);
        const o = data.scores[row.kind][k];
        assert.equal(
          o.wakes,
          a.reduce((s, r) => s + r.calls.length, 0),
        );
        assert.equal(
          o.visits,
          a.reduce((s, r) => s + r.count, 0),
        );
        assert.equal(
          o.http,
          row.rounds.length + 3 * a.filter((r) => r.cart).length,
        );
        assert.equal(o.shown, ms.filter((n) => n >= 500).length);
        assert.equal(o.visible_ms, Math.max(...ms));
        assert.equal(
          o.return_ms,
          a.reduce((s, r) => s + r.finish - r.start, 0),
        );
        assert.equal(
          data.scores[row.kind][fmt + "_local"].shown,
          m.cases[row.kind][1],
        );
      }
  }
  assert.equal(data.measured.rows, 800);
  assert.equal(data.measured.paired.both, 6);
  assert.equal(data.measured.paired.lost, 0);
});
if (process.env.LANTERN_CIRCLE_BROWSER === "1")
  test("offline browser, both formats, 9 filters, privacy reset and mobile", async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        hasTouch: true,
        locale: "ko-KR",
      });
      const requests = [],
        errors = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      const single = Boolean(process.env.CIRCLE_SINGLE);
      const file = url.pathToFileURL(
        path.join(
          root,
          single
            ? "artifacts/OfferWatch-Circle.ko.html"
            : "docs/lantern-circle.ko.html",
        ),
      ).href;
      await page.goto(file);
      assert.equal(await page.textContent("#wakes"), "1,898 → 6회");
      for (const fmt of ["html", "json"]) {
        await page.selectOption("#fmt", fmt);
        for (const [name, [, n, reason]] of Object.entries(m.cases)) {
          await page.selectOption("#scenario", name);
          assert.equal(await page.textContent("#reason"), reason);
          assert.equal(
            await page.textContent("#success"),
            n ? n + " / " + n + "건" : "해당 기회 없음",
          );
          assert.equal(await page.locator("#table .grid").count(), 5);
        }
      }
      await page.selectOption("#scenario", "total");
      assert.match(await page.textContent("#advice"), /만료 1건/);
      await page.fill("#csv", "<img src=x>");
      assert.ok(await page.isHidden("#pairs"));
      await page.tap("#run");
      assert.ok(await page.isVisible("#err"));
      await page.tap("#clear");
      assert.equal(await page.inputValue("#csv"), "");
      await page.tap("#sample");
      assert.equal(await page.inputValue("#csv"), data.sample);
      for (const width of [
        320, 360, 390, 540, 610, 660, 661, 820, 1024, 1300,
      ]) {
        await page.setViewportSize({ width, height: 940 });
        await page.evaluate(() => {
          window.scrollTo(0, 0);
        });
        if (single && [390, 1300].includes(width))
          await page.screenshot({
            path: "/tmp/ow-circle-157-" + width + ".png",
            fullPage: true,
          });
        await page.evaluate(() => {
          document.querySelectorAll("details").forEach((d) => (d.open = true));
        });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "width " + width,
        );
        await page.evaluate(() => {
          document.querySelectorAll("details").forEach((d) => (d.open = false));
        });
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
