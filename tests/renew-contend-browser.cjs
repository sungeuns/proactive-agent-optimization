"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-contend.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-contend.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "8e5c3549c8d34a147e3368774c75518b23bcaf1ce3fd21de7801d04952447828",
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
assert.deepEqual(records.rows, data.raw.rows);
assert.equal(records.rows.length, 39);
for (const key of ["analysis", "by_group", "exploratory"])
  assert.deepEqual(records[key], data[key]);
for (const [i, r] of records.rows.entries()) {
  const a = records.analysis[i];
  assert.equal(a.j, i);
  const complete = r.settled.ledger.flatMap(([qa, qb], k) =>
    qa === r.orders[k].split("A").length - 1 &&
    qb === r.orders[k].split("B").length - 1
      ? [k]
      : [],
  );
  assert.deepEqual(complete, a.granted);
  if (i < 36) {
    const t = r.guests.map((g) => g.attempt.start);
    const end = r.guests.map((g) => g.attempt.end);
    assert.equal(a.spread_us, Math.max(...t) - Math.min(...t));
    assert.equal(a.overlap_us, Math.min(...end) - Math.max(...t));
    assert.equal(
      a.retry,
      r.guests.findIndex((g) => g.attempt.result !== "ok"),
    );
    assert.deepEqual(r.retried.ledger, r.settled.ledger);
    assert.equal(r.again.result, "ok");
    assert.equal(r.restored.ledger.filter((l) => l.some(Boolean)).length, 1);
  } else {
    assert.deepEqual(r.during.ledger, r.waiting.ledger);
    assert.equal(r.waiting.ledger[0][0], 1);
    assert.equal(r.settled.ledger[0][0], 0);
    assert.equal(r.retried.ledger[1][0], 1);
    assert.equal(
      r.guests[0].attempt.resume - r.guests[0].attempt.queries[1][1],
      a.pause_us,
    );
  }
}
console.log("36 races, 3 paused controls, 12 replay scenarios OK");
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
          set = (id, value) => {
            el(id).value = value;
            el(id).dispatchEvent(new Event("change"));
          },
          eq = (a, b) => {
            if (a !== b) throw Error(innerWidth + " " + a + " != " + b);
          },
          show = (id, val) => eq(el(id).textContent, val);
        const fit = () => eq(document.documentElement.scrollWidth, innerWidth);
        const ms = (n) => (n / 1000).toFixed(3) + " ms";
        const tab = (i) => {
          el("tabs").children[i].click();
          for (const [j, name] of ["race", "pause", "policy"].entries()) {
            eq(el(name).hidden, i !== j);
            eq(
              el("tabs").children[j].getAttribute("aria-pressed"),
              String(i === j),
            );
          }
        };
        function ledger(id, stock, book) {
          for (const [i, qty] of stock.entries()) {
            const box = el(id).children[i],
              held = book.reduce((n, item) => n + item[i], 0);
            eq(box.querySelectorAll(".taken").length, held);
            eq(box.querySelectorAll(".free").length, qty - held);
            eq(box.lastElementChild.textContent, "여유 " + (qty - held) + "개");
          }
        }
        document.querySelector("details").open = true;
        tab(0);
        for (const [j, r] of records.rows.slice(0, 36).entries()) {
          const a = records.analysis[j];
          set("group", a.group);
          set("round", Math.floor(j / 6));
          show(
            "spread",
            "시작 편차 " +
              ms(a.spread_us) +
              " · 네 호출 공통 구간 " +
              ms(a.overlap_us),
          );
          eq(el("lanes").querySelectorAll(".success").length, a.granted.length);
          const t = Math.min(...r.guests.map((g) => g.attempt.start)),
            span = Math.max(...r.guests.map((g) => g.attempt.end)) - t;
          show("end", ms(span));
          for (const [i, g] of r.guests.entries()) {
            const lane = el("lanes").children[i],
              bar = lane.querySelector("i");
            eq(lane.classList.contains("success"), g.attempt.result === "ok");
            eq(
              Math.abs(
                parseFloat(bar.style.left) -
                  (100 * (g.attempt.start - t)) / span,
              ) < 0.001,
              true,
            );
            eq(
              Math.abs(
                parseFloat(bar.style.width) -
                  (100 * (g.attempt.end - g.attempt.start)) / span,
              ) < 0.001,
              true,
            );
          }
          for (const [k, stage] of [
            "settled",
            "retried",
            "released",
            "restored",
          ].entries()) {
            el("phase").children[k].click();
            const book = k === 2 ? r.orders.map(() => [0, 0]) : r[stage].ledger;
            ledger("units", r.stock, book);
            const owners = book.flatMap((x, i) =>
              x.some(Boolean) ? [i + 1 + "번"] : [],
            );
            show(
              "held",
              owners.length ? owners.join(" · ") + " 보류 중" : "보류 없음",
            );
            fit();
          }
        }
        tab(1);
        for (const [n, r] of records.rows.slice(36).entries()) {
          set("test", n);
          eq(el("prev").disabled, true);
          for (const [i, key] of [
            "blocked",
            "during",
            "waiting",
            "settled",
            "retried",
          ].entries()) {
            if (i) el("next").click();
            eq(el("step").children[i].getAttribute("aria-pressed"), "true");
            eq(
              el("duration").textContent.includes(
                ms(records.analysis[n + 36].pause_us),
              ),
              true,
            );
            ledger("allocation", r.stock, r[key].ledger);
            fit();
          }
          eq(el("next").disabled, true);
          el("prev").click();
          ledger("allocation", r.stock, r.settled.ledger);
          el("step").children[1].click();
          ledger("allocation", r.stock, r.during.ledger);
        }
        tab(2);
        for (const [stage, methods] of Object.entries(records.exploratory)) {
          set("when", stage);
          for (const [key, p] of Object.entries(methods)) {
            set("rule", key);
            show("calls", p.would_attempt + " / " + p.total);
            show("fails", p.would_fail + "건");
            show("misses", p.would_miss + "건");
            fit();
          }
        }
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
