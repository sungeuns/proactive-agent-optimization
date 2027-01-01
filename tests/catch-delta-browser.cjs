"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const uri = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-delta.ko.html"),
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
      if (process.env.DELTA_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.DELTA_SCREEN + n + ".png" });
    }

    assert.equal(await id("ratio").innerText(), "12.66배 차이");
    assert.match(await id("threshold").innerText(), /10배는 43회부터/);
    await id("size").selectOption("1000");
    assert.equal(await id("ratio").innerText(), "120.32배 차이");
    await id("join").check();
    assert.equal(await id("ratio").innerText(), "1.98배 차이");
    assert.match(
      await id("threshold").innerText(),
      /10배는 10회부터, 100배는 587회부터/,
    );
    const n = await p.evaluate(() => {
      let count = 0;
      for (const t of lab.scale) {
        id("size").value = t.n;
        choices();
        id("changed").value = t.changes;
        id("shared").checked = t.shared;
        for (const v of ["direct", "preflight", "gzip"])
          for (const join of [true, false]) {
            id("kind").value = v;
            id("join").checked = join;
            render();
            const col = v === "gzip" ? "gzip" : "wire";
            const a =
              (v === "direct" ? t.direct_full : t.full)[col] +
              (join ? t.join[col] : 0);
            const b =
              (v === "direct" ? t.direct : t.adaptive)[col] +
              (join ? t.join[col] : 0);
            for (const [k, w] of [
              ["full", a],
              ["current", b],
            ]) {
              if (Number(id(k).textContent.replace(/\D/g, "")) !== w)
                throw Error(k);
            }
            if (a < b && !id("ratio").textContent.includes("더 작음"))
              throw Error("recovery");
            count++;
          }
      }
      return count;
    });
    assert.equal(n, 108);
    for (const k of await p.evaluate(() => Object.keys(lab.screens))) {
      await id("case").selectOption(k);
      const correct = await id("delta").innerText();
      if (k === "late") assert.equal(correct, "누락");
      else if (["offline", "final", "evicted", "torn", "scheduled"].includes(k))
        assert.match(correct, /3\.\d{3}초 표시/);
      else assert.equal(correct, "정상 보류");
      assert.ok((await id("context").innerText()).length > 10);
    }
    for (const [k, name] of [
      ["guide", "START.ko.md"],
      ["zip", "OfferWatch-Delta.zip"],
    ]) {
      const [file] = await Promise.all([
        p.waitForEvent("download"),
        id(k).click(),
      ]);
      assert.equal(file.suggestedFilename(), name);
      const zip = fs.existsSync(path.join(root, name))
        ? path.join(root, name)
        : path.join(root, "artifacts", name);
      assert.deepEqual(
        fs.readFileSync(await file.path()),
        fs.readFileSync(
          k === "guide" ? path.join(root, "pilot/catch-delta.ko.md") : zip,
        ),
      );
    }
    assert.deepEqual(errors, []);
    console.log(
      "11 widths, 108 payload comparisons, 12 scenes, 2 verified offline files",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
