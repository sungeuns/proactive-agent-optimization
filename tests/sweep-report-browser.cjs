"use strict";
// Check the offline display against the underlying logs, independent of the viewer.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/sweep-report.ko.html")),
).href;
const result = (name) =>
  JSON.parse(readFileSync(resolve(root, "results", name), "utf8"));
const sweep = result("woo-sweep.json");
const retry = result("woo-sweep-retry.json");
const { profiles } = result("h2-prices.json");
const methods = [
  "item",
  "item_data",
  "grid",
  "grid_data",
  "api",
  "clock",
  "stable",
  "unlimited",
];
const portfolios = [
  "sample1",
  "sample8",
  "packed8",
  "sample32",
  "packed32",
  "sample217",
];
const events = Array.from({ length: 14 }, (_, i) => String(i));
const rates = ["1", "10", "100"];
const widths = [1, 8, 32, 217];
const viewports = [320, 390, 768, 1280];
const formatted = (n) => n.toLocaleString("ko-KR");

assert.equal(sweep.orders, 0);
assert.equal(sweep.series.length, events.length);
assert.equal(Object.keys(profiles).length, 72);
for (const trial of sweep.series) {
  assert.equal(trial.rounds.length, 5);
  assert.deepEqual(Object.keys(trial.screens).sort(), [...methods].sort());
}

function status(score) {
  if (!score.coverage) return "미상";
  if (score.confirmed) return "성공";
  if (score.outcome === "quiet") return "무표시";
  if (score.outcome === "miss") return "누락";
  return "기타";
}

function expected(trial, method) {
  const requests = trial.rounds.flatMap((round) => round.scans[method].http);
  const bytes = requests.reduce(
    (sum, [, sent, headers, body]) => sum + sent + headers + body,
    0,
  );
  const carts = trial.rounds.filter((round) =>
    Object.hasOwn(round.carts, method),
  );
  return {
    gets: String(requests.length),
    bytes: formatted(bytes),
    carts: String(carts.length),
    status: status(trial.screens[method].score),
  };
}

function wireRows(portfolio, rate) {
  return widths.map((width) => {
    const row = profiles[portfolio + ".c" + rate + ".w" + width];
    return [
      String(width),
      formatted(row.requests),
      formatted(row.status304),
      formatted(row.body_bytes),
      formatted(row.total_bytes),
    ];
  });
}

const positions = [
  "1",
  "217",
  "1,3-5,217",
  "1-8",
  "8-9",
  "1-32",
  "33-64",
  "1-217",
  "193-217",
  "1,9,17,25",
  "8,9,32,33,216,217",
  "1-12,14-20,32",
  "160-176",
  "101-130",
  "1-8,210-217",
];
const invalid = ["0", "218", "1-1", "3-1", "1-2,2", "1,1", ""];
const choices = JSON.parse(
  execFileSync(
    "python3",
    [
      "-B",
      "-c",
      [
        "import json, sys",
        "from optional.h2_choice import choose",
        "def positions(raw):",
        "    for term in raw.split(','):",
        "        bounds = list(map(int, term.split('-')))",
        "        yield from range(bounds[0] - 1, bounds[-1])",
        "print(json.dumps([choose(list(positions(s))) for s in json.load(sys.stdin)]))",
      ].join("\n"),
    ],
    { cwd: root, input: JSON.stringify(positions), encoding: "utf8" },
  ),
);
assert.equal(choices.length, 15);
assert.deepEqual(new Set(choices), new Set(widths));

