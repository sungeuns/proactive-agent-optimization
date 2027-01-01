"use strict";
const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const { readFileSync } = require("node:fs");
const { resolve, dirname } = require("node:path");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const file = resolve(process.argv[2] || "docs/digest.ko.html");
const root = resolve(dirname(file), "..");
const source = resolve(root, "examples/digest");
const data = JSON.parse(readFileSync(resolve(source, "measured.json")));
const python = (module, ...args) =>
  execFileSync("python3", ["-E", "-s", "-B", "-m", module, ...args], {
    cwd: root,
    timeout: 10000,
  });

(async () => {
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
    page.setDefaultTimeout(4000);
    const $ = (id) => page.locator("#" + id);
    assert.deepEqual(JSON.parse(await $("measurements").textContent()), data);
    async function save(key) {
      await $("file").selectOption(key);
      const [d] = await Promise.all([
        page.waitForEvent("download"),
        $("save").click(),
      ]);
      return d.path();
    }
    const original = await save("json");
    const pack = JSON.parse(readFileSync(original));
    assert.equal(pack.offers.length, 384);
    const layouts = ["html", "inline", "tail", "table", "lead", "compact"];
    for (const key of layouts) {
      const actual = await save(key);
      assert.deepEqual(
        readFileSync(actual),
        python("tools.digest", original, "--publish", key),
      );
      const results = JSON.parse(
        python(
          "tools.digest_focus",
          resolve(source, "approved.json"),
          actual,
          "--rows",
          "384",
          "--format",
          key,
        ),
      );
      assert.deepEqual(results.hints, [["UTC", 100000]]);
      assert.deepEqual(results.absent, ["LAB-5"]);
    }
    const caps = [1, 58, 59, 60, 61, 4000, 6119, 20000, 95455, 95456, 1048576];
    const expect = {};
    for (const cap of caps)
      expect[cap] = JSON.parse(
        python("tools.digest", original, "--bytes", String(cap)),
      );
    for (const width of [320, 360, 768, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      for (const cap of caps) {
        await $("cap").fill(String(cap));
        const bars = await page
          .locator("#lines .snip")
          .evaluateAll((lines) =>
            lines.map((l) => [
              l.dataset.layout,
              l.querySelector("progress").value,
              Number(l.lastChild.textContent.replaceAll(",", "")),
            ]),
          );
        assert.equal(bars.length, 6);
        for (const [key, n, size] of bars) {
          assert.equal(n, expect[cap][key].visible);
          assert.equal(size, expect[cap][key].bytes);
        }
      }
      for (const band of ["normal", "short", "full", "small", "extra"]) {
        await $("band").selectOption(band);
        const rows = await page
          .locator("#actual .method")
          .evaluateAll((lines) =>
            lines.map((l) => [
              l.dataset.key,
              ...[...l.querySelectorAll("[data-field]")].map((x) => [
                x.dataset.field,
                Number(x.lastChild.data),
              ]),
            ]),
          );
        assert.equal(rows.length, 8);
        for (const [key, ...metrics] of rows) {
          assert.equal(metrics.length, 4);
          for (const [field, num] of metrics) {
            assert.equal(
              num,
              data
                .filter((r) => r.band === band)
                .reduce((s, r) => s + r.by[key][field], 0),
            );
          }
        }
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth > innerWidth,
          ),
          false,
        );
      }
    }
    for (const [input, val] of [
      ["cap", "0"],
      ["cap", "1.3"],
      ["end", "2030-02-29T00:00:00Z"],
      ["items", "X 12\nX 15"],
      ["items", "<p> 10000"],
      ["items", "A 0123"],
      ["items", "OFF 0"],
      ["items", ""],
    ]) {
      await $("restore").click();
      await $(input).fill(val);
      assert.equal(await $("save").isDisabled(), true);
      assert.equal(await page.locator("#lines .snip").count(), 0);
    }
    await $("restore").click();
    assert.equal(await $("save").isEnabled(), true);
    assert.deepEqual(errors, []);
    console.log(
      "44 cap and viewport pairs, 20 result tables, 7 exact exports, 6 agent handoffs and 8 invalid inputs passed, offline",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
