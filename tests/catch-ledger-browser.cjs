"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const uri = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-ledger.ko.html"),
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
    for (const n of [320, 360, 390, 425, 575, 720, 780, 781, 860, 1010, 1390]) {
      await p.setViewportSize({ width: n, height: 1010 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        n,
      );
      if (process.env.LEDGER_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.LEDGER_SCREEN + n + ".png" });
    }

    const download = async (k, name) => {
      const [d] = await Promise.all([
        p.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(d.suggestedFilename(), name);
      return fs.readFileSync(await d.path());
    };
    const sample = await download("csv", "example.csv");
    assert.equal(
      sample.toString(),
      require("../tools/offerwatch_catch_ledger.cjs").sample(),
    );
    assert.equal(await id("gain").innerText(), "-0.25 ~ +1.75건");
    assert.equal(
      (await download("review", "check-first.csv"))
        .toString()
        .trim()
        .split("\n").length,
      3,
    );
    await p.getByRole("button", { name: "2행 기존 행사", exact: true }).click();
    await p.getByRole("button", { name: "3행 새 기획", exact: true }).click();
    assert.equal(await id("gain").innerText(), "-0.25건");
    const changed = await download("save", "verified.csv");
    await id("undo").click();
    assert.equal(await id("needed").innerText(), "1건");
    await id("label").selectOption("total");
    assert.equal(await id("gain").innerText(), "-1건");
    const pick = (buffer) =>
      id("file").setInputFiles({
        name: "input.csv",
        mimeType: "text/csv",
        buffer,
      });
    await pick(changed);
    await p.waitForFunction(
      () => document.getElementById("gain").innerText === "-0.25건",
    );
    const details = await download("report", "offerwatch-summary.json");
    assert.ok(!details.toString().includes("winter"));
    assert.equal(JSON.parse(details).source, "private");
    await pick(Buffer.from(sample.toString().replace("first", "=PRIVATE")));
    await id("alert").waitFor({ state: "visible" });
    assert.ok(!(await p.locator("body").innerText()).includes("PRIVATE"));
    assert.equal(await id("result").isVisible(), false);
    await id("publicPanel").click();
    assert.equal(await id("half").innerText(), "172건");
    assert.equal(await id("needed").innerText(), "1,120건");
    assert.equal(await id("review").isVisible(), false);
    await id("multiple").selectOption("100");
    assert.match(await id("insight").innerText(), /도달할 수 없/);
    await id("multiple").selectOption("10");
    assert.match(await id("limitNote").innerText(), /1\.075건/);
    await id("label").selectOption("id");
    assert.equal(await id("gain").innerText(), "-4,972.107건");
    for (const width of [320, 390, 780, 1000, 1280]) {
      await p.setViewportSize({ width, height: 1050 });
      const w = await p.evaluate(() => document.documentElement.scrollWidth);
      assert.equal(w, width);
    }
    const metric = await p.evaluate(() => {
      let count = 0;
      for (const scope of ["all", "day", "gap", "base", "repeat"])
        for (const limit of [1, 5, 25])
          for (const lab of ["id", "joint", "drop", "disputed", "unknown"]) {
            id("scope").value = scope;
            id("limit").value = limit;
            id("label").value = lab;
            id("multiple").value = "1";
            render();
            const res = verdict.out;
            if (
              Math.abs(res.max - res.min - res.uncertain) > 1e-6 ||
              !id("insight").textContent ||
              !id("gain").textContent
            )
              throw Error("Bad estimate");
            count++;
          }
      return count;
    });
    assert.equal(metric, 75);
    const name = "OfferWatch-CampaignReview.zip";
    assert.deepEqual(
      await download("kit", name),
      fs.readFileSync(
        fs.existsSync(path.join(root, name))
          ? path.join(root, name)
          : path.join(root, "artifacts", name),
      ),
    );
    await id("example").click();
    assert.equal(await id("needed").innerText(), "2건");
    assert.deepEqual(errors, []);
    console.log(
      "Offline merchant review, 11 widths, 75 scenarios, five verified downloads, privacy and invalid inputs",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
