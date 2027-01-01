"use strict";
const { chromium } = require("playwright"),
  { readFileSync } = require("node:fs"),
  { pathToFileURL } = require("node:url"),
  { dirname, resolve } = require("node:path"),
  assert = require("node:assert/strict");
(async () => {
  const file = resolve(process.argv[2] || "docs/catchup.ko.html"),
    data = JSON.parse(
      readFileSync(
        resolve(dirname(file), "../examples/option-updates/measured.json"),
      ),
    );
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ locale: "ko-KR" }),
      errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route(/https?:/, (r) => {
      errors.push("network");
      return r.abort();
    });
    await page.goto(pathToFileURL(file).href);
    page.setDefaultTimeout(3000);
    const $ = (id) => page.locator("#" + id);
    assert.deepEqual(data, JSON.parse(await $("measurements").textContent()));
    for (const width of [320, 360, 768, 1280]) {
      await page.setViewportSize({ width, height: 930 });
      for (const step of [1, 2, 3, 5]) {
        await page.locator('[data-steps="' + step + '"]').click();
        assert.equal(await page.locator("#track li").count(), step + 1);
        assert.equal(await page.locator("#track .skip").count(), step - 1);
        const row = data.find(
          (x) => x.case[0] === "stock" && x.case[1] === step,
        );
        assert.match(
          await $("story").textContent(),
          new RegExp("^" + row.case[2] + "번"),
        );
        assert.deepEqual(
          await page.locator("#compare b").allTextContents(),
          ["last", "three", "fetch"].map((k) =>
            row.by[k].confirmed
              ? "제때 표시"
              : row.by[k].unknown
                ? "화면 미확인"
                : "표시 없음",
          ),
        );
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      }
      for (const scope of [
        "main",
        "picked",
        "extra",
        "late",
        "cold",
        "revoked",
        "over",
      ]) {
        await $("scope").selectOption(scope);
        const rows =
          scope === "main"
            ? data.slice(0, 24)
            : scope === "extra"
              ? data.slice(24)
              : data.filter((r) =>
                  scope === "picked"
                    ? r.case[0] === "stock" && r.case[1] === 5
                    : r.case[0] === scope,
                );
        const eligible = rows.filter((r) => r.eligible).length;
        for (const first of [false, true]) {
          await $("first").setChecked(first);
          const expected = [
            "cached",
            "all",
            "html",
            "linked",
            "last",
            "one",
            "three",
            "fetch",
          ].map((k) => {
            const sum = (f) => rows.reduce((a, row) => a + row.by[k][f], 0);
            return [
              eligible ? sum("confirmed") + "/" + eligible : "—",
              String(sum("checks")),
              String(sum("gets")),
              (
                sum("body") +
                sum("snapshot") +
                (first ? sum("initial") : 0)
              ).toLocaleString("ko-KR"),
            ];
          });
          assert.deepEqual(
            await page
              .locator("#results tr")
              .evaluateAll((rows) =>
                rows.map((r) =>
                  Array.from(r.querySelectorAll("td"), (c) => c.textContent),
                ),
              ),
            expected,
          );
          assert.equal(
            await page.evaluate(() => document.documentElement.scrollWidth),
            width,
          );
        }
      }
    }
    await page.locator('a[href="variants.ko.html"]').click();
    await page.locator('a[href="catchup.ko.html"]').click();
    await $("results").waitFor();
    assert.deepEqual(errors, []);
    console.log(
      "4 widths, 16 timelines, 56 display and cost tables and offline return link verified",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
