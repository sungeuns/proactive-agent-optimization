"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-vacancy.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-vacancy.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "cb84fb5ffad875c80b21ab0f84f511eb06d454e9a475d9b7e8cd3a8134dda792",
);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|localStorage|serviceWorker|Notification/i,
);
const records = JSON.parse(
  html.match(/<script id="records"[^>]*>([^]*?)<\/script>/)[1],
);
const data = JSON.parse(raw);
function compact(group) {
  return Object.fromEntries(
    Object.entries(group).map(([key, cell]) => {
      const { runs, full, min_timely, sum: s } = cell;
      assert.equal(s.timely + s.late + s.miss + s.blocked, runs * 7);
      assert.equal(s.closed, runs);
      assert.ok(full <= runs);
      return [
        key,
        [
          runs,
          full,
          min_timely,
          s.timely,
          s.late,
          s.miss,
          s.blocked,
          s.checks,
          s.logs,
          s.wakes,
          s.tries,
        ],
      ];
    }),
  );
}
for (const [mode, groups] of Object.entries(data.replay)) {
  assert.deepEqual(records.replay[mode], groups.map(compact));
  for (const [name, cases] of Object.entries(data.example_abcd[mode])) {
    assert.deepEqual(
      records.example[mode][name],
      cases.map((x) => Object.values(x.sku).map(([t, label]) => [t, label])),
    );
  }
}
assert.deepEqual(records.stress, compact(data.stress));
assert.deepEqual(records.width, data.by_width.map(compact));
assert.equal(Object.keys(records.stress).length, 14);
assert.deepEqual(data.posthoc, ["both1"]);
console.log(
  "41 conditions × 14 rules and 136 worked examples match the pinned replay",
);
async function run() {
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch {
    chromium = require("playwright-core").chromium;
  }
  const browser = await chromium.launch({
    executablePath: process.env.OW_CHROMIUM || undefined,
  });
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" }),
      requests = [],
      errors = [],
      url = pathToFileURL(file).href;
    page.on("request", (r) => requests.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(5000);
    await page.goto(url);
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate((records) => {
        const el = (id) => document.getElementById(id),
          fmt = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 2 });
        const eq = (a, b) => {
          if (a !== b) throw Error(innerWidth + "px · " + a + " != " + b);
        };
        const text = (id, s) => eq(el(id).textContent, s);
        function set(id, value, evt = "change") {
          el(id).value = value;
          el(id).dispatchEvent(new Event(evt));
        }
        function fit() {
          eq(document.documentElement.scrollWidth, innerWidth);
          for (const item of document.querySelectorAll(
            "button,select,.values div,.lead,.sku div",
          )) {
            if (item.clientWidth && item.scrollWidth > item.clientWidth + 1)
              throw Error(
                innerWidth + "px overflow: " + item.outerHTML.slice(0, 140),
              );
          }
        }
        function selected(group, key) {
          const [n, full, min, t, late, miss, blocked, checks, logs, wakes] =
            group[key];
          text("checks", fmt(checks / n) + "회");
          text("logs", fmt(logs / n) + "회");
          text("wakes", fmt(wakes / n) + "회");
          text("hits", fmt(t / n) + " / 7");
          eq(
            el("rows").querySelector('[aria-pressed="true"]').dataset.key,
            key,
          );
          eq(
            el("costs").textContent.includes(
              "늦음 " +
                fmt(late / n) +
                "건 · 놓침 " +
                fmt(miss / n) +
                "건 · 선택 후 거절 " +
                fmt(blocked / n) +
                "건",
            ),
            true,
          );
          eq(
            el("risk").textContent.includes(
              full === n ? "모든 조합이" : "7건 중 " + min + "건",
            ),
            true,
          );
        }
        function all(group, fee = 1) {
          set("factor", fee, "input");
          eq(el("rows").children.length, 14);
          let best = Infinity;
          for (const button of el("rows").children) {
            const g = group[button.dataset.key],
              cost = (g[7] + fee * g[8]) / g[0];
            if (g[1] === g[0]) best = Math.min(best, cost);
            eq(button.children[1].textContent, fmt(g[1]) + " / " + fmt(g[0]));
            eq(button.lastChild.lastChild.textContent, fmt(cost));
            const bars = [...button.querySelectorAll("i")].map((n) =>
              parseFloat(n.style.width),
            );
            eq(bars[0] + bars[1] <= 100.001, true);
          }
          eq(el("best").textContent.endsWith("(" + fmt(best) + ")"), true);
        }
        const selectRule = (k) =>
          el("rows")
            .querySelector('[data-key="' + k + '"]')
            .click();
        el("reset").click();
        document.querySelector("details").open = true;
        selected(records.replay.lost[4], "both2");
        text("checks", "101.75회");
        eq(el("tradeoff").textContent.includes("2.17"), true);
        text("wakes", "43회");
        eq(el("best").textContent.includes("결합 2초 (143.75)"), true);
        fit();
        el("more").click();
        for (const [mode, groups] of Object.entries(records.replay)) {
          set("mode", mode);
          for (const n of [0, 1, 2, 3, 5, 6, 7, 8, 4]) {
            set("coverage", n);
            eq(el("example").hidden, n !== 4);
            all(groups[n], n === 4 ? 1 : 0.25 * n);
            if (n === 4 || n === 0 || n === 8) fit();
          }
          for (const [name, cases] of Object.entries(records.example[mode])) {
            selectRule(name);
            selected(groups[4], name);
            eq(el("phase").options.length, cases.length);
            for (const [phase, rows] of cases.entries()) {
              set("phase", phase);
              rows.forEach(([time, label], i) => {
                const card = el("sku").children[i];
                eq(card.className, label);
                eq(
                  card.firstChild.textContent,
                  "ABCDEFGH"[i] + " " + (time === null ? "–" : time + "초"),
                );
              });
            }
          }
          fit();
        }
        set("mode", "lost");
        set("factor", 2.25, "input");
        eq(el("best").textContent.includes("전수 2초 (193)"), true);
        for (const key of ["stress", "1", "2", "3", "4"]) {
          const g =
            key === "stress" ? records.stress : records.width[Number(key) - 1];
          set("source", key);
          eq(el("coverage").disabled, true);
          eq(el("mode").disabled, true);
          eq(el("example").hidden, true);
          all(g, 1);
          selectRule("both2");
          selected(g, "both2");
          fit();
          if (key === "1") {
            eq(el("best").textContent.includes("결합 1초 *"), true);
            all(g, 5);
            eq(el("best").textContent.includes("전수 1초"), true);
          }
        }
        el("reset").click();
        eq(el("coverage").disabled, false);
        fit();
      }, records);
      console.log(width, "OK");
    }
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
