"use strict";
// Read the archived observations independently of the viewer's payload.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/personal-report.ko.html")),
).href;
const study = JSON.parse(
  readFileSync(resolve(root, "results/woo-personal.json"), "utf8"),
);
const cases = ["stable", "flip", "sparse"];
const methods = [
  "individual",
  "shared",
  "forecast",
  "forecast_data",
  "current",
  "current_data",
];
const people = Array.from(
  { length: 16 },
  (_, n) => "P" + String(n + 1).padStart(2, "0"),
);
const widths = [320, 390, 768, 1280];
const { scenarios } = JSON.parse(
  readFileSync(resolve(root, "results/page-cost.json"), "utf8"),
);
const counts = (obj) => Object.keys(obj).length;
const index = new Map();
assert.equal(study.orders, 0);
assert.equal(study.trials.length, cases.length * methods.length);
for (const trial of study.trials) {
  const [scenario, method] = trial.spec;
  assert.ok(cases.includes(scenario) && methods.includes(method));
  assert.deepEqual(Object.keys(trial.screens).sort(), people);
  const id = scenario + "/" + method;
  assert.ok(!index.has(id), "duplicate trial " + id);
  index.set(id, trial);
}

function status(score) {
  if (!score.coverage) return "미상";
  if (score.confirmed) return "성공";
  if (score.outcome === "quiet") return "무표시";
  if (score.outcome === "miss") return "누락";
  return "기타";
}

function expected(t, person) {
  const screen = t.screens[person];
  return {
    public: String(
      counts(t.prime) + counts(t.reviewed.reads) + counts(t.decision.reads),
    ),
    private: String(counts(t.applied)),
    status: status(screen.score),
    total: screen.total.toLocaleString("ko-KR") + "원",
  };
}

async function check(page, width) {
  await page.setViewportSize({ width, height: 845 });
  const inputs = ["case", "method", "person"].map((id) =>
    page.locator("select#" + id),
  );
  for (const [i, values] of [cases, methods, people].entries()) {
    assert.deepEqual(
      await inputs[i].evaluate((s) => Array.from(s.options, (o) => o.value)),
      values,
    );
  }
  let checked = 0;
  for (const scenario of cases) {
    await inputs[0].selectOption(scenario);
    for (const method of methods) {
      await inputs[1].selectOption(method);
      const t = index.get(scenario + "/" + method);
      for (const person of people) {
        await inputs[2].selectOption(person);
        const result = await page.evaluate(() => {
          const el = (id) => document.getElementById(id);
          return {
            fields: Object.fromEntries(
              ["public", "private", "status", "total"].map((id) => [
                id,
                el(id).textContent,
              ]),
            ),
            selected: ["case", "method", "person"].map((id) => el(id).value),
            overflow: document.documentElement.scrollWidth - innerWidth,
          };
        });
        const label = [width, scenario, method, person].join(" ");
        assert.deepEqual(result.selected, [scenario, method, person], label);
        assert.deepEqual(result.fields, expected(t, person), label);
        assert.ok(
          result.overflow <= 0,
          label + " overflow by " + result.overflow + "px",
        );
        checked++;
      }
    }
  }
  assert.equal(checked, 288);
  assert.ok(
    await page.locator("#traffic").evaluate(
      (table) => table.clientWidth >= 0.85 * table.closest("section").clientWidth,
    ),
    "The transfer table should use the width of the entire section.",
  );
  await page.locator("#compare button").nth(4).click();
  assert.equal(await inputs[1].inputValue(), "current");
  const pct = (n) => (100 * n).toFixed(1) + "%";
  for (const days of [1, 7, 28]) {
    await page.selectOption("#days", String(days));
    for (const p of [1, 10, 100]) {
      await page.selectOption("#rate", String(p));
      for (const c of [1, 10, 100]) {
        await page.selectOption("#change", String(c));
        for (const skip of [true, false]) {
          await page.locator("#skip").setChecked(skip);
          const values = await page.evaluate(() => ({
            rows: [...document.querySelectorAll("#costs tr")].map((tr) =>
              [...tr.cells].map((cell) => cell.textContent),
            ),
            overflow: document.documentElement.scrollWidth - innerWidth,
            choice: document.getElementById("take").textContent,
          }));
          let best = [null, Infinity];
          const rows = [1, 8, 32, 217].map((w) => {
            const s = scenarios[[days, w, "p" + p, "c" + c].join(".")];
            const amount = skip ? s.conditional_ratio : s.best_ratio;
            if (amount < best[1]) best = [w, amount];
            return [
              w + "개",
              s.request_factor.toFixed(2) + "배",
              ...(skip ? [] : [pct(s.full_ratio)]),
              pct(amount),
            ];
          });
          assert.deepEqual(values.rows, rows);
          assert.ok(values.choice.includes(" " + best[0] + "개입니다"));
          assert.ok(values.choice.includes(" " + pct(best[1])));
          assert.ok(values.overflow <= 0);
        }
      }
    }
  }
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
      "Offline personal report passed 288 displays and 216 cost comparisons at each of 4 widths.",
    );
  } finally {
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
