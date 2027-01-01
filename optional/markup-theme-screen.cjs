"use strict";
// Compare the static UI with the raw WooCommerce and inbox ledgers, not its projection.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const base = "http://127.0.0.1:19000/proactive-agent-optimization/";
const files = [
  "markup-shape.ko.html",
  "markup.css",
  "markup-shape.css",
  "markup-shape.js",
  "markup-shape-data.js",
  "markup-theme.css",
  "markup-theme.js",
  "markup-theme-data.js",
  "markup-wire.css",
  "markup-wire.js",
  "markup-wire-data.js",
  "pulse.svg",
];
const themes = [
  "ipsum",
  "twentytwentythree",
  "twentytwentyfour",
  "twentytwentyfive",
];
const primary = [
  "short-sale",
  "long-sale",
  "brief-sale",
  "long-postage",
  "brief-postage",
];
const filters = {
  all: primary,
  sale: ["long-sale", "brief-sale"],
  postage: ["long-postage", "brief-postage"],
  "short-sale": ["short-sale"],
  never: ["never"],
  revoke: ["revoke"],
  expiry: ["expiry"],
  stale: ["stale"],
};
const methods = ["markdown", "hermes"].flatMap((mode) =>
  Array.from("ABFD", (arm) => mode + arm),
);
const traces = {};
const sizes = {};
for (const theme of themes)
  for (const run of ["first", "repeat"]) {
    const file = "markup-theme-" + theme + "-" + run + ".json";
    const data = JSON.parse(
      readFileSync(path.join(root, "results/measured", file), "utf8"),
    );
    assert.equal(data.theme, theme);
    assert.equal(data.run, run);
    assert.equal(data.end, 3000000);
    assert.equal(data.limit, 100000);
    for (const { name, phases } of data.cases) {
      const key = [theme, run, name].join("|");
      assert(!Object.hasOwn(traces, key));
      assert.equal(phases.length, 3);
      traces[key] = {};
      sizes[key] = phases.filter((p) => !p.revoked).map((p) => p.bytes);
      for (const method of methods) {
        traces[key][method] = phases.map((p, i) => {
          const message = p.messages[method],
            card = p.rows[method];
          return Boolean(
            i &&
            !p.revoked &&
            p.accepted &&
            p.received < data.end &&
            p.ack < data.end &&
            p.probe.total <= data.limit &&
            p.carts[method]?.total === p.probe.total &&
            message?.sku === p.probe.sku &&
            message.total === p.probe.total &&
            card?.visible &&
            card.text === p.probe.sku + " " + p.probe.total,
          );
        });
      }
    }
  }
assert.equal(Object.keys(traces).length, 72);

function selected(theme, event) {
  return (theme === "all" ? themes : [theme]).flatMap((t) =>
    ["first", "repeat"].flatMap((r) =>
      filters[event].map((name) => [t, r, name].join("|")),
    ),
  );
}

