"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const file = pathToFileURL(
  path.resolve(__dirname, "../docs/doorway.ko.html"),
).href;
async function check(b, width) {
  const page = await b.newPage({
    viewport: { width, height: 920 },
    offline: true,
    serviceWorkers: "block",
  });
  const failures = [];
  page.on("request", (r) => {
    if (r.url() !== file) failures.push(r.url());
  });
  page.on("pageerror", (e) => failures.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") failures.push(m.text());
  });
  page.setDefaultTimeout(5000);
  const text = (id) => page.textContent("#" + id);
  const choose = (id, value) => page.selectOption("#" + id, value);
  const fit = async () =>
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      String(width),
    );
  const shot = async (id) => {
    if (process.env.DOORWAY_SHOTS && [390, 1280].includes(width))
      await page
        .locator("#" + id)
        .screenshot({
          path: path.join(process.env.DOORWAY_SHOTS, id + "-" + width + ".png"),
        });
  };
  await page.goto(file);
  await fit();
  assert.equal(await text("mainValue"), "24건");
  assert.equal(await text("denom"), "/ 24건");
  assert.match(
    await text("bars"),
    /일반 HTML 단가2건기본 JSON-LD2건재방문 때 발견2건설명 문서 먼저0건/,
  );
  await shot("lab");
  await page.locator("#final").press("Enter");
  assert.match(
    await text("bars"),
    /일반 HTML 단가4건기본 JSON-LD4건재방문 때 발견24건설명 문서 먼저24건/,
  );
  await page.check("#outside");
  assert.match(await text("bars"), /기존 Store API28건/);
  assert.match(await text("nativeNote"), /4건 더/);
  await page.click("#early");
  assert.match(await text("bars"), /재방문 때 발견4건/);
  assert.match(await text("fact"), /DP12/);
  await shot("walk");
  await choose("shop", "1");
  await choose("position", "0");
  assert.match(await text("steps"), /90,000원/);
  for (const k of ["out", "fee", "revoked"]) {
    await choose("event", k);
    assert.equal((await text("steps")).match(/없음/g).length, 6);
    if (k === "fee") assert.match(await text("steps"), /104,999원/);
  }
  await choose("event", "omitted/9");
  assert.equal((await text("steps")).match(/없음/g).length, 5);
  await choose("event", "sale");
  assert.match(await text("table"), /4,528건/);
  await choose("campaign", "immediate");
  assert.match(await text("table"), /1,001건/);
  await choose("rate", "10");
  assert.match(await text("scope"), /107건/);
  await choose("dataset", "cosmetics");
  assert.match(await text("table"), /917건/);
  await choose("group", "larger");
  assert.match(await text("scope"), /169건/);
  await choose("quota", "two_open");
  assert.match(await text("table"), /147건/);
  assert.match(await text("quotaTable"), /1,178건/);
  await shot("budget");
  await choose("band", "larger");
  await choose("rule", "busy8");
  assert.match(await text("quotaTable"), /71건/);
  await choose("month", "later");
  assert.match(await text("quotaTable"), /배송료 제한4건9건178회/);
  await page.locator("#budget summary").click();
  await fit();
  assert.deepEqual(failures, []);
  await page.close();
}
(async () => {
  const b = await chromium.launch();
  try {
    await Promise.all([320, 390, 760, 920, 1280].map((w) => check(b, w)));
    console.log(
      b.version(),
      "five widths, controls, timings, charges and grouped replays verified offline",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
