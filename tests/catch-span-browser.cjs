"use strict";
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");
const root = path.resolve(__dirname, "..");
const start = pathToFileURL(path.join(root, "docs/catch-span.ko.html")).href;
const raw = require("../results/measured/catch-span.json");
(async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      locale: "ko-KR",
      offline: true,
      serviceWorkers: "block",
    });
    const problems = [];
    context.on("request", (r) => {
      if (r.url() !== start && !r.url().startsWith("blob:"))
        problems.push(r.url());
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("pageerror", (e) => problems.push(e.message));
    page.on("console", (e) => {
      if (e.type() === "error") problems.push(e.text());
    });
    const id = (n) => page.locator("#" + n);
    const fit = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
      );
    const download = async (k, name) => {
      const [d] = await Promise.all([
        page.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(d.suggestedFilename(), name);
      const body = fs.readFileSync(await d.path());
      await d.delete();
      return body;
    };
    await page.goto(start);
    assert.match(await page.locator(".foot").innerText(), /기준점 T · 0초/);
    assert.equal(await id("case").inputValue(), "5");
    assert.equal(await page.locator("#case option").count(), 22);
    assert.equal(await page.locator("#method option").count(), 6);
    await page.locator("#duration summary").press("Enter");
    assert.equal(await page.locator("#delays tr").count(), 8);
    for (const [i, n] of [
      [2, 1],
      [3, 5],
    ]) {
      const cells = await page
        .locator("#delays td:nth-child(" + i + ")")
        .allTextContents();
      assert.equal(cells.filter((v) => v !== "보류").length, n);
    }
    await page.locator("#lab summary").press("Enter");
    const reader = await download("reader", "offerwatch_catch_span.py");
    const disk = path.join(root, "tools/offerwatch_catch_span.py");
    assert.deepEqual(reader, fs.readFileSync(disk));
    for (const width of [1440, 920, 768, 690, 480, 392, 360, 320]) {
      await page.setViewportSize({ width, height: 870 });
      await fit();
    }
    const names = ["seen", "clock", "pair", "peak", "full", "bands"];
    for (const fmt of ["api", "html"]) {
      await id(fmt).click();
      for (const [button, cap] of [
        ["lower", 99000],
        ["upper", 100000],
      ]) {
        await id(button).click();
        for (const [i, w] of raw.waves.entries()) {
          await id("case").selectOption(String(i));
          assert.equal(await id("case").inputValue(), String(i));
          if (w.case === "delay") {
            const offset = cap === 99000 ? "+0.100초" : "-0.784초";
            assert.ok((await id("reason").innerText()).includes(offset));
          }
          const status = await page.locator(".lane strong").allTextContents();
          assert.equal(status.length, 6);
          for (const [index, name] of names.entries()) {
            const log = w.logs[[fmt, name, cap].join("-")];
            const visible = ["기한 내 표시", "잘못 표시", "기한 초과"].includes(
              status[index],
            );
            assert.equal(visible, !!log.identifier);
            if (w.case === "delay" && name === "bands")
              assert.equal(
                status[index],
                cap === 99000 ? "기한 내 표시" : "미표시",
              );
            if (w.case === "steps" && name === "pair" && cap === 100000)
              assert.equal(status[index], "잘못 표시");
          }
          assert.equal(
            await id("download").isDisabled(),
            w.case === "withdraw",
          );
          await fit();
        }
        const values = await page.locator("#summary tr").evaluateAll((rs) =>
          rs.map((r) =>
            Array.from(r.querySelectorAll("td"))
              .slice(0, 2)
              .map((t) => t.innerText),
          ),
        );
        assert.deepEqual(
          values,
          [
            [13, 8],
            [13, 4],
            [25, 2],
            [26, 0],
            [27, 0],
            [27, 0],
          ].map(([a, b]) => [a + " / 28", b + " / 16"]),
        );
        await id("case").selectOption("18");
        for (const mode of names) {
          await id("method").selectOption(mode);
          const blob = await download("download", "span.json");
          const input = JSON.parse(blob);
          assert.equal(input.cap, cap);
          assert.equal(input.last.mode, mode);
          const observed = raw.waves[18].logs[[fmt, mode, cap].join("-")];
          assert.equal(input.now, observed.last.end);
          const result = spawnSync("python3", ["-I", "-B", disk], {
            input: blob,
            encoding: "utf8",
          });
          assert.equal(result.status, 0);
          assert.deepEqual(JSON.parse(result.stdout), observed.review);
        }
      }
    }
    assert.deepEqual(problems, []);
    console.log(
      "PASS all 528 matched displays, 24 downloaded device replays, both formats and 8 widths offline",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
