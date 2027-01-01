"use strict";

// Verify the public rendering against the original request ledgers, without
// importing the projected site data or sharing its calculation code.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const base = "http://127.0.0.1:19000/proactive-agent-optimization/";
const files = [
  "markup-origin.ko.html",
  "pulse.svg",
  "markup.css",
  "markup-origin.css",
  "markup-origin.js",
  "markup-origin-data.js",
];
const lanes = ["full", "tag", "fresh", "copy", "direct", "source"];
const modes = ["both", "responses"];
const bytes = (n) => n.toLocaleString("en-US") + " B";

function readTrials(run) {
  const file = path.join(
    root,
    "results/measured",
    "markup-origin-" + run + ".json",
  );
  const data = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(data.run, run);
  assert.equal(data.cases.length, 14);
  assert.equal(new Set(data.cases.map((c) => c.name)).size, 14);
  return data.cases.map(({ name, phases }) => {
    const steps = phases.map(() => ({}));
    for (const id of lanes) {
      let sent = 0,
        received = 0;
      phases.forEach((phase, index) => {
        const requests = phase.requests[id] ?? [];
        assert.equal(requests.length === 0, phase.revoked);
        for (const r of requests) {
          assert(Number.isSafeInteger(r.wire) && r.wire > 0);
          assert(Number.isSafeInteger(r.sentBytes) && r.sentBytes > 0);
          sent += r.sentBytes;
          received += r.wire;
        }
        steps[index][id] = {
          both: bytes(sent + received),
          responses: bytes(received),
          traffic: [sent + received, received],
          codes: requests.map((r) => r.status),
        };
      });
    }
    return { run, name, steps };
  });
}
const trials = ["first", "repeat"].flatMap(readTrials);

async function checkTotals(page) {
  const checked = await page.evaluate(
    ({ lanes, modes, trials }) => {
      const get = (id) => document.getElementById("origin-" + id);
      const set = (id, value, type = "change") => {
        const field = get(id);
        field.value = String(value);
        field.dispatchEvent(new Event(type, { bubbles: true }));
        if (field.value !== String(value))
          throw Error("Unavailable selection " + id + " " + value);
      };
      let checked = 0;
      for (const mode of modes) {
        set("count", mode);
        for (const { run, name, steps } of trials) {
          set("run", run);
          set("case", name);
          const slider = get("step");
          if (
            slider.type !== "range" ||
            slider.min !== "0" ||
            Number(slider.max) !== steps.length - 1 ||
            slider.valueAsNumber !== steps.length - 1
          )
            throw Error("Wrong step bounds or starting position for " + name);
          for (const [i, step] of steps.entries()) {
            set("step", i, "input");
            const grid = get("grid");
            if (
              grid.querySelectorAll("tbody button[data-lane]").length !==
              lanes.length
            )
              throw Error("Incomplete HTTP methods");
            for (const id of lanes) {
              const key = [run, name, mode, i, id].join(" ");
              const button = () =>
                grid.querySelector('tbody button[data-lane="' + id + '"]');
              const text = button()?.textContent ?? "";
              const expected = step[id][mode];
              if (!(text.match(/\d[\d,]* B/g) ?? []).includes(expected))
                throw Error(key + " expected " + expected + " saw " + text);
              button().click();
              const forMode = (which) =>
                step[which].traffic[modes.indexOf(mode)];
              const shares = ["full", "tag"].map(
                (which) =>
                  ((100 * forMode(id)) / forMode(which)).toFixed(2) + "%",
              );
              if (
                (get("share").textContent.match(/\d+\.\d+%/g) || []).join() !==
                shares.join()
              )
                throw Error("Wrong traffic proportions " + key);
              const selected = grid.querySelectorAll(
                'button[aria-pressed="true"]',
              );
              if (
                selected.length !== 1 ||
                selected[0] !== button() ||
                get("choice").dataset.method !== id ||
                !get("detail").textContent.trim() ||
                !get("why").textContent.trim()
              )
                throw Error("Wrong method details " + key);
              const lines = Array.from(
                get("log").querySelectorAll("li"),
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
                  key + " unexpected HTTP log " + JSON.stringify(lines),
                );
              checked++;
            }
          }
        }
      }
      return checked;
    },
    { lanes, modes, trials },
  );
  assert.equal(
    checked,
    trials.reduce(
      (n, row) => n + row.steps.length * lanes.length * modes.length,
      0,
    ),
  );
  console.log("Verified cumulative HTTP totals and step logs", checked);
}

