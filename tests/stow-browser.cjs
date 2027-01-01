"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs");
const file = require("node:url").pathToFileURL(
  path.resolve(__dirname, "../docs/stow.ko.html"),
).href;
async function check(b, width) {
  const p = await b.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 925 },
  });
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  p.on("request", (r) => {
    if (r.url() !== file) errors.push(r.url());
  });
  const text = (id) => p.textContent("#" + id);
  const layout = async () =>
    assert(
      await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      String(width),
    );
  const save = async () => {
    const event = p.waitForEvent("download");
    await p.click("#save");
    const d = await event,
      value = JSON.parse(fs.readFileSync(await d.path(), "utf8"));
    await d.delete();
    return value;
  };
  const shot = async (id) => {
    if (process.env.STOW_SHOTS && [390, 1280].includes(width))
      await p
        .locator("#" + id)
        .screenshot({ path: path.join(process.env.STOW_SHOTS, id + "-" + width + ".png") });
  };
  await p.goto(file);
  await layout();
  assert.equal(await text("factor"), "30.47배");
  assert.equal(await text("channel"), "11,209회");
  assert.equal(await text("direct"), "341,483회");
  await shot("cost");
  await p.selectOption("#seller", "full");
  assert.equal(await text("channel"), "709,687회");
  assert.equal(await text("factor"), "0.48배");
  await p.selectOption("#seller", "custom");
  await p.fill("#custom", "7694");
  assert.match(await text("cutoff"), /7,694개.*이내/);
  await p.fill("#custom", "7695");
  assert.match(await text("cutoff"), /초과/);
  await p.fill("#custom", "0.5");
  assert.equal(await text("channel"), "");
  await p.click("#frontier");
  assert(await p.isHidden("#custom"));
  assert.equal(await text("factor"), "121.49배");
  assert.equal(await text("channel"), "2,556회");
  assert.match(await text("limit"), /유효한 세션.*응답이 사라진/);
  await p.selectOption("#month", "2019-Nov");
  assert(Number((await text("factor")).slice(0, -1)) < 40);
  await p.click("#age");
  assert.equal(await text("channel"), "3,850회");
  assert.match(await text("limit"), /1,300건 중 6건/);
  await p.selectOption("#quote", "prior_view");
  assert.equal(await text("channel"), "3,613회");
  await p.selectOption("#width", "1");
  await p.selectOption("#end", "broadcast");
  assert.equal(await text("channel"), "43,675,305회");
  await layout();
  await p.click("#reset");
  assert.equal(await text("factor"), "30.47배");
  await shot("enroll");
  const sample = await p.inputValue("#raw");
  const groups = [["X00", "X01"], ["X02"]];
  assert.deepEqual(await save(), groups);
  assert.deepEqual(await p.locator("#items strong").allTextContents(), [
    "관심 등록 가능",
    "지금 단품 확인 후보",
    "별도 확인 필요",
    "선택 안 함",
  ]);
  for (const value of ["expired", "new", "other", "merged"]) {
    await p.selectOption("#state", value);
    assert.match(await text("decision"), /별도 확인 3개/);
    assert.deepEqual(JSON.parse(await text("output")), groups);
  }
  await p.selectOption("#state", "live");
  await p.fill('[aria-label="X00 예산 (원)"]', "999999999999");
  assert.match(await text("decision"), /별도 확인 2개/);
  assert.deepEqual(await save(), groups);
  await p.fill('[aria-label="X00 예산 (원)"]', "9.9");
  assert(await p.isDisabled("#save"));
  await p.click("#restore");
  await p.locator("#items [type=checkbox]").first().uncheck();
  assert.deepEqual(await save(), [["X01", "X02"]]);
  await p.selectOption("#batch", "1");
  assert.deepEqual(await save(), [["X01"], ["X02"]]);
  await p.click("#enroll summary");
  await p.fill("#raw", '{"private":"do-not-echo"}');
  assert(await p.isDisabled("#save"));
  await p.click("#apply");
  assert(await p.isDisabled("#save"));
  assert(!(await text("invalid")).includes("do-not-echo"));
  await p.fill("#raw", sample);
  await p.click("#apply");
  assert.equal(await p.locator("#items .card").count(), 4);
  assert(await p.isDisabled("#save"));
  await p.locator("#items [type=checkbox]").first().check();
  assert.deepEqual(await save(), [["X00"]]);
  await p.fill("#raw", sample.replace("X00", "A".repeat(48)));
  await p.click("#apply");
  await layout();
  await p.click("#restore");
  assert.match(await text("electronics"), /50.39배.*8.1배/);
  await p.selectOption("#otherFee", "prior");
  assert.match(await text("electronics"), /182.35배.*9.59배/);
  assert.match(await text("screen"), /12 \/ 96.*96 \/ 96/);
  await layout();
  assert.deepEqual(errors, []);
  await p.close();
}
(async () => {
  const b = await chromium.launch();
  try {
    await Promise.all([320, 390, 768, 1280].map((width) => check(b, width)));
    console.log(
      b.version(),
      "four widths: billing, scenarios, opt-ins, trusted snapshots, exports, no network",
    );
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
