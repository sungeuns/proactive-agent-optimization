"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve, dirname } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const file = resolve(process.argv[2] || "docs/rules.ko.html");
const dir = resolve(dirname(file), "../examples/rules");
const data = JSON.parse(
  readFileSync(resolve(dir, "measurements.json"), "utf8"),
);

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ locale: "ko-KR" });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route(/https?:/, (route) => {
      errors.push("network");
      return route.abort();
    });
    await page.goto(pathToFileURL(file).href);
    page.setDefaultTimeout(4000);
    const $ = (s) => page.locator("#" + s);
    assert.equal(await page.locator("#rows .row").count(), 8);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      $("save").click(),
    ]);
    assert.equal(download.suggestedFilename(), "change.html");
    assert.deepEqual(
      readFileSync(await download.path()),
      readFileSync(resolve(dir, "change.html")),
    );
    assert.deepEqual(JSON.parse(await $("measures").textContent()), data);
    for (const size of [48, 192]) {
      await $("size").selectOption(String(size));
      for (const method of ["digest", "common"]) {
        await $("base").selectOption(method);
        for (const every of [0, 10, 5]) {
          await $("every").selectOption(String(every));
          const text = await $("breakEven").textContent();
          const start =
            method === "common"
              ? size === 192 && !every
                ? 27
                : 0
              : size === 192
                ? 4
                : every
                  ? 0
                  : 17;
          assert.ok(text.startsWith(start ? start + "회째" : "100회 안에"));
          if (size === 192 && every === 5 && method === "digest")
            assert.ok(text.includes("16회째부터"));
        }
      }
    }
    let count = 0;
    for (const w of [320, 360, 768, 1280]) {
      await page.setViewportSize({ width: w, height: 900 });
      for (const run of ["first", "repeat"]) {
        await $("run").selectOption(run);
        for (const band of ["normal", "extra", "wide"]) {
          await $("band").selectOption(band);
          const rows = data[run].filter((r) => r.band === band);
          for (const unit of ["wait", "inbox", "out"]) {
            await $("unit").selectOption(unit);
            assert.equal(await $("setup").isDisabled(), unit !== "out");
            for (const initial of unit === "out" ? [true, false] : [false]) {
              if (unit === "out") await $("setup").setChecked(initial);
              const reported = await page
                .locator("#rows .row")
                .evaluateAll((rs) =>
                  rs.map((r) => [
                    r.dataset.key,
                    r.querySelector("progress").value,
                    ...[...r.querySelectorAll("[data-metric]")].map((m) =>
                      Number(m.lastChild.data),
                    ),
                  ]),
                );
              for (const [k, v, ...counts] of reported) {
                const obs = rows.map((r) => r.by[k]);
                const times = obs
                  .map((o) => o.wait)
                  .filter((n) => n !== null)
                  .sort((a, b) => a - b);
                const expect =
                  unit === "wait"
                    ? (times[Math.floor(times.length / 2)] +
                        times[Math.floor((times.length - 1) / 2)]) /
                      2
                    : rows.reduce(
                        (s, r) => s + r.by[k][unit] + (initial ? r.initial : 0),
                        0,
                      ) / rows.length;
                assert.equal(v, expect);
                assert.deepEqual(
                  counts,
                  ["record", "hit", "missing"].map((n) =>
                    obs.reduce((s, r) => s + r[n], 0),
                  ),
                );
              }
              assert.equal(
                await page.evaluate(
                  () => document.documentElement.scrollWidth > innerWidth,
                ),
                false,
              );
              count++;
            }
          }
        }
      }
    }
    for (const p of [90000, 100000, 110000, 120000]) {
      await $("price").selectOption(String(p));
      for (const b of ["before", "after"]) {
        await $("basis").selectOption(b);
        for (const gap of [true, false]) {
          await $("gap").setChecked(gap);
          const body = await $("fragment").textContent();
          assert.equal(body.includes("Revision " + (gap ? 3 : 2)), true);
          assert.equal(body.includes("SKU UTC"), !gap && p !== 120000);
          const total =
            p - 10000 + ((b === "after" ? p - 10000 : p) < 100000 ? 15000 : 0);
          const decision = await $("decision").textContent();
          assert.ok(
            gap
              ? decision.includes("누락")
              : decision.includes(total.toLocaleString("ko-KR") + "원"),
          );
          assert.equal(
            decision.includes("후보입니다."),
            !gap && total <= 100000,
          );
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      count,
      "offline comparisons, 16 notices, verified download, no network requests",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
