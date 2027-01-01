"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { compare, summary } = require("../docs/lantern-flare.js");
const file = (ext) => path.join(__dirname, "../docs/lantern-flare." + ext);
// Round numbers from the plan. One string per method, in the order below.
// The last column names the first in-budget round checked by each method.
const paths = ["poll", "queue", "queue_check", "edge", "edge_check"];
const plan = [
  ["long", "234", ["13", "2", "2", "2", "2"], "32222"],
  ["brief", "2", ["135", "3", "3", "2", "2"], "---22"],
  ["fast", "2", ["135", "2", "2", "2", "2"], "-2222"],
  ["aligned", "3", ["13", "4", "3", "3", "3"], "3-333"],
  ["outage", "234", ["13", "5", "3", "", "3"], "3-3-3"],
  ["gap", "2", ["135", "3", "3", "", "3"], "-----"],
  ["stale", "2", ["135", "3", "3", "3", "3"], "-----"],
  ["unchanged", "", ["135", "135", "135", "", "3"], "-----"],
  ["revoked", "23", ["1", "", "", "", ""], "-----"],
  ["reopen", "24", ["135", "35", "35", "2", "2"], "---22"],
];
test("ten fixed schedules use the current post-save limit and at most one check per round", () => {
  for (const [name, open, checks, alerts] of plan) {
    const row = compare(name);
    assert.equal(row.rounds.length, 5);
    assert.equal(row.eligible, name !== "unchanged" && name !== "revoked");
    for (const [i, round] of row.rounds.entries()) {
      assert.equal(round.step, i + 1);
      assert.equal(round.permitted, name !== "revoked" || i === 0);
      assert.equal(round.units, open.includes(i + 1) ? 3 : 2);
      assert.equal(round.amount, 312700 - round.units * 5000);
    }
    assert.deepEqual(
      row.paths.map((t) => t.id),
      paths,
    );
    for (const [i, result] of row.paths.entries()) {
      assert.equal(result.checks.join(""), checks[i], name + result.id);
      assert.equal(
        result.alertAt,
        alerts[i] === "-" ? null : Number(alerts[i]),
      );
      assert.equal(
        result.reads,
        1 + checks[i].length + Number(alerts[i] !== "-"),
      );
      assert.equal(result.carts, Number(alerts[i] !== "-"));
      if (result.alertAt) {
        assert.equal(result.alertAt, result.checks.at(-1));
        assert.equal(result.status, "hit");
      } else
        assert.equal(
          result.status,
          name === "revoked" ? "stopped" : row.eligible ? "miss" : "quiet",
        );
    }
  }
});
test("the same saving window may finish before a delayed handoff or survive an outage", () => {
  const early = compare("fast"),
    late = compare("brief"),
    delayed = compare("stale");
  const amounts = (row) => row.rounds.map((r) => r.amount);
  assert.deepEqual(amounts(early), amounts(late));
  assert.deepEqual(amounts(late), amounts(delayed));
  assert.deepEqual(
    delayed.rounds.map((r) => r.expanded),
    [false, false, true, false, false],
  );
  assert.deepEqual(
    compare("outage").rounds.map((r) => r.queued),
    [false, false, false, false, true],
  );
  assert.deepEqual(
    compare("unchanged").rounds.filter((r) => r.expanded),
    [],
  );
  assert.deepEqual(
    compare("reopen")
      .rounds.filter((r) => r.expanded)
      .map((r) => r.step),
    [2, 4],
  );
});
test("denominator excludes withdrawal and no change; traffic includes both", () => {
  const out = summary();
  assert.equal(out.scenarios, 10);
  assert.equal(out.opportunities, 8);
  assert.deepEqual(
    out.totals.map((r) => [r.id, r.alerts, r.reads, r.carts]),
    [
      ["poll", 3, 38, 3],
      ["queue", 2, 24, 2],
      ["queue_check", 4, 26, 4],
      ["edge", 5, 21, 5],
      ["edge_check", 6, 25, 6],
    ],
  );
});
test("unknown keys do not choose a schedule and callers cannot mutate state", () => {
  for (const key of [
    undefined,
    null,
    true,
    1,
    "",
    {},
    ["brief"],
    "__proto__",
    "constructor",
  ])
    assert.throws(() => compare(key), RangeError);
  const example = compare("brief");
  example.rounds[0].amount = 0;
  example.paths[0].checks.length = 0;
  assert.equal(compare("brief").rounds[0].amount, 302700);
  assert.deepEqual(compare("brief").paths[0].checks, [1, 3, 5]);
});
test("one local script with no remote endpoints, submission, storage or notification calls", () => {
  const html = fs.readFileSync(file("ko.html"), "utf8");
  const js = fs.readFileSync(file("js"), "utf8");
  assert.match(html, /교육용 모형/);
  assert.match(html, /<script defer src="lantern-flare.js"><\/script>/);
  assert.deepEqual(
    [...html.matchAll(/(?:href|src)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-flare.js"],
  );
  for (const csp of [
    "default-src 'none'",
    "script-src 'self'",
    "connect-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
  ])
    assert.ok(html.includes(csp));
  assert.doesNotMatch(
    js,
    /\b(fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|outerHTML|DOMParser|insertAdjacentHTML|WebSocket|sendBeacon|eval)\b/,
  );
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const [, id] of js.matchAll(/by\("([^"]+)"\)/g))
    assert.ok(ids.includes(id), id);
  for (const [, id] of html.matchAll(/(?:aria-labelledby|for)="([^"]+)"/g))
    assert.ok(ids.includes(id), id);
});
if (process.env.LANTERN_FLARE_BROWSER === "1") {
  test("Chromium plays all ten scenarios offline on narrow and wide viewports", async (t) => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      offline: true,
      locale: "ko-KR",
      hasTouch: true,
      serviceWorkers: "block",
    });
    const allowed = ["ko.html", "js"].map(
      (ext) => pathToFileURL(file(ext)).href,
    );
    const requests = [],
      errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route("**/*", (r) =>
      allowed.includes(r.request().url()) ? r.continue() : r.abort(),
    );
    await page.goto(allowed[0]);
    assert.equal(await page.getByRole("combobox").count(), 1);
    assert.equal(await page.getByRole("option").count(), 10);
    assert.equal(await page.getByRole("status").count(), 1);
    assert.equal(await page.inputValue("#scenario"), "brief");
    await page.focus("#scenario");
    await page.keyboard.press("ArrowDown");
    assert.equal(await page.inputValue("#scenario"), "fast");
    await page.tap("#totals summary");
    assert.equal(await page.isVisible("#summary"), true);
    assert.equal(await page.locator("#counts tr").count(), 5);
    for (const width of [320, 360, 390, 410, 411, 540, 541, 740, 741, 1200]) {
      await page.setViewportSize({ width, height: 860 });
      for (const [name, open, checks, alerts] of plan) {
        await page.selectOption("#scenario", name);
        const d = await page.evaluate(() => {
          const rows = [...document.querySelectorAll("#outcomes>li")];
          const many = (el, q) => [...el.querySelectorAll(q)];
          return {
            active: many(document, "#timeline .eligible")
              .map((el) => el.firstChild.textContent[0])
              .join(""),
            checks: rows.map((row) =>
              many(row, ".read, .moments .hit")
                .map((el) => el.firstChild.textContent[0])
                .join(""),
            ),
            alerts: rows
              .map(
                (row) =>
                  row.querySelector(".moments .hit")?.firstChild
                    .textContent[0] ?? "-",
              )
              .join(""),
            overflow: many(
              document,
              "html, main, header, .episode, #timeline, #timeline li, .moments, .moments li, #outcomes, #outcomes>li, #summary, #summary td, #summary th, .selector, .context",
            )
              .filter((el) => el.clientWidth + 1 < el.scrollWidth)
              .map((el) => [
                el.tagName,
                el.id,
                el.className,
                el.clientWidth,
                el.scrollWidth,
              ]),
          };
        });
        assert.deepEqual(
          d,
          { active: open, checks, alerts, overflow: [] },
          name + " " + width,
        );
      }
      await page.tap("#reset");
      assert.equal(await page.inputValue("#scenario"), "brief");
      assert.ok((await page.textContent("#status")).includes("2개"));
    }
    assert.deepEqual(requests, allowed);
    assert.deepEqual(errors, []);
  });
}
