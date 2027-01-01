"use strict";

// Compare both translations directly with the independent WooCommerce ledgers.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const { createServer } = require("node:http");
const { once } = require("node:events");
const prefix = "/proactive-agent-optimization/";
let base;
const assets = [
  "markup-flight.ko.html",
  "pulse.svg",
  "markup.css",
  "markup-flight.css",
  "markup-queue.css",
  "markup-queue-data.js",
  "markup-queue.js",
  "markup-flight-data.js",
  "markup-flight.js",
  "downloads/offerwatch_flight.js",
  "markup-flight-arrivals.js",
];
const methods = ["solo", "join", "version", "batch"];
const names = [
  "postage",
  "price",
  "missed",
  "stable",
  "ended",
  "clear",
  "withdraw",
  "rush",
  "late",
  "never",
];
const data = ["first", "repeat"].flatMap((run) => {
  const file = path.join(
    root,
    "results/measured/markup-flight-" + run + ".json",
  );
  const proof = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(proof.run, run);
  assert.equal(proof.end, 3000000);
  assert.equal(proof.rows.length, names.length * methods.length);
  const total = (p) => p.unit + p.shipping;
  return proof.rows.map((r) => {
    assert.equal(r.offers.length, 24);
    assert(r.offers.every((p) => total(p) === total(r.offers[0])));
    return {
      run,
      name: r.name,
      method: r.method,
      old: total(r.old),
      overlap: r.release > 0,
      changed: r.changed,
      actual: r.probe.total,
      seen: total(r.offers[0]),
      reads: 1 + r.quotes.length,
      carts: r.carts.length,
      eligible: r.offers.filter(
        (_, i) =>
          !r.withdrawn.includes(i) &&
          r.probe.total <= (r.name === "rush" || i % 8 === 0 ? 100000 : 99999),
      ).length,
      hits:
        r.ack !== null && r.ack < proof.end
          ? r.screens.filter((s) => s.visible).length
          : 0,
      ready: Math.max(...r.received),
      done: r.done,
      receipt: r.receipt,
      ack: r.ack,
    };
  });
});
const trials = ["first", "repeat"].flatMap((run) => {
  const pathToFile = path.join(
    root,
    "results/measured/markup-flight-rush-" + run + ".json",
  );
  const measured = JSON.parse(readFileSync(pathToFile, "utf8"));
  assert.equal(measured.rows.length, 6);
  return measured.rows;
});
const rush = [4, 12, 24].map((size) => {
  const rows = trials.filter((r) => r.size === size);
  assert.equal(rows.length, 4);
  const groups = rows.flatMap((r) => r.groups);
  assert.equal(groups.length, 96 / size);
  const verified = groups.filter(
    (g) => g.ack !== null && g.ack < 3000000 && g.screens.length,
  );
  return {
    size,
    hits: verified.reduce((n, g) => n + g.screens.length, 0),
    first: verified.length ? Math.min(...verified.map((g) => g.ack)) : null,
  };
});

async function inspect(page, width, lang) {
  await page.setViewportSize({ width, height: 920 });
  await page.goto(base + assets[0] + "?lang=" + lang);
  const get = (id) => page.locator("#flight-" + id);
  assert.equal(await get("case").inputValue(), "missed");
  assert.equal(await get("run").inputValue(), "first");
  await get("run").selectOption("repeat");
  await get("case").selectOption("rush");
  await get("methods").locator('[data-method="batch"]').press("Enter");
  await page.locator("#language").click();
  assert.equal(
    await page.locator("html").getAttribute("lang"),
    lang === "ko" ? "en" : "ko",
  );
  assert.equal(await get("case").inputValue(), "rush");
  assert.equal(await get("run").inputValue(), "repeat");
  assert.equal(
    await get("methods")
      .locator('[aria-pressed="true"]')
      .getAttribute("data-method"),
    "batch",
  );
  const count = await page.evaluate(
    ({ data, names, methods, rush }) => {
      const el = (id) => document.getElementById("flight-" + id);
      const set = (id, key) => {
        el(id).value = key;
        if (el(id).value !== key) throw Error("Missing option " + key);
        el(id).dispatchEvent(new Event("change", { bubbles: true }));
      };
      const find = (parent, key) =>
        el(parent).querySelector('[data-method="' + key + '"]');
      const english = document.documentElement.lang === "en";
      const fields = (node, tag) =>
        Array.from(node.querySelectorAll(tag), (x) => x.textContent);
      const eq = (actual, expected, key) => {
        if (JSON.stringify(actual) !== JSON.stringify(expected))
          throw Error(JSON.stringify({ key, actual, expected }));
      };
      eq(el("case").options.length, names.length, "case options");
      for (const id of methods) {
        const rows = data.filter(
          (r) => r.method === id && names.slice(0, 4).includes(r.name),
        );
        eq(rows.length, 8, "primary");
        const sum = (key) => rows.reduce((n, r) => n + r[key], 0);
        eq(
          fields(find("score", id), "td"),
          [
            String(sum("reads")),
            String(sum("carts")),
            sum("hits") + "/" + sum("eligible"),
          ],
          id,
        );
      }
      const ms = (us) => (us === null ? "—" : us / 1000 + " ms");
      eq(el("groups").rows.length, 3, "group sizes");
      for (const { size, hits, first } of rush) {
        const row = el("groups").querySelector('[data-size="' + size + '"]');
        eq(fields(row, "td"), [hits + "/96", ms(first)], size);
        const bar = row.querySelector("progress");
        eq([bar.value, bar.max], [hits, 96], size);
      }
      const money = (n) =>
        english
          ? "₩" + n.toLocaleString("en-US")
          : n.toLocaleString("en-US") + "원";
      for (const r of data) {
        set("run", r.run);
        set("case", r.name);
        find("methods", r.method).click();
        const key = [
          r.run,
          r.name,
          r.method,
          document.documentElement.lang,
          innerWidth,
        ].join(" ");
        const card = find("results", r.method);
        eq(el("jump").hidden, r.name !== "rush", key);
        eq(card.getAttribute("aria-current"), "true", key);
        eq(
          el("results").querySelectorAll('[aria-current="true"]').length,
          1,
          key,
        );
        eq(
          fields(el("path"), "strong"),
          [r.old, r.actual, r.seen].map(money),
          key,
        );
        eq(
          el("hold").textContent.includes(english ? "pending" : "아직"),
          r.overlap,
          key,
        );
        eq(
          el("marker").textContent.includes(english ? "updated" : "갱신"),
          r.changed,
          key,
        );
        eq(
          el("agreement").parentElement.classList.contains("match"),
          r.actual === r.seen,
          key,
        );
        eq(
          fields(card, "dd"),
          [
            String(r.reads),
            String(r.carts),
            r.eligible
              ? r.hits + "/" + r.eligible
              : english
                ? "None due"
                : "대상 없음",
          ],
          key,
        );
        const text = fields(card, ".timing span");
        eq(
          text,
          [
            (english ? "Quotes " : "금액 ") + ms(r.ready),
            (english ? "Screen " : "표시 ") + ms(r.ack),
          ],
          key,
        );
        const bars = card.querySelectorAll("rect");
        eq(
          fields(card, ".timing small"),
          r.carts
            ? [
                (english ? "Cart decision " : "카트 판정 ") +
                  ms(r.done) +
                  (english ? " · Inbox " : " · 수신 ") +
                  ms(r.receipt),
              ]
            : [],
          key,
        );
        eq(bars.length, r.ack === null ? 4 : 5, key);
        const cutoff = parseFloat(bars[bars.length - 1].getAttribute("x"));
        for (const [bar, t] of [
          [bars[1], r.ready],
          [bars[3], r.ack],
        ]) {
          if (t !== null)
            eq(
              Math.round(
                (parseFloat(bar.getAttribute("width")) / cutoff) * 3000000,
              ),
              t,
              key,
            );
        }
        eq(document.documentElement.scrollWidth, innerWidth, key);
        for (const box of document.querySelectorAll(
          ".score, #flight-path li, #flight-methods button, .result, .metrics",
        )) {
          if (box.scrollWidth > box.clientWidth + 1)
            throw Error("Overflow " + key + " " + box.className);
        }
      }
      return data.length;
    },
    { data, names, methods, rush },
  );
  assert.equal(count, 80);
  return count;
}

