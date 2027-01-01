"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const first = require("../results/measured/switch.json"),
  second = require("../results/measured/switch-inline.json");
const url = pathToFileURL(path.resolve(__dirname, "../docs/switch.ko.html")).href;
function counts(shop, inline, key) {
  const items = inline
    ? ["full", "terms"].map((mode) =>
        second.stores[shop].cases.find((c) => c.name === key && c.mode === mode),
      )
    : [first.stores[shop].cases[key]];
  return items.flatMap((c) =>
    (inline
      ? ["last", "signal", "html", "json"]
      : ["now", "mid", "last", "once", "html", "json", "recover"]
    ).map((id) => {
      const item = c.screens.find((s) => s.key === id),
        r = item.screen.runs[0];
      return [
        item.check?.asked - c.at || null,
        r?.[2] ?? null,
        r?.[3] ?? null,
        r ? r[3] - r[2] : null,
      ];
    }),
  );
}
async function test(browser, width) {
  const p = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 980 },
  });
  p.setDefaultTimeout(5000);
  const requests = [],
    errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("request", (r) => requests.push(r.url()));
  const fits = async () =>
    assert(
      await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      "overflow " + width,
    );
  const shot = async (mode) => {
    if (process.argv.includes("--preview") && [390, 1240].includes(width))
      await p.screenshot({
        path: path.resolve(
          __dirname,
          "../artifacts/OfferWatch-switch-" + mode + "-" + width + ".png",
        ),
        fullPage: true,
      });
  };
  try {
    await p.goto(url);
    assert.deepEqual(errors, []);
    for (const mode of ["trial", "inline"]) {
      const inline = mode === "inline";
      if (inline) await p.click('[data-mode="inline"]');
      await p.waitForSelector('[data-mode="' + mode + '"][aria-pressed="true"]');
      await fits();
      await shot(mode);
      const keys = await p.locator("#event option").evaluateAll((xs) => xs.map((x) => x.value));
      const check = async () => {
        const i = +(await p.inputValue("#shop")),
          key = await p.inputValue("#event");
        const expected = counts(i, inline, key);
        const lines = await p.locator("#detail tr").evaluateAll((xs) =>
          xs.slice(1).map((r) =>
            Array.from(r.cells)
              .slice(1)
              .map((c) => parseInt(c.textContent.replaceAll(",", "")) || null),
          ),
        );
        assert.deepEqual(
          lines,
          expected.map((r) => r.slice(0, 3)),
        );
        const show = await p
          .locator("#runs .right")
          .evaluateAll((xs) => xs.map((n) => parseInt(n.textContent.replaceAll(",", "")) || null));
        assert.deepEqual(
          show,
          expected.map((r) => r[3]),
        );
      };
      await check();
      if (width === 1240) {
        for (const shop of [0, 1]) {
          await p.selectOption("#shop", String(shop));
          for (const key of keys) {
            await p.selectOption("#event", key);
            await check();
          }
        }
      }
      const data = inline ? second : first;
      for (const cut of [1, 200, 500, 1000]) {
        await p.selectOption("#cut", String(cut));
        const scores = await p.locator(".score b").allTextContents();
        const expected = (inline ? ["full", "terms"] : [null]).flatMap((m) => {
          const scenes = data.stores.flatMap((s) =>
            Object.values(s.cases).filter(
              (c) => (!m || c.mode === m) && +(inline ? c.final[2] : c.fresh.final)[2] <= 10000,
            ),
          );
          return (
            inline
              ? ["last", "signal", "html", "json"]
              : ["now", "mid", "last", "once", "html", "json", "recover"]
          ).map(
            (id) =>
              scenes.filter((c) => {
                const r = c.screens.find((s) => s.key === id).screen.runs[0];
                return r && r[3] - r[2] >= cut;
              }).length +
              " / " +
              scenes.length,
          );
        });
        assert.deepEqual(scores, expected);
      }
      await p.selectOption("#shop", "0");
      await p.selectOption("#cut", "200");
      await p.selectOption("#event", "move");
      await p.click("#play");
      await p.waitForFunction(() => +document.getElementById("scrub").value < 1200);
      await p.click("#play");
      await p.locator("#scrub").focus();
      await p.keyboard.press("End");
      await check();
      await fits();
      await p.locator("#replay summary").click();
      await fits();
      await p.locator("#replay summary").click();
    }
    await p.click('[data-mode="merchant"]');
    await p.waitForSelector("#merchant");
    await shot("desk");
    await require("./switch-desk.cjs").check(p, assert);
    await p.goto(url + "#inline");
    await p.waitForSelector('[data-mode="inline"][aria-pressed="true"]');
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
    console.log("Switch offline", width, "OK");
  } finally {
    await p.close();
  }
}
(async () => {
  const b = await chromium.launch();
  try {
    for (const w of [320, 390, 768, 1240]) await test(b, w);
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
