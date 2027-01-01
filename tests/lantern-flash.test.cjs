"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-flash.ko.html");
const html = fs.readFileSync(file, "utf8");
const scripts = [...html.matchAll(/<script[^>]*>(.*?)<\/script>/gs)].map(
  (m) => m[1],
);
const raw = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/lantern-route.json"),
    "utf8",
  ),
).rows;
const codes = [
  "04524",
  "63119",
  "63120",
  "63122",
  "63125",
  "63126",
  "63999",
  "64000",
];
const amounts = raw.map((row) =>
  codes.map((code) => {
    const sample = row.truth.find((record) => record[1].sample === code)[1];
    return Number(sample.cart.totals.total_price);
  }),
);
const drops = raw.flatMap((row, i) =>
  row.public[1][0].receipts.length ? [i + 1] : [],
);
const defaults = [2, 6, 13, 17];
const caps = [
  96000, 97000, 98000, 99000, 100000, 101000, 102000, 103000, 104000, 105000,
  99999, 100001,
];
const methods = ["route", "current", "pair"];

test("the offline comparison embeds only the measured codes, carts and public drop steps", () => {
  const digest = (s) =>
    "'sha256-" + createHash("sha256").update(s).digest("base64") + "'";
  const policy = html.match(
    /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/,
  )[1];
  const styles = [...html.matchAll(/<style>(.*?)<\/style>/gs)].map((m) => m[1]);
  assert.equal(styles.length, 1);
  assert.equal(scripts.length, 2);
  assert.deepEqual(policy.split(/;\s*/), [
    "default-src 'none'",
    "style-src " + digest(styles[0]),
    "script-src " + scripts.map(digest).join(" "),
    "connect-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
  ]);
  assert.doesNotMatch(html, /\s(?:src|href)="(?!#)/i);
  assert.match(html, /<script type="application\/json" id="plan">/);
  assert.equal(raw.length, 25);
  assert.equal(drops.length, 14);
  assert.deepEqual(JSON.parse(scripts[0]), { codes, totals: amounts, drops });
  for (const [i, row] of raw.entries()) {
    assert.equal(row.public[1][0].seq, i + 1);
    assert.equal(row.truth.length, 8);
  }
});

test("visible timing budget is computed from three real desktop traces", () => {
  const budgets = JSON.parse(
    scripts[1]
      .match(/const margins\s*=\s*(\[[\s\S]*?\]);/)[1]
      .replace(/,\s*\]/g, "]"),
  );
  for (const [i, name] of ["", "-repeat", "-warm"].entries()) {
    const doc = JSON.parse(
      fs.readFileSync(
        path.join(root, "results/measured/lantern-flash" + name + ".json"),
      ),
    );
    const margins = (doc.record ?? doc).rows.flatMap((r) =>
      Object.values(r.screens).map(([, points]) => {
        const index = points.findIndex(([, k]) => k.endsWith("exact"));
        assert.ok(index >= 0);
        const clear = points.slice(index).find(([, k]) => k === "blank")[2];
        return Math.min(r.edit[0] + 5000, r.notice[1].expires) - clear;
      }),
    );
    assert.deepEqual(budgets[i].slice().sort(), margins.sort());
  }
});

// Recover a postcode's own history from the independent carts. A loss in a
// different region can interrupt a full stream, even when its price is steady.
function reference(code, cap, lost) {
  const prices = amounts.map((row) => row[codes.indexOf(code)]);
  const missing = new Set(lost);
  const firstGap = Math.min(...lost);
  const received = [prices[0]];
  const rows = prices.map((after, i) => {
    const before = prices[i - 1] ?? null,
      step = i + 1;
    const entry = before > cap && after <= cap;
    const heard = after < before && !missing.has(step);
    const previous = received.at(-1);
    if (heard) received.push(after);
    return {
      step,
      before,
      after,
      entry,
      lost: missing.has(step),
      route: step < firstGap && entry,
      current: heard && (after === cap || (after < cap && previous > cap)),
      pair: heard && entry,
    };
  });
  const eligible = rows.filter((row) => row.entry).length;
  const scores = {};
  for (const k of methods) {
    const candidates = rows.filter((r) => r[k]);
    const correct = candidates.filter((r) => r.entry).length;
    scores[k] = {
      correct,
      wrong: candidates.length - correct,
      missed: eligible - correct,
      candidates: candidates.length,
    };
  }
  return { rows, scores, eligible };
}

function model() {
  function element() {
    const children = new Map();
    return {
      dataset: {},
      append() {},
      replaceChildren() {},
      setAttribute() {},
      addEventListener() {},
      querySelector(key) {
        if (!children.has(key)) children.set(key, element());
        return children.get(key);
      },
    };
  }
  const document = element();
  document.createElement = element;
  document.getElementById = document.querySelector;
  document.getElementById("plan").textContent = scripts[0];
  const ctx = vm.createContext({ document });
  vm.runInContext(scripts[1], ctx, { timeout: 2000 });
  return ctx.simulate;
}

