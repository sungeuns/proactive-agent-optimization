"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/resume.ko.html")),
).href;
const { rows } = JSON.parse(
  readFileSync(resolve(root, "results/resume-woo.json")),
);
async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({
      offline: true,
      acceptDownloads: true,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:")) errors.push(r.url());
    });
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.goto(url);
    for (const width of [320, 390, 768, 1280]) {
      await page.setViewportSize({ width, height: 910 });
      const traces = await page.evaluate(() => {
        const logs = [];
        const el = (id) => document.getElementById(id);
        const choose = (id, v) => {
          el(id).value = v;
          el(id).dispatchEvent(new Event("change"));
        };
        for (const suffix of ["", "_data"]) {
          choose("format", suffix);
          for (let i = 0; i < 16; i++) {
            choose("event", i);
            if (document.documentElement.scrollWidth > innerWidth)
              throw Error("overflow");
            const lanes = [...el("lanes").children].map((d) => ({
              k: d.dataset.key,
              displays: [...d.querySelectorAll('rect[y="14"]')].map(
                (t) => +t.getAttribute("x"),
              ),
              requests: [...d.querySelectorAll("line")].map(
                (t) => +t.getAttribute("x1"),
              ),
              status: d.querySelector("strong").textContent,
            }));
            logs.push({ suffix, i, lanes });
          }
        }
        return logs;
      });
      assert.equal(traces.length, 32);
      for (const { suffix, i, lanes } of traces) {
        const row = rows[i];
        assert.equal(lanes.length, 4);
        for (const lane of lanes) {
          const k = lane.k,
            score = row.screens[k].score;
          assert.equal(k.endsWith("_data"), !!suffix);
          assert.deepEqual(
            lane.requests,
            row.calls.flatMap((c) => c[k].requested ?? []),
          );
          assert.deepEqual(
            lane.displays,
            score.brackets.map((b) => b.by),
          );
          assert.equal(lane.status === "판정 보류", !score.coverage);
        }
      }
    }
    const n = await page.locator("#compare option").count();
    assert.equal(n, 10);
    const seen = new Set();
    for (let i = 0; i < n; i++) {
      await page.selectOption("#compare", String(i));
      const promise = page.waitForEvent("download");
      await page.click("#save");
      const download = await promise;
      const name = download.suggestedFilename().replace(/\.json$/, "");
      const ref = execFileSync(
        "python3",
        ["-B", "-m", "tools.resume_report", "--export", name],
        { cwd: root },
      );
      assert.deepEqual(
        JSON.parse(readFileSync(await download.path())),
        JSON.parse(ref),
      );
      seen.add(name);
    }
    assert.equal(seen.size, 10);
    assert.match(await page.textContent("#cost"), /같습니다/);
    await page.focus("#weight");
    await page.keyboard.press("End");
    assert.match(
      await page.textContent("#cost"),
      /비용 500.*보류 비용이 더 낮/,
    );
    await page.focus("#before");
    await page.keyboard.press("End");
    assert.match(await page.textContent("#cost"), /재시도 비용이 더 낮/);
    assert.deepEqual(errors, []);
    console.log(
      "128 traces at four widths, 10 offline paired exports and both loss choices verified",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