async function inspect(page, width, en) {
  await page.setViewportSize({ width, height: 920 });
  await page.goto(base + files[0] + (en ? "?lang=en" : ""));
  const el = (id) => page.locator("#" + id);
  const fits = async () =>
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth === innerWidth,
      ),
      "Overflow at " + width,
    );
  assert.equal(
    await page.locator("html").getAttribute("lang"),
    en ? "en" : "ko",
  );
  await el("themeJump").click();
  assert.equal(new URL(page.url()).hash, "#themes");
  assert(await el("themes").isVisible());
  await fits();

  // Exercise all filtered tables in each viewport. Verify every phase once
  // on the all-theme view, avoiding duplicate replays of the matched subsets.
  const views = await page.evaluate(
    ({ themes, filters, methods, full }) => {
      const $ = (id) => document.getElementById(id);
      const select = (id, value) => {
        $(id).value = value;
        if ($(id).value !== value)
          throw Error("Missing selection " + id + " " + value);
        $(id).dispatchEvent(new Event("change", { bubbles: true }));
      };
      const result = [];
      for (const theme of ["all", ...themes]) {
        select("theme-filter", theme);
        for (const event of Object.keys(filters)) {
          select("event-filter", event);
          const keys = Array.from($("trace").options, (o) => o.value);
          const buttons = $("theme-grid").querySelectorAll(
            "button[data-method]",
          );
          if (buttons.length !== methods.length)
            throw Error("Incomplete matrix");
          const grid = Object.fromEntries(
            Array.from(buttons, (b) => [
              b.dataset.method,
              b.textContent.trim(),
            ]),
          );
          const replays = {};
          if (
            full &&
            theme === "all" &&
            !["sale", "postage", "short-sale"].includes(event)
          ) {
            for (const key of keys) {
              replays[key] = {};
              for (const method of methods) {
                $("theme-grid")
                  .querySelector('button[data-method="' + method + '"]')
                  .click();
                select("trace", key);
                const label = $("theme-choice").textContent.trim();
                const why = $("theme-why").textContent.trim();
                const pressed = $("theme-grid").querySelectorAll(
                  'button[aria-pressed="true"]',
                );
                if (
                  !label ||
                  !why ||
                  pressed.length !== 1 ||
                  pressed[0].dataset.method !== method
                )
                  throw Error(
                    "Selected method not reflected " + method + " " + key,
                  );
                const mode = method.startsWith("hermes")
                  ? /Hermes|헤르메스/i
                  : /OpenClaw|Markdown|마크다운/i;
                const arm = new RegExp(
                  "(^|[^a-zA-Z])" + method.at(-1) + "([^a-zA-Z]|$)",
                );
                if (!mode.test(label) || !arm.test(label))
                  throw Error("Unexpected choice " + method + " " + label);
                const steps = $("theme-steps").querySelectorAll("li");
                replays[key][method] = Array.from(steps, (s) =>
                  s.classList.contains("hit"),
                );
              }
            }
          }
          result.push({
            theme,
            event,
            keys,
            grid,
            replays,
            weight: $("theme-weight").textContent,
          });
        }
      }
      return result;
    },
    { themes, filters, methods, full: width === 1280 },
  );
  const checked = new Set();
  for (const { theme, event, keys, grid, replays, weight } of views) {
    const expected = selected(theme, event);
    for (const arm of ["F", "D"]) {
      const total = expected
        .flatMap((k) => sizes[k])
        .reduce((sum, bytes) => sum + bytes[arm], 0);
      assert(
        weight.includes(arm + " " + total.toLocaleString("en-US") + " B"),
        weight,
      );
    }
    assert.deepEqual(keys.sort(), expected.sort(), theme + " " + event);
    for (const method of methods) {
      const n = expected.filter((key) =>
        traces[key][method].some(Boolean),
      ).length;
      assert.equal(
        grid[method],
        n + "/" + expected.length,
        [theme, event, method].join(" "),
      );
    }
    for (const [key, replay] of Object.entries(replays)) {
      assert.deepEqual(replay, traces[key], key);
      checked.add(key);
    }
  }
  if (width === 1280) assert.equal(checked.size, 72);

  const theme = "twentytwentyfour",
    event = "stale",
    trace = theme + "|repeat|" + event;
  await el("theme-filter").selectOption(theme);
  await el("event-filter").selectOption(event);
  await el("trace").selectOption(trace);
  const button = (key) =>
    el("theme-grid").locator('button[data-method="' + key + '"]');
  await button("hermesB").click();
  const before = await el("theme-why").textContent();
  await button("hermesD").press("Enter");
  assert.notEqual(await el("theme-why").textContent(), before);
  await fits();
  await el("language").click();
  assert.equal(
    await page.locator("html").getAttribute("lang"),
    en ? "ko" : "en",
  );
  for (const [id, value] of [
    ["theme-filter", theme],
    ["event-filter", event],
    ["trace", trace],
  ])
    assert.equal(await el(id).inputValue(), value);
  assert.equal(
    await el("theme-grid")
      .locator('button[aria-pressed="true"]')
      .getAttribute("data-method"),
    "hermesD",
  );
  assert.deepEqual(
    await el("theme-steps")
      .locator("li")
      .evaluateAll((nodes) => nodes.map((n) => n.classList.contains("hit"))),
    traces[trace].hermesD,
  );
  await fits();
}

async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  const errors = [];
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(6500);
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url().split("?")[0];
      const file = files.find((name) => base + name === url);
      if (!file || route.request().method() !== "GET") {
        errors.push(url);
        return route.abort();
      }
      const contentType = {
        html: "text/html; charset=utf-8",
        css: "text/css",
        js: "application/javascript; charset=utf-8",
        svg: "image/svg+xml",
      }[file.split(".").pop()];
      return route.fulfill({
        contentType,
        body: readFileSync(path.join(root, "docs", file)),
      });
    });
    for (const width of [1280, 820, 390, 320])
      await inspect(page, width, width === 820 || width === 320);
    assert.deepEqual(errors, []);
    console.log(
      "Verified 576 theme replays and 40 filtered tables at four widths, bilingual selection and local assets.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
