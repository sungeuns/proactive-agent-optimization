"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const uri = require("node:url").pathToFileURL(
  path.join(root, "docs/catch-beacon.ko.html"),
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
      if (process.env.BEACON_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.BEACON_SCREEN + n + ".png" });
    }

    const artifact = "OfferWatch-FreshCheck.zip";
    const kit = fs.existsSync(path.join(root, artifact))
      ? path.join(root, artifact)
      : path.join(root, "artifacts", artifact);
    const read = (k) =>
      JSON.parse(
        fs.readFileSync(
          path.join(root, "results/measured/catch-beacon" + k + ".json"),
          "utf8",
        ),
      );
    const cases = read("").data;
    assert.match(await id("metric").innerText(), /68건 중 8건 → 68건/);
    await p.locator("#detail summary").click();
    for (const intent of ["campaign", "saving"]) {
      await id("intent").selectOption(intent);
      for (const scene of [
        "current",
        "late",
        "two",
        "five",
        "shared",
        "offline",
      ]) {
        await id("scene").selectOption(scene);
        const vals = await p.locator("#bars strong").allTextContents();
        const counts = await p.locator("#counts tr").evaluateAll((rows) =>
          rows.map((row) =>
            Array.from(row.cells)
              .slice(1)
              .map((c) => Number(c.textContent)),
          ),
        );
        for (const [i, m] of ["cached", "retry", "head", "origin"].entries()) {
          const total = (k) =>
            cases[scene][m][intent].reduce((a, b) => a + b[k], 0);
          assert.equal(
            vals[i],
            total("hits") + "/" + (total("hits") + total("miss")),
          );
          assert.deepEqual(
            counts[i],
            ["miss", "extra", "offer", "head", "cart"].map(total),
          );
        }
      }
      const targets = intent === "campaign" ? [1, 6, 13] : [1, 8, 10, 11];
      for (let n = 1; n <= 13; n++) {
        const btn = p.locator("#steps button").nth(n - 1);
        await btn.click();
        assert.equal(await btn.getAttribute("aria-pressed"), "true");
        assert.equal(
          (await btn.getAttribute("class")) === "active",
          targets.includes(n),
        );
        assert.match(
          await id("inspect").innerText(),
          new RegExp("^" + n + "번째"),
        );
        assert.equal(
          (await id("inspect").innerText()).includes("번호 우선 표시 안 함"),
          !targets.includes(n),
        );
      }
    }
    for (const n of [1, 5]) {
      await id("polls").selectOption(String(n));
      const t = read("-woo").summary.traffic[n];
      assert.match(
        await id("cost").innerText(),
        new RegExp(
          t.full_bytes.toLocaleString("en-US") +
            " B .*" +
            t.refresh_bytes.toLocaleString("en-US") +
            " B",
        ),
      );
    }
    await p.locator("#racing summary").click();
    assert.match(await id("race").innerText(), /247건.*199건.*247건/);
    for (const [key, name, origin] of [
      ["zip", artifact, kit],
      ["guide", "START.ko.md", path.join(root, "pilot/catch-beacon.ko.md")],
    ]) {
      const [file] = await Promise.all([
        p.waitForEvent("download"),
        id(key).click(),
      ]);
      assert.equal(file.suggestedFilename(), name);
      assert.deepEqual(
        fs.readFileSync(await file.path()),
        fs.readFileSync(origin),
      );
    }
    assert.deepEqual(errors, []);
    console.log(
      "11 widths, 48 method comparisons, 26 screen choices and two offline downloads checked",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
