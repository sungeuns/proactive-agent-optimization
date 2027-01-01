"use strict";
const { chromium } = require("playwright"),
  fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const root = path.resolve(__dirname, "..");
const cal = require("../tools/offerwatch_catch_clock.cjs"),
  evidence = require("../results/measured/catch-clock-retail.json");
const arch = "OfferWatch-Priority.zip";
const kit = fs.readFileSync(
  fs.existsSync(path.join(root, arch))
    ? path.join(root, arch)
    : path.join(root, "artifacts", arch),
);
const url = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-clock.ko.html"),
).href;
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ offline: true, locale: "ko-KR" });
    p.setDefaultTimeout(5500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:")) errors.push(r.url());
    });
    await p.goto(url);
    const id = (k) => p.locator("#" + k);
    assert.equal(await id("score").innerText(), "4 / 4건");
    assert.deepEqual(await p.locator("#history strong").allTextContents(), [
      "B",
      "C",
      "D",
      "A",
    ]);
    for (const width of [
      320, 360, 390, 420, 480, 640, 720, 721, 820, 1024, 1380,
    ]) {
      await p.setViewportSize({ width, height: 1000 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      if (process.env.CLOCK_SCREENSHOT && [390, 1024].includes(width))
        await p.screenshot({
          path: process.env.CLOCK_SCREENSHOT + width + ".png",
        });
    }
    const cycles = await p.evaluate(() => {
      const set = (k, v) => {
        const sel = document.getElementById(k);
        if (typeof v === "boolean") sel.checked = v;
        else sel.value = v;
        sel.dispatchEvent(new Event("change"));
      };
      const out = [];
      for (const n of [1, 2, 5, 20])
        for (const lower of [false, true]) {
          set("slots", n);
          set("lower", lower);
          for (const m of OfferClock.modes) {
            set("rule", m);
            out.push([
              n,
              lower,
              m,
              document.getElementById("score").textContent,
              [...document.querySelectorAll("li strong")].map(
                (li) => li.textContent,
              ),
            ]);
          }
        }
      return out;
    });
    for (const [n, lower, m, score, keys] of cycles) {
      const r = cal.run(cal.sample, n, lower);
      assert.equal(score, r.details[m].hits + " / " + r.events + "건");
      assert.deepEqual(
        keys,
        r.visits
          .slice(1)
          .map((v) => v.selected[m].map((r) => r[0]).join(", ") || "선택 없음"),
      );
    }
    let count = 0;
    for (const s of ["base", "repeat"]) {
      await id("series").selectOption(s);
      for (const size of ["0", "5", "20", "50", "100"]) {
        await id("size").selectOption(size);
        for (const [k, value] of Object.entries({
          one: "1",
          five: "5",
          twenty: "20",
          all: "all",
        })) {
          if (size !== "0" && !["1", "5"].includes(value)) continue;
          await id("budget").selectOption(value);
          const a =
            evidence[s].total.arms[size === "0" ? k : size + "x" + value];
          const contents = await p
            .locator("#fieldStats .stat:not(.shead) span")
            .allTextContents();
          assert.deepEqual(
            contents.map((s) => Number(s.replaceAll(",", ""))),
            Object.values(a.details).flatMap((d) => [
              d.hits,
              d.hits - d.same,
              d.old + d.duplicates,
            ]),
          );
          count++;
        }
      }
    }
    await id("reset").click();
    await id("csv").fill(cal.sample.replace(",A,", ",<script>,"));
    await id("apply").click();
    assert.ok(await id("err").innerText());
    assert.equal(await id("score").innerText(), "4 / 4건");
    const file = cal.sample + "2026-05-06,,,,,\n";
    await id("file").setInputFiles({
      name: "shop.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(file),
    });
    await id("next").click();
    assert.equal(await id("range").innerText(), "5–5 / 5일");
    await id("prev").click();
    async function download(btn) {
      const wait = p.waitForEvent("download");
      await id(btn).click();
      return fs.readFileSync(await (await wait).path());
    }
    assert.deepEqual(JSON.parse(await download("export")), cal.run(file, 1));
    assert.equal((await download("save")).toString(), file);
    assert.deepEqual(await download("kit"), kit);
    assert.deepEqual(errors, []);
    console.log(
      "Verified",
      cycles.length,
      "offline watch settings and",
      count,
      "retail comparisons at 11 widths plus local CSV/JSON/ZIP.",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
