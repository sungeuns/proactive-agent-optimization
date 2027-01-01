"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const zlib = require("node:zlib");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const local = (file) =>
  require("node:url").pathToFileURL(path.join(root, "docs", file)).href;
const uri = local("renew-display.ko.html");
const measured = (name) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-" + name + ".json"),
    ),
  );
const docs = measured("delivery"),
  retry = measured("requote");
const modes = ["html", "date", "probe", "markup", "packet"];
const format = (price) => price.toLocaleString("ko-KR") + "원";

function expected(doc) {
  const frames = JSON.parse(
    zlib.inflateSync(Buffer.from(doc.frames, "base64")),
  );
  const targets = [];
  const out = {};
  for (const stage of ["early", "late"]) {
    targets.push(
      doc[stage + "_bills"]
        .filter((b) => !b.on_sale)
        .map((b) => b.sku.slice(3)),
    );
  }
  assert.equal(new Set(targets.flat()).size, 4);
  for (const mode of modes) {
    const counts = [doc.selected[mode].length, 0, 0, 0],
      products = [];
    assert(counts[0] <= 4);
    for (const bill of doc.oracle) {
      const frame = frames[bill.sku][mode];
      const id = bill.sku.slice(3),
        selected = doc.selected[mode].includes(bill.sku);
      const sampled = targets.findIndex((group) => group.includes(id));
      const target = sampled !== -1,
        visible = frame.first !== null;
      const verdict = visible
        ? target
          ? "적중"
          : "조건 외"
        : selected
          ? "보류"
          : target
            ? "누락"
            : "미표시";
      const check = target ? doc[sampled === 0 ? "early" : "late"] : null;
      if (visible) {
        assert(selected);
        assert.equal(frame.sends.length, 1);
        assert.equal(frame.runs, 1);
        assert.equal(frame.ms, frame.last - frame.first);
        assert(
          frame.first - doc.t < 1000 &&
            frame.ms >= 3000 &&
            frame.clear - doc.t <= 5000,
        );
        assert.equal(
          bill.total,
          doc[mode === "packet" ? "armed" : "common"][bill.sku].total,
        );
        counts[target ? 1 : 2]++;
      } else {
        assert.deepEqual(frame.sends, []);
        if (target) counts[3]++;
        if (selected) assert.equal(doc.common[bill.sku].status, "fare_changed");
      }
      products.push({
        id,
        cells: [
          target ? "대상" : "—",
          verdict,
          visible ? format(bill.total) : "—",
        ],
        total: format(bill.total),
        normal: check ? [doc.t - check.start, doc.t - check.end] : [],
        timing: visible
          ? [frame.first - doc.t, frame.ms, frame.clear - doc.t]
          : selected
            ? [doc.change_ms - doc.t]
            : [],
      });
    }
    assert.equal(counts[1] + counts[3], 4);
    out[mode] = { counts, products };
  }
  return out;
}
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (req) => requests.push(req.url()));
    page.setDefaultTimeout(4500);
    await page.goto(uri);
    const id = (k) => page.locator("#" + k);
    assert.equal(await id("A").getAttribute("aria-selected"), "true");
    assert.equal(
      await id("methods-packet").getAttribute("aria-pressed"),
      "true",
    );
    await id("A").focus();
    for (const [key, tab] of [
      ["ArrowRight", "B"],
      ["End", "fare"],
      ["ArrowRight", "A"],
      ["ArrowLeft", "fare"],
      ["Home", "A"],
    ]) {
      await page.keyboard.press(key);
      assert.equal(await page.evaluate(() => document.activeElement.id), tab);
      assert.equal(await id(tab).getAttribute("aria-selected"), "true");
    }
    for (const doc of docs) {
      await id(doc.case).click();
      assert.equal(
        await id("experiment").getAttribute("aria-labelledby"),
        doc.case,
      );
      assert.equal(await id("retry").isVisible(), doc.case === "fare");
      const methods = expected(doc);
      for (const mode of modes) {
        await id("methods-" + mode).click();
        const { counts, products } = methods[mode];
        assert.equal(
          await id("methods-" + mode).getAttribute("aria-pressed"),
          "true",
        );
        const row = await id("methods-" + mode)
          .locator("../..")
          .locator("td")
          .allTextContents();
        assert.deepEqual(row.map(Number), counts);
        assert.equal(
          await id("score").textContent(),
          "4건 중 " + counts[1] + "건 적중 · 조건 외 " + counts[2] + "건",
        );
        const actual = await page.evaluate(() => {
          const el = (k) => document.getElementById(k);
          return [...el("products").tBodies[0].rows].map((row) => {
            const btn = row.querySelector("button");
            btn.click();
            return {
              id: btn.textContent,
              cells: [...row.querySelectorAll("td")].map(
                (td) => td.textContent,
              ),
              which: el("which").textContent,
              history: el("history").textContent,
              timing: el("timing").textContent,
              visible: !el("scale").hidden,
              pressed: btn.getAttribute("aria-pressed"),
            };
          });
        });
        assert.equal(actual.length, 8);
        for (const [i, p] of products.entries()) {
          const found = actual[i];
          assert.equal(found.id, p.id);
          assert.equal(found.pressed, "true");
          assert.deepEqual(found.cells, p.cells);
          assert.equal(found.visible, p.timing.length === 3);
          assert(found.which.includes(p.total));
          assert(found.which.includes("WX-" + p.id));
          for (const stamp of p.normal)
            assert(found.history.includes(String(stamp)));
          for (const stamp of p.timing)
            assert(found.timing.includes(stamp + "ms"));
          if (found.visible) assert(found.timing.includes(p.total));
        }
      }
      await id("products-101").click();
      for (const width of [
        320, 360, 390, 425, 530, 531, 640, 780, 890, 891, 1010, 1160, 1390,
      ]) {
        await page.setViewportSize({ width, height: 1050 });
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
        if (process.env.RENEW_DISPLAY && [390, 1160].includes(width))
          await page.screenshot({
            path: process.env.RENEW_DISPLAY + doc.case + "-" + width + ".png",
            fullPage: true,
          });
      }
    }
    const follow = await id("follow").innerText();
    assert.equal(retry.frames.hold.first, null);
    assert(follow.includes(format(retry.retry.oracle.total)));
    assert(follow.includes((retry.retry.at - retry.t) / 1000 + "초"));
    assert(follow.includes(retry.frames.quick.first - retry.retry.at + "ms"));
    assert(follow.includes(retry.frames.quick.ms + "ms"));
    const calendar = local("renew-calendar.ko.html");
    assert(fs.existsSync(require("node:url").fileURLToPath(calendar)));
    assert.deepEqual(
      await page.locator("a").evaluateAll((links) => links.map((a) => a.href)),
      [calendar, calendar],
    );
    await page.goto(uri + "#B");
    await page.waitForFunction(
      () =>
        document.querySelector("#B").getAttribute("aria-selected") === "true",
    );
    assert(await id("retry").isHidden());
    await page.goto(uri + "#fare");
    await id("retry").waitFor({ state: "visible" });
    assert.equal(await id("fare").getAttribute("aria-selected"), "true");
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [uri]);
    console.log(
      "PASS 3 trials, 15 policy scores and 120 measured screen outcomes, 13 widths, keyboard, separate retry, local HTML only",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
