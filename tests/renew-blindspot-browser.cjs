"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-blindspot.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-blindspot.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "87d1e74c25437edb7a8b6f40f514666cbecfc49facf5ed4950321d2e8a6ce86a",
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
for (const key of ["example", "results", "runs"])
  assert.deepEqual(records[key], data[key]);
assert.equal(data.runs, 1728);
assert.deepEqual(data.posthoc, ["recent", "recentstock", "drop"]);
let scenarios = 0;
for (const [source, caps] of Object.entries(data.results)) {
  for (const [cap, methods] of Object.entries(caps)) {
    for (const [key, s] of Object.entries(methods)) {
      assert.equal(s.hits, s.early + s.later);
      assert.equal(s.hits, s.stock + s.fare);
      assert.equal(s.hits + s.over + s.rejects, s.tries);
      assert.ok(
        s.tries <= 144 * data.runs * (key === "unlimited" ? 8 : Number(cap)),
      );
      scenarios++;
    }
  }
  for (const [key, examples] of Object.entries(data.example[source])) {
    const seen = Array(8).fill(0);
    for (const [r, t, push, picked, hit, learned, ok] of examples) {
      const carts =
        data.raw[source === "primary" ? 0 : 1].rows[r * 10 + t].guest[0][1];
      const real = carts.reduce(
        (mask, entry, i) =>
          mask | (entry[0] === 201 && entry.at(-1) <= 100000 ? 1 << i : 0),
        0,
      );
      assert.equal(ok, real);
      assert.equal(hit, picked & real);
      assert.equal(picked & seen[r], 0);
      assert.ok(
        picked.toString(2).replaceAll("0", "").length <=
          (key === "unlimited" ? 8 : 2),
      );
      seen[r] |= hit;
    }
  }
}
assert.equal(scenarios, 156);
console.log(
  "156 budget comparisons and 52 SKU traces match the measured carts",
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
          if (a !== b) throw Error(innerWidth + "px " + a + " != " + b);
        };
        const show = (id, s) => eq(el(id).textContent, s);
        function set(id, value, evt = "change") {
          el(id).value = value;
          el(id).dispatchEvent(new Event(evt));
        }
        function fit() {
          eq(document.documentElement.scrollWidth, innerWidth);
          for (const n of document.querySelectorAll(
            "button,.values div,.lead,.sku div",
          )) {
            if (n.clientWidth && n.scrollWidth > n.clientWidth + 1)
              throw Error(
                innerWidth + "px overflow " + n.outerHTML.slice(0, 120),
              );
          }
        }
        const choose = (k) =>
          el("rows")
            .querySelector('[data-key="' + k + '"]')
            .click();
        el("reset").click();
        document.querySelector("details").open = true;
        show("hits", "82.01 / 96");
        fit();
        el("more").click();
        for (const [source, groups] of Object.entries(records.results)) {
          set("source", source);
          for (const [cap, group] of Object.entries(groups)) {
            set("cap", cap);
            eq(el("rows").children.length, 13);
            eq(el("example").hidden, cap !== "2");
            for (const metric of [
              "hits",
              "stock",
              "fare",
              "early",
              "later",
              "first",
            ]) {
              set("metric", metric);
              const d = ["hits", "first"].includes(metric) ? 96 : 48;
              show("denom", "발견 / " + d);
              for (const row of el("rows").children) {
                const s = group[row.dataset.key];
                eq(row.lastChild.textContent, fmt(s.tries / records.runs));
                eq(
                  row.children[1].lastChild.textContent,
                  fmt(s[metric] / records.runs),
                );
                eq(
                  Math.abs(
                    parseFloat(row.querySelector("i").style.width) -
                      (100 * s[metric]) / records.runs / d,
                  ) < 0.001,
                  true,
                );
              }
            }
            for (const [k, s] of Object.entries(group)) {
              choose(k);
              eq(
                el("rows").querySelector('[aria-pressed="true"]').dataset.key,
                k,
              );
              show("hits", fmt(s.hits / records.runs) + " / 96");
              show("stock", fmt(s.stock / records.runs) + " / 48");
              show("fare", fmt(s.fare / records.runs) + " / 48");
              show("lost", fmt(96 - s.hits / records.runs) + "건");
              if (cap === "2") {
                const trace = records.example[source][k];
                for (const i of [0, 5, 35, 36, 42, 71]) {
                  set("clock", i, "input");
                  const [r, t, _, picked, hit, learned, ok] = trace[i];
                  show("stamp", r + 1 + "회차 / " + t + "판");
                  const done = trace
                    .slice(9 * r, i)
                    .reduce((n, row) => n | row[4], 0);
                  for (let j = 0; j < 8; j++) {
                    const mask = 1 << j,
                      color =
                        done & mask
                          ? "closed"
                          : hit & mask
                            ? "hit"
                            : picked & mask
                              ? "closed"
                              : ok & mask
                                ? "miss"
                                : "closed";
                    eq(el("sku").children[j].className, color);
                  }
                }
                el("step").click();
                show("stamp", "5회차 / 1판");
              }
            }
            fit();
          }
        }
        el("reset").click();
        eq(el("example").hidden, false);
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