async function check(page, width) {
  await page.setViewportSize({ width, height: 845 });
  for (const [id, values] of Object.entries({
    event: events,
    method: methods,
    portfolio: portfolios,
    rate: rates,
  })) {
    assert.deepEqual(
      await page
        .locator("select#" + id)
        .evaluate((s) => Array.from(s.options, (o) => o.value)),
      values,
      id,
    );
  }
  for (const index of events) {
    await page.selectOption("#event", index);
    for (const method of methods) {
      await page.selectOption("#method", method);
      const state = await page.evaluate(() => {
        const byId = (id) => document.getElementById(id);
        return {
          selected: [byId("event").value, byId("method").value],
          fields: Object.fromEntries(
            ["gets", "bytes", "carts", "status"].map((key) => [
              key,
              byId(key).textContent,
            ]),
          ),
          overflow: document.documentElement.scrollWidth - innerWidth,
        };
      });
      const label = [width, index, method].join(" ");
      assert.deepEqual(state.selected, [index, method], label);
      assert.deepEqual(
        state.fields,
        expected(sweep.series[index], method),
        label,
      );
      assert.ok(
        state.overflow <= 0,
        label + " overflow by " + state.overflow + "px",
      );
    }
  }
  for (const key of methods) {
    await page.selectOption("#again", key);
    const expected = retry.series.map((t) => {
      const price = (i) => {
        const rec = t.rounds[i].carts[key];
        return rec ? formatted(rec[0].total) : "—";
      };
      return [price(2), price(3), status(t.screens[key].score)];
    });
    const cells = await page
      .locator("#retry tr")
      .evaluateAll((rows) =>
        rows.map((r) => [...r.cells].slice(1).map((e) => e.textContent)),
      );
    assert.equal(cells.length, 6);
    assert.deepEqual(cells, expected);
  }
  for (const portfolio of portfolios) {
    await page.selectOption("#portfolio", portfolio);
    for (const rate of rates) {
      await page.selectOption("#rate", rate);
      const table = await page.evaluate(() => ({
        selected: ["portfolio", "rate"].map(
          (id) => document.getElementById(id).value,
        ),
        rows: [
          ...document.querySelectorAll("tbody#wire tr, #wire tbody tr"),
        ].map((tr) => [...tr.cells].map((cell) => cell.textContent)),
        overflow: document.documentElement.scrollWidth - innerWidth,
      }));
      const label = [width, portfolio, rate].join(" ");
      assert.deepEqual(table.selected, [portfolio, rate], label);
      assert.deepEqual(table.rows, wireRows(portfolio, rate), label);
      assert.ok(
        table.overflow <= 0,
        label + " overflow by " + table.overflow + "px",
      );
    }
  }

  const input = page.locator("input#positions");
  await page.locator("#first").click();
  assert.equal(await input.inputValue(), "1-32");
  assert.equal(await page.textContent("#choice"), "32");
  await page.locator("#spread").click();
  assert.equal(await page.textContent("#choice"), "1");
  await page.locator("#load").click();
  assert.equal(
    await input.inputValue(),
    Array.from({ length: 217 }, (_, i) => i + 1).join(","),
  );
  assert.equal(await page.textContent("#choice"), "217");
  for (const [index, raw] of [...positions, ...invalid].entries()) {
    if (index >= positions.length) {
      // Avoid counting a stale invalid marker as a valid rejection.
      await input.fill("1");
      assert.equal(await page.textContent("#choice"), "1");
    }
    await input.fill(raw);
    const result = await page.evaluate(() => ({
      choice: document.getElementById("choice").textContent,
      overflow: document.documentElement.scrollWidth - innerWidth,
    }));
    const label = [width, raw].join(" ");
    assert.equal(
      result.choice,
      index < positions.length ? String(choices[index]) : "—",
      label,
    );
    assert.ok(
      result.overflow <= 0,
      label + " overflow by " + result.overflow + "px",
    );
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
    context.on("request", (request) => {
      if (request.url() !== url) errors.push(request.url());
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.goto(url);
    for (const width of viewports) await check(page, width);
    assert.equal(page.url(), url);
    assert.equal(context.pages().length, 1);
    assert.deepEqual(errors, []);
    await context.close();
    console.log(
      "Offline sweep report passed 160 event displays, 72 HTTP/2 rows, and 22 position checks at each of 4 widths.",
    );
  } finally {
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
