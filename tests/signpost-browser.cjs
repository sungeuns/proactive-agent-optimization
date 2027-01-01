"use strict";

const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const file = require("node:url").pathToFileURL(
  path.resolve(__dirname, "../docs/signpost.ko.html"),
).href;

async function check(browser, width) {
  const p = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 925 },
  });
  p.setDefaultTimeout(5000);
  const problems = [];
  p.on("pageerror", (e) => problems.push(e.message));
  p.on("console", (m) => {
    if (m.type() === "error") problems.push(m.text());
  });
  p.on("request", (r) => {
    if (r.url() !== file) problems.push(r.url());
  });
  const shown = (id) => p.textContent("#" + id);
  const layout = async () =>
    assert(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      String(width),
    );
  const shot = async (id) => {
    if (process.env.SIGNPOST_SHOTS && [390, 1280].includes(width))
      await p.locator("#" + id).screenshot({
        path: path.join(process.env.SIGNPOST_SHOTS, id + "-" + width + ".png"),
      });
  };
  const save = async () => {
    const event = p.waitForEvent("download");
    await p.click("#export");
    const download = await event;
    assert.equal(download.suggestedFilename(), "signpost-summary.json");
    const data = JSON.parse(fs.readFileSync(await download.path(), "utf8"));
    await download.delete();
    return data;
  };
  await p.goto(file);
  await layout();
  assert.equal(await shown("first"), "512건");
  assert.equal(await shown("second"), "494건");
  assert.equal(await shown("firstRate"), "1,300건 중 39.4%");
  assert.match(await shown("lift"), /68건/);
  assert.equal(await shown("ratio"), "13.32배");
  assert.equal(await shown("sieve"), "6,381회");
  assert.equal(await shown("rank"), "8,204회");
  assert.match(await shown("fallback"), /4,774회.*19,162회/);
  await shot("reach");
  await shot("cost");
  const tryChoice = (id, value) => p.selectOption("#try" + id, value);
  assert.equal(await shown("tryPrice"), "80,001원");
  assert.equal(await shown("tryReads"), "추가 조회 1회");
  assert.match(await shown("visits"), /30분2건0.40%/);
  assert.match(await shown("visits"), /48시간133건26.34%/);
  await shot("timing");
  await shot("replay");
  await tryChoice("Page", "store");
  await tryChoice("Mode", "doc");
  assert.equal(await shown("tryReads"), "추가 조회 2회");
  await tryChoice("State", "changed");
  assert.equal(await shown("tryPrice"), "69,000원");
  await tryChoice("Mode", "wrong");
  assert.equal(await shown("tryPrice"), "조회 중단");
  assert.equal(await shown("tryReads"), "추가 조회 1회");
  await tryChoice("Mode", "inline");
  for (const state of ["empty", "outside", "stale", "stop"]) {
    await tryChoice("State", state);
    assert.equal(await shown("tryPrice"), "조회 중단");
  }
  await tryChoice("State", "ok");
  for (const mode of ["body", "duplicate"]) {
    await tryChoice("Page", mode);
    assert.equal(await shown("tryReads"), "추가 조회 0회");
    assert.equal(await shown("tryPrice"), "조회 중단");
  }
  await p.locator("#replay summary").click();
  await layout();
  await tryChoice("Page", "item");
  await p.locator("#replay summary").click();
  const initial = await save();
  assert.deepEqual(initial.potential, {
    buyers: 1206,
    pairs: 3306,
    first: 512,
    second: 494,
  });
  assert.deepEqual(initial.requests, {
    poll: 85013,
    rank: 8204,
    sieve: 6381,
    discovery: 1206,
    verification: 0,
  });
  await p.click("#item");
  assert.equal(await shown("first"), "444건");
  assert.equal(await shown("second"), "426건");
  assert.equal(await shown("sieve"), "5,591회");
  await p.uncheck("#shared");
  assert.equal(await shown("first"), "271건");
  assert.match(await shown("reuseNote"), /245건/);
  await p.click("#category");
  assert.equal(await shown("first"), "331건");
  await p.check("#shared");
  assert.equal(await shown("first"), "450건");
  assert.equal(await shown("second"), "432건");
  await p.click("#store");
  await p.selectOption("#calls", "3");
  assert.equal(await shown("ratio"), "7.23배");
  assert.match(await shown("gate"), /3,502회 초과/);
  await p.selectOption("#calls", "1");
  await p.selectOption("#learn", "known");
  assert.match(await shown("competitor"), /797회 많습니다/);
  await p.selectOption("#profile", "inline");
  assert.equal(await shown("sieve"), "5,175회");
  await p.selectOption("#verification", "each");
  assert.equal(await shown("sieve"), "8,481회");
  await p.click("#reset");
  const range = p.locator("#day");
  await range.press("ArrowLeft");
  await range.press("ArrowLeft");
  assert.equal(await shown("dayText"), "8일");
  assert.equal(await shown("first"), "915건");
  assert.equal(await shown("second"), "885건");
  await range.press("Home");
  assert.equal(await shown("sieve"), "19,162회");
  assert.equal(await shown("first"), "1,300건");
  assert.equal(await shown("second"), "1,251건");
  await p.selectOption("#calls", "3");
  assert.equal(await shown("ratio"), "10.16배");
  await p.selectOption("#verification", "each");
  assert.equal(await shown("ratio"), "8.07배");
  await range.press("End");
  await p.selectOption("#period", "2020-Jan");
  assert.equal(await shown("first"), "28건");
  assert.equal(await shown("second"), "27건");
  await layout();
  await p.click("#reset");
  assert.deepEqual(await save(), initial);
  await layout();
  assert.deepEqual(problems, []);
  await p.close();
}
(async () => {
  const b = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 1280].map((width) => check(b, width)));
    console.log(
      b.version(),
      "four widths: discovery scopes, shared profile, dates, fees, offline export, no network",
    );
  } finally {
    await b.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
