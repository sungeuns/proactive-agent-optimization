"use strict";
// Compute expectations from the original captures, independently of the page generator.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { existsSync, readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/recheck-report.ko.html")),
).href;
const { trials, lanes, orders } = JSON.parse(
  readFileSync(resolve(root, "results/woo-recheck.json"), "utf8"),
);
const keys = [..."abcdefgh"];
const widths = [320, 390, 768, 1280];
assert.equal(orders, 0);
assert.equal(trials.length, 15);
assert.deepEqual(lanes, [
  "frozen",
  "near",
  "poll",
  "poll_offer",
  "wait",
  "wait_offer",
  "every",
  "return",
]);
const archive = "OfferWatch-Changes.zip";
const expectedZip = execFileSync(
  "python3",
  [
    "-B",
    "-c",
    "from tools.change_drill import packet; import sys; sys.stdout.buffer.write(packet())",
  ],
  { cwd: root },
);
assert.ok(expectedZip.length > 0);
const standalone = resolve(root, "artifacts", archive);
if (existsSync(standalone))
  assert.ok(readFileSync(standalone).equals(expectedZip));

function status(score) {
  if (!score.coverage) return "미상";
  if (score.confirmed) return "성공";
  if (score.flags.includes("visible_at_or_after_end")) return "종료 후 잔류";
  if (score.outcome === "quiet") return "무표시";
  return "실패";
}

function expected(trial, key) {
  const cart = trial.rows
    .filter((row) => Object.hasOwn(row.carts, key))
    .map((row) => row.carts[key][0] - trial.base);
  return {
    calls: String(trial.reads[key].length),
    cart: cart.join(" · ") || "없음",
    status: status(trial.screens[key].score),
  };
}

async function exercise(page, width) {
  const score = page.locator("#score");
  const trace = page.locator("textarea#trace");
  await page.locator("#sample").click();
  assert.match(
    await score.textContent(),
    /72 \/ 96/,
    "sample score at " + width,
  );
  await page.locator("#reference").click();
  assert.match(
    await score.textContent(),
    /96 \/ 96/,
    "reference score at " + width,
  );
  await trace.fill('{"invalid":');
  assert.doesNotMatch(
    await score.textContent(),
    /96 \/ 96/,
    "stale score at " + width,
  );
  await page.locator("#reference").click();
  assert.match(await score.textContent(), /96 \/ 96/, "recovery at " + width);
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#zip").click(),
  ]);
  assert.equal(file.suggestedFilename(), archive);
  assert.equal(await file.failure(), null);
  assert.ok(
    readFileSync(await file.path()).equals(expectedZip),
    "ZIP differs at " + width,
  );
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "drill overflows at " + width,
  );
}

const extra = JSON.parse(
  readFileSync(resolve(root, "results/woo-reserve.json"), "utf8"),
);
assert.equal(extra.orders, 0);
assert.equal(extra.trials.length, 8);
async function check(page, width) {
  for (const [id, records] of [
    ["cases", trials],
    ["reserve", extra.trials],
  ]) {
    await page.locator("#panel").selectOption(id);
    await page.setViewportSize({ width, height: 845 });
    const cases = page.locator("select#case");
    const lane = page.locator("select#lane");
    const values = (select) =>
      select.evaluate((s) => Array.from(s.options, (o) => o.value));
    assert.deepEqual(
      await values(cases),
      records.map((_, i) => String(i + 1)),
    );
    assert.deepEqual(await values(lane), keys);
    for (const [i, trial] of records.entries()) {
      await cases.selectOption(String(i + 1));
      for (const key of keys) {
        await lane.selectOption(key);
        const label = [width, "case", i + 1, "lane", key].join(" ");
        const actual = await page.evaluate(() => {
          const el = (id) => document.getElementById(id);
          return {
            fields: {
              calls: el("calls").textContent,
              cart: el("cart").textContent,
              status: el("status").textContent,
            },
            overflow: document.documentElement.scrollWidth - innerWidth,
            selected: [el("case").value, el("lane").value],
          };
        });
        assert.deepEqual(actual.selected, [String(i + 1), key], label);
        assert.deepEqual(actual.fields, expected(trial, key), label);
        assert.ok(
          actual.overflow <= 0,
          label + " overflows by " + actual.overflow + "px",
        );
      }
    }
  }
  await exercise(page, width);
}

async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const errors = [];
    context.on("request", (request) => {
      if (request.url() !== url) errors.push(request.url());
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.goto(url);
    for (const width of widths) await check(page, width);
    assert.equal(page.url(), url);
    assert.equal(context.pages().length, 1);
    assert.deepEqual(errors, []);
    await context.close();
    console.log(
      "Offline recheck report passed 184 traces, drill scoring, stale score clearing and a ZIP download at each of 4 widths.",
    );
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
