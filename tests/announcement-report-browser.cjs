"use strict";
// Compare the offline page with the recorded experiment, independently of its generator.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/announcement-report.ko.html")),
).href;
const { trials, lanes, orders } = JSON.parse(
  readFileSync(resolve(root, "results/woo-excerpt.json"), "utf8"),
);
const archive = "OfferWatch-Notice.zip";
const zip = require("node:child_process").execFileSync(
  "python3",
  [
    "-B",
    "-c",
    "from tools.announcement_report import demo; import sys; sys.stdout.buffer.write(demo())",
  ],
  { cwd: root },
);
const standalone = resolve(root, "artifacts", archive);
if (require("node:fs").existsSync(standalone))
  assert.ok(readFileSync(standalone).equals(zip));
const widths = [320, 390, 768, 1280];
const source = { a: 0, b: 2, c: 1, d: 0, e: 3, f: 4, g: 5, h: 6 };
assert.equal(orders, 0);
assert.equal(trials.length, 14);
assert.deepEqual(lanes, [
  "plain",
  "markup",
  "time",
  "language",
  "utc",
  "stamp",
  "short",
  "negotiated",
]);
assert.ok(zip.length > 0);

function status(score) {
  if (score.confirmed) return "성공";
  if (score.flags.includes("visible_at_or_after_end")) return "종료 후 잔류";
  if (!score.coverage || ["unknown", "ambiguous"].includes(score.outcome))
    return "미상";
  if (score.outcome === "quiet") return "무표시";
  return "실패";
}

function expected(trial, key) {
  const cart = trial.rows
    .filter((row) => Object.hasOwn(row.carts, key))
    .map((row) => row.carts[key][0] - trial.base);
  return {
    excerpt: trial.extraction.samples[source[key]].results.text.text,
    status: status(trial.screens[key].score),
    cart: cart.join(" · ") || "없음",
  };
}

async function check(page, width) {
  await page.setViewportSize({ width, height: 845 });
  const cases = page.locator("select#case");
  const lane = page.locator("select#lane");
  const values = (select) =>
    select.evaluate((s) => Array.from(s.options, (o) => o.value));
  assert.deepEqual(
    await values(cases),
    trials.map((_, i) => String(i + 1)),
  );
  assert.deepEqual(await values(lane), Object.keys(source));
  for (const [i, trial] of trials.entries()) {
    await cases.selectOption(String(i + 1));
    for (const key of Object.keys(source)) {
      await lane.selectOption(key);
      const label = [width, "case", i + 1, "lane", key].join(" ");
      const actual = await page.evaluate(() => {
        const el = (id) => document.getElementById(id);
        return {
          fields: {
            excerpt: el("excerpt").textContent,
            status: el("status").textContent,
            cart: el("cart").textContent,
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
  for (const [group, sample] of Object.entries({
    eligible: trials.slice(0, 12),
    aligned: trials.slice(0, 10),
    changed: trials.slice(10, 12),
    controls: trials.slice(12),
  })) {
    await page.locator("#group").selectOption(group);
    const rows = await page
      .locator("#rows tr")
      .evaluateAll((trs) =>
        trs.map((row) =>
          Array.from(row.querySelectorAll("td"), (c) => c.textContent),
        ),
      );
    const expected = Object.keys(source).map((k) => {
      const grades = sample.map((t) => t.screens[k].score);
      const count = (fn) => grades.filter(fn).length;
      const good = count(
        (g) =>
          g.coverage && g.outcome === (group === "controls" ? "quiet" : "hit"),
      );
      const strict = count((g) =>
        group === "controls" ? g.brackets.length : g.confirmed,
      );
      const n = sample.length;
      const unknown = count((g) => !g.coverage);
      const calls = sample
        .flatMap((t) => t.rows)
        .filter((r) => k in r.carts).length;
      return [good + "/" + n, strict + "/" + n, String(unknown), String(calls)];
    });
    assert.deepEqual(rows, expected);
  }
  for (const [budget, correct, factor] of [
    ["1", 14, "19.3"],
    ["0", 10, "15.1"],
  ]) {
    await page.locator("#budget").selectOption(budget);
    assert.equal(
      await page.locator("#full").textContent(),
      correct + " / 16건",
    );
    assert.ok(
      (await page.locator("#size").textContent()).includes(factor + "배"),
    );
  }
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#zip").click(),
  ]);
  assert.equal(file.suggestedFilename(), archive);
  assert.equal(await file.failure(), null);
  assert.ok(
    readFileSync(await file.path()).equals(zip),
    "ZIP differs at " + width,
  );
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
    context.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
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
      "Offline announcement report passed 112 traces and a ZIP download at each of 4 widths.",
    );
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
