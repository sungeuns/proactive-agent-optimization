"use strict";
const { chromium } = require("playwright");
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  path = require("node:path");
const root = path.resolve(__dirname, ".."),
  url = require("node:url").pathToFileURL(
    path.join(root, "docs/catch-bridge.ko.html"),
  ).href;
const name = "OfferWatch-Episode.zip";
const kit = fs.readFileSync(
  fs.existsSync(path.join(root, name))
    ? path.join(root, name)
    : path.join(root, "artifacts", name),
);
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ offline: true, locale: "ko-KR" });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:")) errors.push(r.url());
    });
    p.setDefaultTimeout(5000);
    await p.goto(url);
    const id = (k) => p.locator("#" + k);
    assert.equal(await id("scene").inputValue(), "new-same");
    const pair = await id("quotes").innerText();
    await id("edit").click();
    assert.equal(
      (await id("quotes").innerText()).replaceAll("회차 A", "X"),
      pair.replaceAll(/회차 [AB]/g, "X"),
    );
    await id("renew").click();
    for (const n of [320, 360, 390, 420, 550, 645, 690, 691, 810, 1010, 1360]) {
      await p.setViewportSize({ width: n, height: 1030 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        n,
      );
      if (process.env.EPISODE_SCREEN && [390, 1010].includes(n))
        await p.screenshot({ path: process.env.EPISODE_SCREEN + n + ".png" });
    }
    const count = await p.evaluate(() => {
      let changes = 0;
      const sel = document.querySelector("#scene"),
        fmt = document.querySelector("#kind");
      for (const kind of ["json", "html"]) {
        fmt.value = kind;
        fmt.dispatchEvent(new Event("change"));
        if (!document.querySelector("#summary").textContent.includes("23회"))
          throw Error("cart");
        for (const item of sel.options) {
          sel.value = item.value;
          sel.dispatchEvent(new Event("change"));
          const lines = document.querySelectorAll(
            "#results .line:not(:first-child)",
          );
          const rows = data.cases[item.value].rows;
          for (const [i, m] of [
            "price",
            "start",
            "window",
            "terms",
            "episode",
            "cart",
            "once",
          ].entries()) {
            const r = rows[kind + "-" + m];
            if (
              lines[i].lastChild.textContent !==
              (r.hit
                ? "제때 표시"
                : r.old
                  ? "이전 행사"
                  : r.wanted
                    ? "놓침"
                    : "표시 없음")
            )
              throw Error("result");
            if (lines[i].querySelector(".track").childElementCount !== r.shown)
              throw Error("bar");
            if (lines[i].children[2].textContent !== r.calls + "회")
              throw Error("checkout");
            changes++;
          }
        }
      }
      return changes;
    });
    assert.equal(count, 364);
    async function dl(btn) {
      const waiting = p.waitForEvent("download");
      await id(btn).click();
      return fs.readFileSync(await (await waiting).path());
    }
    assert.deepEqual(await dl("zip"), kit);
    assert.deepEqual(
      await dl("guide"),
      fs.readFileSync(path.join(root, "pilot/catch-bridge.ko.md")),
    );
    assert.equal(JSON.parse(await dl("woo")).offers[0].episode, "E2");
    assert.equal(JSON.parse(await dl("cafe")).offers[0].episode, "E1");
    assert.deepEqual(errors, []);
    console.log(
      "All 364 desktop results, 11 widths and four downloads verified offline",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