test("all 96 watches with zero, single, multiple and total loss across 25 prices", () => {
  const simulate = model();
  const totals = { route: 0, current: 0, pair: 0 };
  let wrong = 0;
  for (const code of codes)
    for (const cap of caps) {
      for (const lost of [
        [],
        ...drops.map((step) => [step]),
        defaults,
        drops,
      ]) {
        const observed = simulate(code, cap, lost),
          want = reference(code, cap, lost);
        assert.equal(observed.eligible, want.eligible);
        assert.equal(observed.rows.length, 25);
        assert.deepEqual(
          JSON.parse(JSON.stringify(observed.scores)),
          want.scores,
        );
        for (const [i, row] of want.rows.entries())
          for (const k of Object.keys(row))
            assert.equal(observed.rows[i][k], row[k]);
        if (!lost.length)
          for (const method of methods)
            totals[method] += observed.scores[method].correct;
        wrong += observed.scores.current.wrong;
      }
    }
  assert.deepEqual(totals, { route: 250, current: 117, pair: 250 });
  assert.ok(wrong > 0);
  assert.throws(() => simulate("4524", 100000, []));
  assert.throws(() => simulate("04524", 0, []));
  assert.throws(() => simulate("63122", 100000, [5]));
});

if (process.env.LANTERN_FLASH_BROWSER === "1")
  test("offline phone and desktop controls keep the three loss policies in sync", async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        hasTouch: true,
        serviceWorkers: "block",
      });
      const requests = [],
        errors = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      const url = pathToFileURL(file).href;
      await page.goto(url);
      for (const [lag, counts] of [
        [0, [11, 15, 15]],
        [300, [11, 11, 15]],
        [600, [11, 11, 11]],
        [1000, [0, 0, 0]],
      ]) {
        await page.locator("#lag").fill(String(lag));
        assert.deepEqual(
          await page.locator(".timingrow b").allTextContents(),
          counts.map((n) => n + " / 15"),
        );
      }
      await page.locator("#lag").press("Home");
      const check = async (code, cap, lost) => {
        const actual = await page.evaluate(() => {
          const one = (s) => document.querySelector(s);
          const all = (s) => Array.from(document.querySelectorAll(s));
          const score = Object.fromEntries(
            all("[data-method]").map((el) => {
              const { method, ...fields } = el.dataset;
              return [
                method,
                Object.fromEntries(
                  Object.entries(fields).map(([key, n]) => [key, Number(n)]),
                ),
              ];
            }),
          );
          const rows = all("#rows tr").map((el) => {
            const { step, before, after, ...fields } = el.dataset;
            return {
              step: +step,
              before: before === "" ? null : +before,
              after: +after,
              ...Object.fromEntries(
                Object.entries(fields).map(([k, v]) => [k, JSON.parse(v)]),
              ),
            };
          });
          return {
            width: document.documentElement.scrollWidth,
            viewport: innerWidth,
            score,
            rows,
            eligible: parseInt(one("#eligible").textContent, 10),
            lost: +one("#lostCount").textContent,
            code: one("#code").value,
            cap: +one("#cap").value,
            buttons: all("#drops button").map((el) => [
              +el.dataset.step,
              el.dataset.lost,
              el.getAttribute("aria-pressed"),
            ]),
            error: one("#error").textContent,
            insight: one("#insight").textContent,
          };
        });
        const want = reference(code, cap, lost);
        assert.equal(actual.width, actual.viewport);
        assert.equal(actual.error, "");
        assert.equal(actual.code, code);
        assert.equal(actual.cap, cap);
        assert.deepEqual(actual.score, want.scores);
        assert.deepEqual(actual.rows, want.rows);
        assert.equal(actual.eligible, want.eligible);
        assert.equal(actual.lost, lost.length);
        assert.deepEqual(
          actual.buttons,
          drops.map((step) => [
            step,
            String(lost.includes(step)),
            String(lost.includes(step)),
          ]),
        );
        assert.ok(actual.insight.length > 0);
      };
      for (const width of [1120, 375, 320]) {
        await page.setViewportSize({ width, height: 920 });
        const press = (selector) =>
          width === 1120
            ? page.locator(selector).click()
            : page.locator(selector).tap();
        await check("63122", 100000, defaults);
        await press("#recover");
        await check("63122", 100000, []);
        await page.selectOption("#code", "04524");
        await page.locator('#drops [data-step="2"]').press("Space");
        await check("04524", 100000, [2]);
        await press('#drops [data-step="2"]');
        await page.fill("#cap", "99999");
        await check("04524", 99999, []);
        for (const step of drops)
          await press('#drops [data-step="' + step + '"]');
        await check("04524", 99999, drops);
        for (const bad of ["", "0", "-1", "100,000", "1e5", "9999999999999"]) {
          await page.fill("#cap", bad);
          assert.equal(await page.getAttribute("#cap", "aria-invalid"), "true");
          assert.equal(await page.locator("#rows tr").count(), 0);
          assert.ok(await page.textContent("#error"));
          assert.equal(
            await page.locator('[data-method][data-correct=""]').count(),
            3,
          );
        }
        await page.fill("#cap", "999999999999");
        await check("04524", 999999999999, drops);
        await press("#reset");
        await check("63122", 100000, defaults);
      }
      assert.deepEqual(requests, [url]);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
