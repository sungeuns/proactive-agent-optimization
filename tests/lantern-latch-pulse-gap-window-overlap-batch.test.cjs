"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");

const root = path.resolve(__dirname, "..");
const file = path.join(
  root,
  "docs/lantern-latch-pulse-gap-window-priority.ko.html",
);
const sources = ["diesel", "example"];
const sizes = ["2000/1", "2000/10", "2000/100", "100/100", "2000/2000"];
const orders = ["first", "middle", "last"];
const fmt = (n) => n.toLocaleString("ko-KR");
const asMs = (n) =>
  n.toLocaleString("ko-KR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }) + "ms";

test("batch controls distinguish local timing from 500-watch display observations", () => {
  const html = fs.readFileSync(file, "utf8");
  assert.match(html, /href="#batch"/);
  const section = html.match(
    /<section id="batch"[^>]*>([\s\S]*?)<\/section>/,
  )[1];
  assert.deepEqual(
    Array.from(section.matchAll(/<option value="([^"]+)"/g), (m) => m[1]),
    [...sources, ...sizes, ...orders],
  );
  assert.equal(section.match(/aria-live="polite"/g).length, 2);
  assert.match(section, /6회 중앙값/);
  assert.match(section, /순서마다 2회/);
  assert.match(section, /<button id="batchKit">/);
});

function reference() {
  const python = [
    "import base64, json",
    "from optional import lantern_latch_pulse_gap_window_overlap_batch as timing",
    "from optional import lantern_latch_pulse_gap_window_overlap_batch_shop as display",
    "from optional.lantern_latch_pulse_gap_window_overlap_batch_kit import build",
    "print(json.dumps([timing.summarize(timing.read()), display.grade(display.read())['cases'], base64.b64encode(build()).decode()]))",
  ].join("\n");
  return JSON.parse(
    execFileSync("python3", ["-B", "-c", python], {
      cwd: root,
      timeout: 20000,
      encoding: "utf8",
    }),
  );
}

async function checkTiming(get, row, size) {
  const methods = row.methods;
  const keys =
    size === "2000/2000" ? ["batch"] : ["separate", "indexed", "open", "batch"];
  const times = keys.map((k) => methods[k].wall_ms);
  const labels = await get("Bars span").allInnerTexts();
  assert.deepEqual(await get("Bars b").allInnerTexts(), times.map(asMs));
  assert.deepEqual(
    await get("Bars meter").evaluateAll((nodes) =>
      nodes.map((n) => [n.getAttribute("aria-label"), n.value, n.max]),
    ),
    times.map((v, i) => [labels[i], v, Math.max(...times)]),
  );
  assert.equal(
    await get("Count").innerText(),
    `6회에 걸쳐 확인한 후보 합계 ${fmt(row.tickets)}건`,
  );
  const disk = await get("Disk").innerText();
  assert.ok(disk.endsWith(`묶음 ${fmt(methods.batch.db_bytes / 1024)} KiB`));
  const ratio = row.ratios.indexed;
  const time = await get("Time").innerText();
  const range = await get("Range").innerText();
  if (size === "2000/2000") {
    assert.equal(ratio, undefined);
    assert.equal(time, "묶음 처리만 측정했습니다");
    assert.equal(range, "같은 수의 개별 처리 시간은 비교하지 않았습니다.");
    assert.doesNotMatch(disk, /개별/);
  } else {
    assert.ok(
      disk.includes(`개별 합계 ${fmt(methods.indexed.db_bytes / 1024)} KiB`),
    );
    assert.equal(
      time,
      `개별 처리 시간 ÷ 묶음 처리 시간 = ${ratio.median.toFixed(2)}`,
    );
    assert.equal(
      range,
      `6회 범위 ${ratio.min.toFixed(2)} ~ ${ratio.max.toFixed(2)} · 10배 이상 ${ratio.ge10}회`,
    );
  }
  assert.match(
    await get("Advice").innerText(),
    size === "2000/1" ? /더 느린 경우/ : /동시에 확인/,
  );
}

test(
  "offline batch timings, display deadline observations and portable ZIP",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 60000,
  },
  async () => {
    const [timing, display, kit] = reference();
    const browser = await require("playwright").chromium.launch();
    try {
      const p = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      p.setDefaultTimeout(4500);
      const errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      p.on("request", (req) => {
        if (!req.url().startsWith("file:")) errors.push(req.url());
      });
      await p.goto(pathToFileURL(file).href);
      await p.locator('nav a[href="#batch"]').press("Enter");
      await p.waitForURL((url) => url.hash === "#batch");
      const get = (suffix) => p.locator("#batch" + suffix);
      assert.equal(await get("Source").inputValue(), "diesel");
      assert.equal(await get("Size").inputValue(), "2000/100");
      assert.equal(await get("Order").inputValue(), "last");
      await checkTiming(get, timing.diesel["2000/100"], "2000/100");
      const widths = [320, 375, 540, 670, 671, 1280];
      let i = 0;
      for (const source of sources) {
        await get("Source").press(source === "diesel" ? "Home" : "ArrowDown");
        assert.equal(await get("Source").inputValue(), source);
        for (const size of sizes) {
          await p.setViewportSize({
            width: widths[i++ % widths.length],
            height: 950,
          });
          await get("Size").press(size === sizes[0] ? "Home" : "ArrowDown");
          assert.equal(await get("Size").inputValue(), size);
          await checkTiming(get, timing[source][size], size);
          assert.ok(
            await get("").evaluate(
              (section) =>
                document.documentElement.scrollWidth <= innerWidth &&
                Array.from(
                  section.querySelectorAll("meter, select, b, button"),
                ).every((n) => {
                  const box = n.getBoundingClientRect();
                  return (
                    box.width > 0 && box.left >= 0 && box.right <= innerWidth
                  );
                }),
            ),
          );
        }
      }
      for (const position of orders) {
        await get("Order").press(position === "first" ? "Home" : "ArrowDown");
        assert.equal(await get("Order").inputValue(), position);
        const pair = [display[position], display[position + "_again"]];
        for (const [arm, id] of [
          ["open", "Open"],
          ["batch", "Together"],
        ]) {
          const elapsed = pair.map((r) => fmt(r[arm].check_ms)).join(" · ");
          assert.equal(await get(id).innerText(), elapsed + "ms");
          for (const r of pair)
            assert.equal(r[arm].check_ms < 1370, r[arm].ms >= 3000);
        }
        const wins = (arm) => pair.filter((r) => r[arm].ms >= 3000).length;
        assert.equal(
          await get("Wins").innerText(),
          `개별 ${wins("open")}회 · 묶음 ${wins("batch")}회`,
        );
        assert.match(
          await get("Meaning").innerText(),
          position === "last" ? /1,370ms를 넘겨/ : /두 번씩/,
        );
      }
      await get("Order").press("Tab");
      assert.equal(
        await p.evaluate(() => document.activeElement.id),
        "batchKit",
      );
      const download = p.waitForEvent("download");
      await p.keyboard.press("Enter");
      const saved = await download;
      assert.equal(saved.suggestedFilename(), "OfferWatch-Trail-Batch.zip");
      assert.deepEqual(
        fs.readFileSync(await saved.path()),
        Buffer.from(kit, "base64"),
      );
      await saved.delete();
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
