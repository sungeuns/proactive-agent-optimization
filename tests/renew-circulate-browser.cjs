"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const dir =
  process.argv[2] && process.argv[2] !== "--data-only"
    ? path.resolve(process.argv[2])
    : root;
const file = path.join(dir, "docs/renew-circulate.ko.html");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/id="records">([^]*?)<\/script>/)[1]);
const run = require("node:child_process").spawnSync(
  "python3",
  [
    "-B",
    "-S",
    "tools/offerwatch_renew_shared_cost.py",
    "examples/renew-circulate/costs.csv",
  ],
  { cwd: dir, encoding: "utf8" },
);
assert.equal(run.status, 0, run.stderr);
assert.deepEqual(JSON.parse(run.stdout), {
  seller: 66407,
  distribution: 3648,
  combined: 70055,
  saving: -7889,
  max_frame_to_save: 0,
});
for (const n of [2, 4, 6, 8]) {
  const x = data["batch" + n],
    y = data["bits" + n];
  assert.equal(x.compact, 10361 * n);
  assert.equal(x.listed, 179 * n);
  assert.equal(x.http, (23837 * n) / 2);
  assert.equal(y.total, 23432 + (14325 * n) / 2 + 32 * 19 * n);
  assert.equal(y.correct, (25 * n) / 2);
  assert.equal(y.listed, y.correct);
}
assert.equal(data.gzip6.total, 85931);
assert.deepEqual(
  ["html", "offers", "batch", "bits"].map((k) => data[k + 6].hit),
  [45, 45, 75, 75],
);
async function main() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 768, 1100, 1440]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
      });
      const issues = [];
      page.on("pageerror", (e) => issues.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) issues.push(r.url());
      });
      await page.goto(pathToFileURL(file).href);
      const content = (id) => page.locator("#" + id).innerText();
      const fit = async () =>
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
      await fit();
      assert.match(await content("decision"), /7,889 B 증가/);
      assert.match(await content("estimate"), /7,889 B 증가/);
      assert.equal(
        (await page.locator(".tile b").allTextContents()).join(),
        "45 / 75,45 / 75,75 / 75,75 / 75",
      );
      for (const mode of ["batch", "compact"]) {
        await page.locator("#encoding").selectOption(mode);
        for (const n of [2, 4, 6, 8]) {
          await page.locator('[data-n="' + n + '"]').click();
          await page.locator("#reset").click();
          const delta =
            data["batch" + n][mode === "batch" ? "http" : "compact"] -
            data["bits" + n].total;
          for (const name of ["decision", "estimate"])
            assert.ok(
              (await content(name)).includes(
                Math.abs(delta).toLocaleString("ko-KR") +
                  (delta > 0 ? " B 절감" : " B 증가"),
              ),
            );
          await fit();
        }
      }
      assert.match(await content("estimate"), /14 B 이하/);
      await page.fill("#frame", "14");
      assert.match(await content("estimate"), /28 B 절감/);
      for (const bad of ["-1", "0", "2e1", "1.1", "1000001", ""]) {
        await page.fill("#frame", bad);
        assert.match(await content("estimate"), /정수/);
        assert.equal(
          await page.locator("#frame").getAttribute("aria-invalid"),
          "true",
        );
      }
      await page.locator("#reset").click();
      await page.fill("#original", "85596");
      assert.match(await content("estimate"), /두 방식이 같습니다/);
      await page.click('[data-n="2"]');
      assert.equal(await page.inputValue("#original"), "85596");
      await page.click("footer a");
      assert.ok(page.url().endsWith("renew-unhold.ko.html"));
      assert.deepEqual(issues, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
main()
  .then(() => console.log("PASS shared stock and aggregate CSV"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
