"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const trial = path.join(root, "docs/lantern-latch-pulse-gap-fit.ko.html");
const history = path.join(root, "docs/lantern-latch-pulse-gap.ko.html");
const source = fs.readFileSync(trial, "utf8");
const summary = JSON.parse(
  fs.readFileSync(history, "utf8").match(/const measured=([^\n]*);/)[1],
).scope.retail;

test("fit is a self-contained private static document", () => {
  const css = source.split("<style>")[1].split("</style>")[0];
  const digest = createHash("sha256").update(css).digest("base64");
  assert.ok(
    source.includes("default-src 'none'; style-src 'sha256-" + digest + "'"),
  );
  assert.doesNotMatch(
    source,
    /<(?:script|iframe|embed|form|link|img)\b|url\(|@import|\b(?:href|src)=/i,
  );
  assert.match(source, /즉시 발행/);
  assert.match(source, /처리 10건, 제때 발견 5건/);
  assert.match(source, /2 \/ 4/);
  assert.doesNotMatch(source, /BOOK|BAG|MUG|TEA|KRW|98000|100000|\$\w+/);
});

test("every timing and cap control comes from the pinned retail replay", () => {
  const panels = JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        "results/measured/lantern-latch-pulse-gap-market-limit.json",
      ),
      "utf8",
    ),
  ).panels;
  for (const [year, d] of Object.entries(summary)) {
    for (const key of ["all", "active"]) {
      const items =
        key === "active" ? [panels[year].active] : Object.values(panels[year]);
      const records = d.immediate[key];
      assert.equal(Object.keys(records).length, 9);
      for (const delay of [0, 10, 60])
        for (const cap of [14, 28, 56]) {
          const mode = "w0_d" + delay + "_c" + cap;
          for (const field of [
            "requests",
            "sent",
            "both_within3h",
            "within3h",
            "cap_missed",
            "missed",
          ]) {
            const count = items.reduce(
              (n, r) =>
                n +
                (field === "missed"
                  ? r.counts.episodes - r.arms[mode].found
                  : r.arms[mode][field]),
              0,
            );
            assert.equal(records[mode][field], count);
          }
        }
    }
  }
});

test(
  "offline retail coverage, local handoff and report fit 320px to desktop",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 90000,
  },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const tab = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      tab.setDefaultTimeout(5500);
      const errors = [];
      tab.on("pageerror", (e) => errors.push(e.message));
      tab.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      tab.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await tab.goto(pathToFileURL(history).href + "#scope");
      const numbers = (id) =>
        tab
          .locator("#" + id)
          .evaluate((el) =>
            el.textContent.replaceAll(",", "").match(/\d+/g).map(Number),
          );
      for (const [year, d] of Object.entries(summary)) {
        await tab.selectOption("#marketYear", year);
        for (const key of ["all", "active"]) {
          await tab.selectOption("#marketBase", key);
          for (const delay of [0, 10, 60])
            for (const cap of [14, 28, 56]) {
              await tab.selectOption("#fastDelay", String(delay));
              await tab.selectOption("#fastCap", String(cap));
              const a = d.immediate[key]["w0_d" + delay + "_c" + cap];
              assert.deepEqual(await numbers("fastPair"), [
                d.hourly,
                a.both_within3h,
              ]);
              assert.deepEqual(await numbers("fastFind"), [
                a.within3h,
                a.missed,
                a.cap_missed,
              ]);
              assert.deepEqual((await numbers("fastWork")).slice(0, 3), [
                a.sent,
                a.requests,
                a.sent + a.requests,
              ]);
            }
        }
      }
      await tab.setViewportSize({ width: 320, height: 840 });
      assert.ok(
        await tab.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      );
      await tab.locator('#scope button[aria-controls="sizeChoices"]').click();
      assert.ok(await tab.locator("#fast").isHidden());
      await tab
        .locator('#scope a[href="lantern-latch-pulse-gap-fit.ko.html"]')
        .click();
      await tab.waitForURL(pathToFileURL(trial).href);
      await tab.keyboard.press("Tab");
      await tab.keyboard.press("Enter");
      await tab.locator("details[open]").waitFor();
      await tab.locator("details summary").last().click();
      for (const width of [
        320, 360, 390, 420, 421, 540, 695, 696, 740, 820, 821, 1120, 1440,
      ]) {
        await tab.setViewportSize({ width, height: 900 });
        const metrics = await tab.evaluate(() => ({
          overflow: document.documentElement.scrollWidth > innerWidth,
          clipped: [...document.querySelectorAll("th,td,.bar")]
            .filter(
              (e) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 1,
            )
            .map((e) => e.innerText),
          labels: [...document.querySelectorAll("tbody tr.m60")].length,
          missed: document.querySelector("tbody tr.m60 td:nth-child(4)")
            .innerText,
        }));
        assert.equal(metrics.overflow, false, String(width));
        assert.deepEqual(metrics.clipped, [], String(width));
        assert.equal(metrics.labels, 2);
        assert.equal(metrics.missed, "3");
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
