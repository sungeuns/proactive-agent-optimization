"use strict";
// Compare the standalone report with the original two recorded trials, never the report payload.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/start-report.ko.html")),
).href;
const lanes = [..."abcdefgh"];
const widths = [320, 390, 768, 1280];
function read(source) {
  const data = JSON.parse(
    readFileSync(resolve(root, "results/woo-start-" + source + ".json"), "utf8"),
  );
  assert.equal(data.orders, 0);
  assert.equal(data.lanes.length, 8);
  return data.trials;
}
const first = read("trial"),
  second = read("corrections");
const panels = {
  aligned: first.filter((t) => t.spec[0] === "aligned"),
  changed: first.filter((t) => ["early", "late"].includes(t.spec[0])),
  revised: second.filter((t) => t.spec[0] === "shift"),
  lost: second.filter((t) => t.spec[0] === "lost"),
  controls: [...first, ...second].filter((t) => !t.eligible),
};
assert.deepEqual(
  Object.values(panels).map((rows) => rows.length),
  [8, 5, 5, 2, 4],
);
assert.equal(new Set(Object.values(panels).flat()).size, first.length + second.length);

function status(t, key) {
  const {score} = t.screens[key],
    end = (t.spec[3] + 4) * 1000;
  if (!t.eligible) return score.outcome;
  if (["incorrect", "duplicate", "early", "late", "unauthorized"].includes(score.outcome))
    return "failed";
  for (const {after, by} of score.brackets) {
    if (after !== null && after >= end) return "failed";
    if (by >= end) return "unknown";
  }
  if (!score.coverage || score.outcome === "ambiguous") return "unknown";
  return score.outcome === "hit" ? "hit" : "failed";
}
function carts(t, key) {
  return t.rows.filter((r) => Object.hasOwn(r.carts, key)).map((r) => r.carts[key][0] - t.base);
}
function verdict(t, key) {
  const outcome = status(t, key);
  if (outcome === "unknown") return "미상";
  if (outcome === "quiet") return "무표시";
  const {score} = t.screens[key];
  if (score.brackets.some((b) => b.last >= (t.spec[3] + 4) * 1000)) return "종료 후 잔류";
  return score.confirmed ? "성공" : "실패";
}
function expected(trials, key, allow, control) {
  const count = (test) => trials.filter((t) => test(t, t.screens[key].score)).length;
  const yes = count((t, score) =>
    control ? status(t, key) === "quiet" : allow ? status(t, key) === "hit" : score.confirmed,
  );
  const ratio = yes + "/" + trials.length;
  if (control) return [ratio];
  return [
    ratio,
    String(count((t, score) => score.flags.includes("visible_at_or_after_end"))),
    String(count((t) => status(t, key) === "unknown")),
    String(trials.reduce((n, t) => n + carts(t, key).length, 0)),
  ];
}
function displayTimes({samples, score}) {
  // Reconstruct first and last visible samples without reading the generated HTML data.
  const changes = new Map(samples.states);
  let state;
  const times = samples.ticks.filter((_, i) => {
    if (changes.has(i)) state = changes.get(i);
    return state === "exact" || state === "wrong";
  });
  assert.equal(times[0], score.brackets[0]?.by);
  assert.equal(times.at(-1), score.brackets.at(-1)?.last);
  return [String(times[0] ?? "—"), String(times.at(-1) ?? "—")];
}
async function table(page, id) {
  const rows = await page
    .locator("tbody#" + id + " tr")
    .evaluateAll((trs) => trs.map((tr) => [...tr.cells].map((cell) => cell.textContent.trim())));
  assert.equal(rows.length, lanes.length, id);
  assert.ok(
    rows.every((cells) => cells[0]),
    id + " missing method",
  );
  return rows;
}
async function check(page, width) {
  await page.setViewportSize({width, height: 845});
  const ids = await page
    .locator("select#panel option")
    .evaluateAll((items) => items.map((o) => o.value));
  assert.deepEqual(ids.sort(), Object.keys(panels).sort());
  for (const [panel, trials] of Object.entries(panels)) {
    const control = panel === "controls";
    await page.selectOption("#panel", panel);
    assert.equal(await page.locator("#allow").isDisabled(), control);
    const detail = page.locator("select#detail");
    assert.deepEqual(
      await detail.locator("option").evaluateAll((opts) => opts.map((o) => o.value)),
      trials.map((_, i) => String(i)),
    );
    for (const allow of control ? [false] : [false, true, false]) {
      if (!control) await page.locator("#allow").setChecked(allow);
      const summary = await table(page, "summary");
      for (const [i, key] of lanes.entries()) {
        const want = expected(trials, key, allow, control);
        assert.deepEqual(
          summary[i].slice(1, 1 + want.length),
          want,
          [width, panel, allow, key].join(" "),
        );
      }
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        panel + " overflows at " + width,
      );
    }
    for (const [i, t] of trials.entries()) {
      await detail.selectOption(String(i));
      const rows = await table(page, "events");
      for (const [j, key] of lanes.entries()) {
        assert.equal(rows[j].length, 5);
        assert.deepEqual(
          rows[j].slice(1, 4),
          [carts(t, key).join(", ") || "—", ...displayTimes(t.screens[key])],
          [width, panel, i, key].join(" "),
        );
        assert.equal(rows[j][4], verdict(t, key));
      }
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        panel + " detail overflows at " + width,
      );
    }
  }
}
async function run() {
  const browser = await chromium.launch({headless: true});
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
      "Offline start report passed 5 panels, 2 acceptance rules and 192 display traces at each of 4 widths.",
    );
  } finally {
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
