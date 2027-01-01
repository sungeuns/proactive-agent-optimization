"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const root = path.resolve(__dirname, "..");
const file = (k) =>
  path.resolve(root, "results/measured/catch-renew-offercheck-" + k + ".json");
const frozen = fs.readFileSync(file("woo"));
const hash = (b) => createHash("sha256").update(b).digest("hex");
const source = hash(frozen);
assert.equal(
  source,
  "3793d689660b96a8a287dc5651e0c69197cfe0f5db86b2353eab98e01af8b14a",
);
const pricebook = JSON.parse(frozen);
const names = ["unit", "words", "copy", "shared", "precise", "confirm"];
const cap = 277001;

async function trial(browser, index, delay) {
  const order = index ? [...names].reverse() : names;
  const page = await browser.newPage({
    offline: true,
    viewport: { width: 1100, height: 800 },
  });
  const errors = [];
  page.on("request", (r) => errors.push(r.url()));
  page.on("pageerror", (e) => errors.push(e.message));
  await page.setContent(
    '<!doctype html><html lang="ko"><meta charset="utf-8"><style>body{font:22px sans-serif;margin:24px} section{padding:15px;border-bottom:1px solid #ccc;height:48px}output{margin-left:20px;background:#dfefde;color:#173700}</style><header>A <b></b>원 · B <b></b>원 · <span></span></header><main></main></html>',
  );
  await page.evaluate((order) => {
    for (const name of order) {
      const card = document.createElement("section"),
        out = document.createElement("output");
      card.textContent = name;
      out.id = name;
      out.hidden = true;
      card.append(out);
      document.querySelector("main").append(card);
    }
    window.prior = {};
  }, order);
  const log = [];
  for (const row of pricebook.shops[index].rows) {
    const numeric =
      row.text === null
        ? null
        : Number(
            /^2개 합계 ([1-9][0-9]{0,2}(?:,[0-9]{3})*)원$/
              .exec(row.text)[1]
              .replaceAll(",", ""),
          );
    assert.equal(numeric, pricebook.plan[log.length][3]);
    const cart = row.carts[0];
    const r = await page.evaluate(
      async ({ order, row, cap, delay, numeric, cart }) => {
        const wait = (ms) =>
          new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
        const tick = () =>
          new Promise((resolve) => requestAnimationFrame(resolve));
        const cards = () => Array.from(document.querySelectorAll("output"));
        const visible = () => {
          const found = {};
          for (const el of cards()) {
            const rect = el.getBoundingClientRect();
            if (
              rect.width > 0 &&
              rect.height > 0 &&
              rect.left >= 0 &&
              rect.right <= innerWidth &&
              rect.top >= 0 &&
              rect.bottom <= innerHeight &&
              el.checkVisibility({
                opacityProperty: true,
                visibilityProperty: true,
              }) &&
              document.elementFromPoint(
                rect.x + rect.width / 2,
                rect.y + rect.height / 2,
              ) === el
            ) {
              found[el.id] = Number(el.textContent.replace(/[^0-9]/g, ""));
            }
          }
          return found;
        };
        const [a, b] = document.querySelectorAll("b");
        a.textContent = String(row.units[0]);
        b.textContent = String(row.units[1]);
        const label = document.querySelector("span");
        label.textContent = row.text ?? "";
        const start = performance.now(),
          elapsed = () => performance.now() - start;
        const close = () => {
          for (const el of cards()) {
            el.hidden = true;
            el.textContent = "";
          }
        };
        const timer = setTimeout(close, 450);
        await wait(delay);
        const at = elapsed();
        const single = Number(a.textContent) * 2;
        const priceB = Number(b.textContent);
        const match = /^2개 합계 ([1-9][0-9]{0,2}(?:,[0-9]{3})*)원$/.exec(
          label.textContent,
        );
        const words =
          (label.textContent === ""
            ? single
            : match
              ? Number(match[1].replaceAll(",", ""))
              : NaN) + priceB;
        const totals = {
          unit: single + priceB,
          words,
          copy: (numeric ?? single) + priceB,
          shared: cart.lines.reduce((s, l) => s + l[2], 0),
          precise: cart.raw.reduce(
            (s, [precision, raw], i) =>
              s + (raw * cart.lines[i][0]) / 10 ** precision,
            0,
          ),
          confirm: words,
        };
        const attempted = {};
        for (const name of order) {
          const total = totals[name];
          const hit = window.prior[name] > cap && total <= cap;
          window.prior[name] = total;
          const permit = hit && (name !== "confirm" || totals.shared <= cap);
          if (!permit) continue;
          const amount = name === "confirm" ? totals.shared : total;
          attempted[name] = amount;
          if (elapsed() >= 350) continue;
          const el = document.getElementById(name);
          el.textContent = amount.toLocaleString("ko-KR") + "원";
          el.hidden = false;
        }
        await tick();
        await tick();
        const seen = visible(),
          sample = elapsed(),
          foreground = document.visibilityState;
        await wait(540 - elapsed());
        const after = visible(),
          post = elapsed();
        clearTimeout(timer);
        close();
        return { at, sample, post, totals, attempted, seen, after, foreground };
      },
      {
        order,
        row: { units: row.units, text: row.text },
        cap,
        delay,
        numeric,
        cart: { lines: cart.lines, raw: cart.raw },
      },
    );
    log.push(r);
  }
  await page.close();
  assert.deepEqual(errors, []);
  return { index, delay, log };
}
async function record() {
  const browser = await require("playwright").chromium.launch();
  try {
    const runs = [];
    for (const [i, d] of [
      [0, 0],
      [0, 300],
      [1, 300],
      [1, 0],
    ]) {
      runs.push(await trial(browser, i, d));
      console.log("finished", i, d);
    }
    const result = {
      source,
      script: hash(fs.readFileSync(__filename)),
      version: browser.version(),
      cap,
      runs,
    };
    fs.writeFileSync(file("display-checked"), JSON.stringify(result) + "\n", {
      flag: "wx",
    });
  } finally {
    await browser.close();
  }
}
assert.deepEqual(process.argv.slice(2), ["--record"]);
record().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