async function checkProfiles(page) {
  const read = (kind) =>
    JSON.parse(
      readFileSync(
        path.join(root, "results/measured", "markup-origin-" + kind + ".json"),
        "utf8",
      ),
    );
  const stable = read("first").cases.find((c) => c.name === "stable").phases;
  const h2 = read("h2").profiles;
  const profiles = [
    "single",
    "all",
    "default-continuous",
    "default-restart",
    "zero-continuous",
    "zero-restart",
  ];
  const selector = page.locator("#origin-profile");
  assert.equal(await selector.locator("option").count(), profiles.length);
  for (const mode of profiles) {
    await selector.selectOption(mode);
    const [table, session] = mode.split("-");
    const values = ["direct", "source"].map((id) => {
      if (session) {
        const { request, response } = h2[table][session][id];
        return [request, response];
      }
      const visits = mode === "single" ? [stable[2]] : stable.slice(1);
      const traffic = visits.flatMap((v) => v.requests[id]);
      return ["sentBytes", "wire"].map((k) =>
        traffic.reduce((n, r) => n + r[k], 0),
      );
    });
    const max = Math.max(...values.map(([a, b]) => a + b));
    const bars = page.locator("#origin-bars article");
    assert.equal(await bars.count(), 2);
    for (const [i, [up, down]] of values.entries()) {
      const bar = bars.nth(i);
      assert.equal(
        await bar.locator("span").textContent(),
        bytes(up) + " + " + bytes(down) + " = " + bytes(up + down),
      );
      assert.equal(
        await bar.locator("svg").getAttribute("viewBox"),
        "0 0 " + max + " 1",
      );
      assert.deepEqual(
        await bar
          .locator("rect")
          .evaluateAll((rects) =>
            rects.map((r) => [+r.getAttribute("x"), +r.getAttribute("width")]),
          ),
        [
          [0, up],
          [up, down],
        ],
      );
    }
    const extra = values[1][0] - values[0][0];
    const saved = values[0][1] - values[1][1];
    assert(extra > saved && saved > 0);
    assert.deepEqual(
      (await page.locator("#origin-verdict").textContent()).match(
        /\d[\d,]* B/g,
      ),
      [saved, extra, extra - saved].map(bytes),
    );
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth === innerWidth,
      ),
    );
  }
}

async function inspect(page, width, lang) {
  await page.setViewportSize({ width, height: 920 });
  await page.goto(base + files[0] + "?lang=" + lang);
  const el = (id) => page.locator("#origin-" + id);
  assert.equal(await el("count").inputValue(), "both");
  const longest = trials.find((v) => v.run === "repeat" && v.name === "stable");
  const fits = async () => {
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth === innerWidth,
      ),
      "Overflow at " + width,
    );
    const panes = el("pair").locator("[data-side]");
    assert.equal(await panes.count(), 2);
    for (const side of ["copy", "source"]) {
      const pane = el("pair").locator('[data-side="' + side + '"]');
      assert(await pane.isVisible());
      assert((await pane.innerText()).trim());
    }
    assert(await el("why").isVisible());
  };
  await fits();
  assert.equal(await el("score-copy").textContent(), "8/16");
  assert.equal(await el("score-source").textContent(), "16/16");
  await checkProfiles(page);
  if (width === 1280) await checkTotals(page);
  await el("run").selectOption(longest.run);
  await el("case").selectOption(longest.name);
  await el("count").selectOption("responses");
  await el("step").press("Home");
  await el("step").press("ArrowRight");
  await el("grid").locator('button[data-lane="source"]').press("Enter");
  const checkSelection = async (language) => {
    assert.equal(await page.locator("html").getAttribute("lang"), language);
    assert.equal(await el("case").inputValue(), longest.name);
    assert.equal(await el("run").inputValue(), longest.run);
    assert.equal(await el("step").inputValue(), "1");
    assert.equal(await el("count").inputValue(), "responses");
    assert.equal(await el("profile").inputValue(), "zero-restart");
    assert.equal(await el("choice").getAttribute("data-method"), "source");
    const selected = el("grid").locator('button[aria-pressed="true"]');
    assert.equal(await selected.getAttribute("data-lane"), "source");
    assert(
      (await selected.textContent()).includes(
        longest.steps[1].source.responses,
      ),
    );
    await fits();
  };
  await checkSelection(lang);
  await page.locator("#language").click();
  await checkSelection(lang === "ko" ? "en" : "ko");
  for (const name of ["postage", "missing", "revoke"]) {
    await el("case").selectOption(name);
    await fits();
  }
}

async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(6500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url().split("?")[0];
      const file = files.find((f) => url === base + f);
      if (!file || route.request().method() !== "GET") {
        errors.push(url);
        return route.abort();
      }
      return route.fulfill({ path: path.join(root, "docs", file) });
    });
    for (const width of [1280, 820, 390, 320])
      await inspect(page, width, [820, 320].includes(width) ? "en" : "ko");
    assert.deepEqual(errors, []);
    console.log(
      "Verified bilingual origin comparison, four widths and keyboard navigation.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
