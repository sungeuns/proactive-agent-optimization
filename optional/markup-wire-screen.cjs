"use strict";

// Compute every prefix directly from the HTTP response logs, independent of the UI export.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const base = "http://127.0.0.1:19000/proactive-agent-optimization/";
const files = [
  "markup-shape.ko.html",
  "markup.css",
  "pulse.svg",
  ...["shape", "theme", "wire"].flatMap((lab) =>
    [".css", ".js", "-data.js"].map((ext) => "markup-" + lab + ext),
  ),
];
const methods = ["full", "tag", "link", "fresh", "confirm"];
const views = [];
for (const run of ["first", "repeat"]) {
  const file = path.join(
    root,
    "results/measured",
    "markup-wire-" + run + ".json",
  );
  const data = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(data.run, run);
  for (const { name, phases } of data.cases) {
    const steps = phases.map(() => ({}));
    for (const id of methods) {
      let total = 0;
      phases.forEach((p, i) => {
        const requests = p.requests?.[id] ?? [];
        if (p.revoked) assert.equal(requests.length, 0);
        if (!i) assert(requests.length);
        for (const r of requests) {
          assert(Number.isSafeInteger(r.wire) && r.wire > 0);
          total += r.wire;
        }
        steps[i][id] = {
          bytes: total.toLocaleString("en-US") + " B",
          codes: requests.map((r) => String(r.status)),
        };
      });
    }
    views.push({ run, name, steps });
  }
}

