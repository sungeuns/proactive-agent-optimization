"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const uri = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-origin.ko.html"),
).href;
(async () => {
  const b = await chromium.launch();
  try {
    const errors = [];
    const p = await b.newPage({ offline: true, locale: "ko-KR" });
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (q) => {
      if (q.url() !== uri && !q.url().startsWith("blob:")) errors.push(q.url());
    });
    p.setDefaultTimeout(4500);
    await p.goto(uri);
    const id = (k) => p.locator("#" + k);
    for (const n of [320, 360, 390, 425, 575, 720, 760, 761, 860, 1010, 1390]) {
      await p.setViewportSize({ width: n, height: 1010 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        n,
      );
      if (process.env.ORIGIN_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.ORIGIN_SCREEN + n + ".png" });
    }
    for (const k of ["number", "resume", "start", "end", "silent"]) {
      await id("case").selectOption(k);
      const same = await id("pair").innerText();
      for (const choice of ["old", "new"]) {
        await id(choice).click();
        assert.equal(await id("pair").innerText(), same);
        assert.equal(
          await p.locator("#decisions .good").nth(0).isVisible(),
          true,
        );
        assert.equal(
          await p.locator("#decisions .result").nth(2).innerText(),
          choice === "new" ? "정상 카드" : "건너뜀",
        );
        assert.equal(
          await p.locator("#decisions .result").nth(3).innerText(),
          choice === "new" ? "누락" : "중복 카드",
        );
      }
    }
    for (const [i, n] of [0, 1, 5, 10, 20, 50, 100].entries()) {
      await id("exceptions").fill(String(i));
      assert.equal(await id("answers").innerText(), n + "회");
      assert.equal(
        await id("misses").innerText(),
        (100 * n).toLocaleString("ko-KR") + "건",
      );
    }
    const csv = await id("csv").inputValue();
    assert.deepEqual(
      await p.evaluate(() => audit(id("csv").value)),
      await p.evaluate(() => data.audit),
    );
    for (const invalid of [
      csv + csv.split("\n")[1],
      csv.replace("shop1", "shop2"),
      csv.replace("05-02", "02-30"),
      csv.replace("Spring", "<img>"),
      csv.replace("Spring", "=cmd"),
      csv.replace("09:00:00", "24:00:00"),
      csv.replace("+09:00", "-00:00"),
      csv.replace("shop1,1,3", "shop1,1,9007199254740992"),
      "",
    ]) {
      await id("csv").fill(invalid);
      assert.match(await id("audit").innerText(), /판정 보류/);
    }
    await id("reset").click();
    assert.equal(await id("csv").inputValue(), csv);
    for (const [k, name] of [
      ["guide", "START.ko.md"],
      ["csvfile", "calendar.csv"],
      ["zip", "OfferWatch-Origin.zip"],
    ]) {
      const [file] = await Promise.all([
        p.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(file.suggestedFilename(), name);
      const zip = fs.existsSync(path.join(root, name))
        ? path.join(root, name)
        : path.join(root, "artifacts", name);
      const expected =
        k === "csvfile"
          ? Buffer.from(csv)
          : fs.readFileSync(
              k === "guide" ? path.join(root, "pilot/catch-origin.ko.md") : zip,
            );
      assert.deepEqual(fs.readFileSync(await file.path()), expected);
    }
    assert.deepEqual(errors, []);
    console.log(
      "11 widths, 10 matched cases, 7 volumes, 9 invalid schedules, 3 offline downloads",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