async function arrivals(page) {
  const field = (id) => page.locator("#arrival-" + id);
  await field("demo").click();
  assert.equal(await field("reads").innerText(), "25 → 2 (12.50×)");
  assert.equal(await field("total").innerText(), "28 → 5 (5.60×)");
  await field("spread").click();
  assert.notEqual(await field("reads").innerText(), "25 → 2 (12.50×)");
  await field("times").fill("0 9.999\n10");
  await field("carts").fill("1");
  assert.equal(await field("reads").innerText(), "4 → 3 (1.33×)");
  assert.equal(await field("total").innerText(), "5 → 4 (1.25×)");
  await field("wait").fill("0");
  assert.equal(await field("reads").innerText(), "4 → 4 (1.00×)");
  await field("times").fill("private,email@example.invalid");
  assert(await field("error").isVisible());
  assert(await field("output").isHidden());
  const error = await field("error").innerText();
  await page.locator("#language").click();
  assert.notEqual(error, await field("error").innerText());
  assert.equal(
    await field("times").inputValue(),
    "private,email@example.invalid",
  );
  await field("demo").click();
  assert(await field("error").isHidden());
  assert.equal(await field("reads").innerText(), "25 → 2 (12.50×)");
  const download = page.waitForEvent("download");
  await page.locator("#flight-arrivals a[download]").click();
  const file = await download;
  assert.equal(file.suggestedFilename(), "offerwatch_flight.js");
  assert.deepEqual(
    readFileSync(await file.path()),
    readFileSync(path.join(root, "docs/downloads/offerwatch_flight.js")),
  );
  await file.delete();
}
async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  const server = createServer((req, res) => {
    const target = req.url.split("?")[0];
    const file = assets.find((asset) => prefix + asset === target);
    if (!file || req.method !== "GET") return res.writeHead(404).end();
    const types = {
      ".html": "text/html; charset=utf-8",
      ".css": "text/css",
      ".svg": "image/svg+xml",
      ".js": "text/javascript",
    };
    res.writeHead(200, { "Content-Type": types[path.extname(file)] });
    res.end(readFileSync(path.join(root, "docs", file)));
  });
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    base = "http://127.0.0.1:" + server.address().port + prefix;
    const page = await browser.newPage({
      serviceWorkers: "block",
      acceptDownloads: true,
    });
    page.setDefaultTimeout(6500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route("**/*", (route) => {
      const target = route.request().url().split("?")[0];
      const file = assets.find((asset) => base + asset === target);
      if (!file || route.request().method() !== "GET") {
        errors.push(target);
        return route.abort();
      }
      return route.continue();
    });
    let count = 0;
    for (const width of [1280, 820, 390, 320]) {
      for (const lang of ["ko", "en"])
        count += await inspect(page, width, lang);
    }
    await arrivals(page);
    assert.deepEqual(errors, []);
    console.log(
      "Verified bilingual price timelines, costs, on-time displays and timing bars in",
      count,
      "views.",
    );
  } finally {
    server.close();
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