async function inspect(page, width, lang) {
  await page.setViewportSize({ width, height: 920 });
  await page.goto(base + files[0] + "?lang=" + lang);
  await page.locator("#wireJump").click();
  assert.equal(new URL(page.url()).hash, "#wire");
  assert(await page.locator("#wire").isVisible());
  const longest = views
    .filter((v) => v.run === "repeat")
    .sort((a, b) => b.steps.length - a.steps.length)[0];
  assert(longest.steps.length >= 3);
  const check = async (selected) =>
    page.evaluate(
      ({ selected, methods }) => {
        const $ = (id) => document.getElementById("wire-" + id);
        function set(id, value, event = "change") {
          $(id).value = String(value);
          $(id).dispatchEvent(new Event(event, { bubbles: true }));
          if ($(id).value !== String(value))
            throw Error("Cannot select " + id + " " + value);
        }
        for (const { run, name, steps } of selected) {
          set("run", run);
          set("case", name);
          const slider = $("step");
          if (
            slider.type !== "range" ||
            Number(slider.min) !== 0 ||
            Number(slider.max) !== steps.length - 1 ||
            slider.valueAsNumber !== steps.length - 1
          )
            throw Error("Invalid range for " + name);
          for (const [i, step] of steps.entries()) {
            set("step", i, "input");
            const grid = $("grid").tBodies[0];
            if (
              grid.querySelectorAll("button[data-wire]").length !==
              methods.length
            )
              throw Error("Incomplete wire grid");
            for (const id of methods) {
              const key = [run, name, i, id].join(" ");
              const button = () =>
                $("grid").querySelector('tbody button[data-wire="' + id + '"]');
              const text = button()?.textContent.trim();
              if (
                !text ||
                !(text.match(/\d[\d,]* B/g) ?? []).includes(step[id].bytes)
              )
                throw Error(
                  key + " expected " + step[id].bytes + " saw " + text,
                );
              button().click();
              const pressed = $("grid").querySelectorAll(
                'button[aria-pressed="true"]',
              );
              if (
                pressed.length !== 1 ||
                pressed[0] !== button() ||
                $("choice").dataset.method !== id ||
                !$("detail").textContent.trim() ||
                !$("reason").textContent.trim()
              )
                throw Error("Missing method detail " + key);
              const lines = Array.from(
                $("log").querySelectorAll("li"),
                (li) => li.textContent,
              );
              const codes = step[id].codes;
              if (
                lines.length !== codes.length ||
                codes.some(
                  (code, j) => !new RegExp("\\b" + code + "\\b").test(lines[j]),
                )
              )
                throw Error(
                  "Unexpected HTTP log " + key + " " + JSON.stringify(lines),
                );
            }
          }
        }
      },
      { selected, methods },
    );
  if (width === 1280) await check(views);

  const el = (id) => page.locator("#wire-" + id);
  const totals = async (first, second) => {
    const numbers =
      (await el("estimate").textContent()).match(/[\d,]+ B/g) ?? [];
    assert.deepEqual(
      numbers,
      (first === second
        ? [first, second]
        : [first, second, Math.abs(first - second)]
      ).map((n) => n.toLocaleString("en-US") + " B"),
    );
  };
  const preset = async (name) => {
    const v = views.find((x) => x.name === name && x.run === "first");
    const codeCount = v.steps.filter(
      (step) => step.tag.codes[0] === "200",
    ).length;
    assert.equal(await el("ok").inputValue(), String(codeCount));
    assert.equal(
      await el("same").inputValue(),
      String(v.steps.length - codeCount),
    );
    const values = await el("inputs")
      .locator("input")
      .evaluateAll((nodes) => nodes.map((n) => n.valueAsNumber));
    const [ok, same, page, unchanged, plain, notice] = values;
    await totals(ok * page + same * unchanged, 2 * plain + 24 * notice);
    for (const [id, expected] of [
      ["tag", ok * page + same * unchanged],
      ["confirm", 2 * plain + 24 * notice],
    ]) {
      const actual = Number(v.steps.at(-1)[id].bytes.replace(/\D/g, ""));
      assert(Math.abs(expected - actual) <= 13);
    }
  };
  await preset("long");
  await el("dynamic").click();
  await preset("noise");
  await el("stable").click();
  await preset("long");
  for (const [field, value] of Object.entries({
    ok: 2,
    same: 3,
    tagged: 1500,
    short: 300,
    plain: 1450,
    small: 500,
  }))
    await el(field).fill(String(value));
  await totals(3900, 4900);
  await el("small").fill("250");
  await totals(3900, 3900);
  await el("small").fill("500");
  for (const bad of ["", "1", "2.2", "1000001"]) {
    await el("ok").fill(bad);
    assert(!/\d B/.test(await el("estimate").textContent()));
  }
  await el("ok").fill("5");
  await totals(8400, 6400);
  await el("run").selectOption(longest.run);
  await el("case").selectOption(longest.name);
  await el("step").press("Home");
  await el("step").press("ArrowRight");
  await el("grid").locator('button[data-wire="fresh"]').press("Enter");
  const fits = async () => {
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth === innerWidth,
      ),
      "Overflow at " + width,
    );
    assert.equal(await el("case").inputValue(), longest.name);
    assert.equal(await el("run").inputValue(), longest.run);
    assert.equal(await el("step").inputValue(), "1");
    assert.equal(await el("choice").getAttribute("data-method"), "fresh");
    const selected = el("grid").locator('button[aria-pressed="true"]');
    assert.equal(await selected.getAttribute("data-wire"), "fresh");
    assert(
      (await selected.textContent()).includes(longest.steps[1].fresh.bytes),
    );
    assert(await el("reason").isVisible());
  };
  assert.equal(await page.locator("html").getAttribute("lang"), lang);
  await fits();
  await page.locator("#language").click();
  await totals(8400, 6400);
  assert.equal(
    await page.locator("html").getAttribute("lang"),
    lang === "ko" ? "en" : "ko",
  );
  await fits();
}

async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(6500);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url().split("?")[0];
      const file = files.find((f) => base + f === url);
      if (!file || route.request().method() !== "GET") {
        errors.push(url);
        return route.abort();
      }
      return route.fulfill({ path: path.join(root, "docs", file) });
    });
    for (const width of [1280, 820, 390, 320])
      await inspect(page, width, width === 820 || width === 320 ? "en" : "ko");
    assert.deepEqual(errors, []);
    const count = views.reduce(
      (sum, v) => sum + v.steps.length * methods.length,
      0,
    );
    console.log(
      "Verified " +
        count +
        " cumulative HTTP totals and request logs, four widths and bilingual keyboard selection.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
