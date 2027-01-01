"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs");
const file = require("node:url").pathToFileURL(
  path.resolve(__dirname, "../docs/rebound.ko.html"),
).href;
async function verify(b, width) {
  const p = await b.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 900 },
  });
  p.setDefaultTimeout(5500);
  const issues = [];
  p.on("pageerror", (e) => issues.push(e.message));
  p.on("console", (m) => {
    if (m.type() === "error") issues.push(m.text());
  });
  p.on("request", (r) => {
    if (r.url() !== file) issues.push(r.url());
  });
  const text = (id) => p.textContent("#" + id);
  const all = (id) => p.locator(id).allTextContents();
  const layout = async () =>
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const download = async () => {
    const wait = p.waitForEvent("download");
    await p.click("#download");
    const d = await wait;
    const saved = JSON.parse(fs.readFileSync(await d.path(), "utf8"));
    await d.delete();
    return saved;
  };
  await p.goto(file);
  assert.match(await text("headline"), /12회차.*9,972/);
  assert.equal(await p.locator("#prices li.down").count(), 1);
  assert.deepEqual(await all("#rules strong"), [
    "예산 내 수신 없음",
    "12회차에 확인",
    "12회차에 확인",
    "12회차에 확인",
  ]);
  assert.match(await text("missed"), /75건.*57건.*18건/);
  assert.deepEqual(
    await all("#real b"),
    [29, 32, 57, 57, 57].map((x) => x + " / 57"),
  );
  await layout();
  if (process.env.REBOUND_SHOTS && [390, 1280].includes(width)) {
    await p
      .locator("#experiment")
      .screenshot({ path: path.join(process.env.REBOUND_SHOTS, "test-" + width + ".png") });
  }
  const first = await download();
  const initial = await text("seller");
  assert.match(initial, /일반 5건 → 할인 구독 2건.*7회차, 12회차/);
  assert.match(await text("device"), /할인 공지.*12회차에 9,972원/);
  await p.selectOption("#reference", "9950");
  assert.equal(await text("seller"), initial);
  assert.match(await text("device"), /일반 공지.*12회차에 9,972원/);
  await p.selectOption("#reference", "unknown");
  assert.match(await text("device"), /확인할 수 없어/);
  await p.selectOption("#program", "five");
  assert.match(await text("seller"), /할인 구독 0건/);
  await p.fill("#anchors", "잘못된 값");
  assert.equal(await text("device"), "");
  assert(!(await text("seller")).includes("잘못된 값"));
  await p.fill("#anchors", "-,-");
  assert.match(await text("seller"), /할인 구독 5건/);
  await p.fill("#anchors", "11000, -, 10000");
  assert.match(await text("device"), /할인 공지/);
  assert.deepEqual(await download(), first);
  await p.click("#reset");
  assert.equal(await text("seller"), initial);
  assert.deepEqual(Object.keys(first), ["rounds", "maxConsecutiveGap", "emitRounds"]);
  assert.equal(first.maxConsecutiveGap, 2);
  assert(first.emitRounds.includes(12));
  await p.fill("#budget", "999999999999");
  assert.equal(await text("seller"), initial);
  assert.match(await text("device"), /일반 공지/);
  await p.selectOption("#gap", "0");
  await p.selectOption("#start", "1");
  assert.match(await text("headline"), /1회차.*10,033/);
  assert.deepEqual(await download(), first);
  await p.fill("#budget", "10000");
  await p.selectOption("#example", "higher");
  assert.match(await text("headline"), /4회차.*10,000/);
  await p.selectOption("#example", "double");
  assert.deepEqual(await all("#rules strong"), [
    "예산 내 수신 없음",
    "예산 내 수신 없음",
    "4회차에 확인",
    "4회차에 확인",
  ]);
  await p.selectOption("#span", "1");
  assert.match(await text("outnote"), /넘었습니다/);
  await p.selectOption("#example", "once");
  assert.match(await text("headline"), /기회가 없습니다/);
  await p.selectOption("#example", "local");
  await p.fill("#series", "10001,10000,-,10000");
  assert.match(await text("headline"), /4회차/);
  await p.fill("#series", "10000,10000,비밀문자");
  assert(await p.isHidden("#live"));
  assert(await p.isDisabled("#download"));
  assert(!(await text("error")).includes("비밀"));
  await p.fill("#series", "-,-,0");
  await p.fill("#budget", "0");
  assert.match(await text("headline"), /3회차.*0원/);
  await p.fill("#series", "999999999999,0,1,2,3,4,5,6,7,8,9,10");
  await layout();
  await p.fill("#budget", "1.5");
  assert(await p.isHidden("#live"));
  await p.click("#reset");
  assert.deepEqual(await download(), first);
  await p.selectOption("#stop", "B1");
  assert.match(await text("missed"), /12건.*12건.*0건/);
  assert.deepEqual(
    await all("#real b"),
    [0, 0, 12, 12, 12].map((x) => x + " / 12"),
  );
  assert.match(await text("fast"), /12건 중 12건/);
  assert.deepEqual((await all("#replay b")).slice(0, 2), ["100 / 1,251", "1,251 / 1,251"]);
  await p.selectOption("#loss", "10");
  assert.deepEqual((await all("#replay b")).slice(0, 2), ["1,179 / 1,300", "1,283.6 / 1,300"]);
  await p.selectOption("#period", "ten");
  await p.selectOption("#loss", "first");
  assert.deepEqual((await all("#replay b")).slice(0, 2), ["85 / 959", "959 / 959"]);
  assert(await p.isHidden("#more"));
  assert.deepEqual(await all("#costs b"), ["66,888회", "55,111회", "34,638회", "33,013회"]);
  await p.selectOption("#setup", "items");
  assert.match(await text("cutoff"), /6,747회.*한도 이내/);
  await p.selectOption("#setup", "days");
  assert.match(await text("cutoff"), /56,015회.*넘었습니다/);
  assert.equal((await all("#costs b"))[2], "90,653회");
  await p.selectOption("#setup", "manual");
  await p.fill("#more", "25838");
  assert.match(await text("cutoff"), /한도 이내/);
  await p.fill("#more", "25839");
  assert.match(await text("cutoff"), /넘었습니다/);
  await p.fill("#more", "-5");
  assert.equal(await text("costs"), "");
  await p.fill("#more", "999999999");
  await layout();
  await p.selectOption("#setup", "ready");
  if (process.env.REBOUND_SHOTS && [390, 1280].includes(width)) {
    for (const id of ["discount", "cost"])
      await p
        .locator("#" + id)
        .screenshot({ path: path.join(process.env.REBOUND_SHOTS, id + "-" + width + ".png") });
  }
  await layout();
  assert.deepEqual(issues, []);
  await p.close();
}
(async () => {
  const b = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 1280].map((w) => verify(b, w)));
    console.log(
      b.version(),
      "four sizes, outage controls, public-only downloads, price and restart evidence verified",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
