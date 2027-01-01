"use strict";
// Exercise a single offline document, including the extracted pilot edition.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const file = resolve(process.argv[2] || resolve(root, "docs/turns.ko.html"));
const url = pathToFileURL(file).href;
const src = readFileSync(file, "utf8");
const csp = src
  .match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1]
  .split("; ");
for (const tag of ["style", "script"]) {
  const chunks = src.split("<" + tag + ">");
  assert.equal(chunks.length, 2);
  const digest = createHash("sha256")
    .update(chunks[1].split("</" + tag + ">")[0])
    .digest("base64");
  assert.ok(csp.includes(tag + "-src 'sha256-" + digest + "'"));
}
for (const directive of [
  "default-src",
  "connect-src",
  "base-uri",
  "form-action",
]) {
  assert.ok(csp.includes(directive + " 'none'"));
}
const samples = ["fifo", "rotate", "owners", "faults"];
const preset = samples.map((n) =>
  JSON.parse(
    readFileSync(resolve(root, "examples/turns/" + n + ".json"), "utf8"),
  ),
);
const records = [];
const event = (s, read, show) => ({
  budget: 1,
  eligibility: s,
  checks: Array(read).fill(1),
  shown: Array(show).fill(1),
  uncertain: [],
});
for (const a of "YN?R")
  for (const b of a === "R" ? "R" : "YN?R")
    for (const mask of [0, 1, 2, 3])
      for (let v = 0; v < 9; v++) {
        records.push({
          owners: [1],
          events: [
            event(a, mask & 1, v % 3),
            event(b, mask >> 1, Math.floor(v / 3)),
          ],
        });
      }
const big = {
  owners: Array.from({ length: 128 }, (_, i) => i + 1),
  events: Array.from({ length: 64 }, () => ({
    ...event("Y".repeat(128), 0, 0),
    budget: 0,
  })),
};
function reference(data) {
  return JSON.parse(
    execFileSync(
      "python3",
      [
        "-B",
        "-c",
        "import json,sys; from tools.turns_audit import audit; print(json.dumps([audit(d) for d in json.load(sys.stdin)]))",
      ],
      {
        cwd: root,
        input: JSON.stringify(data),
        encoding: "utf8",
        maxBuffer: 8 << 20,
      },
    ),
  );
}
const expected = reference(records),
  examples = reference(preset),
  edge = reference([big])[0];

async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [360, 1280]) {
      const context = await browser.newContext({
        viewport: { width, height: 850 },
        offline: true,
      });
      const page = await context.newPage();
      const errors = [];
      context.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      await page.goto(url);
      const read = (id) => page.locator("#" + id).textContent();
      const report = async () => JSON.parse(await read("out"));
      const fit = async () =>
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      for (const [i, id] of samples.entries()) {
        await page.click("#" + id);
        assert.deepEqual(await report(), examples[i]);
        assert.deepEqual(JSON.parse(await read("source")), preset[i]);
        await fit();
        await page.check("#onlyMissing");
        assert.equal(
          await page.locator("#matrix tbody tr").count(),
          examples[i].unresolved.length,
        );
        await page.uncheck("#onlyMissing");
      }
      assert.ok(await page.isVisible("#warning"));
      await page.locator(".flag").first().click();
      assert.match(await read("detail"), /반복 표시/);
      await page.click("#rotate");
      await page.selectOption("#budget", "2");
      assert.equal(await page.locator("#choices tr").count(), 3);
      assert.equal(
        await page.locator("#choices [aria-current=true] th").textContent(),
        "감시별 교대",
      );
      assert.deepEqual(
        await report(),
        reference([JSON.parse(await read("source"))])[0],
      );
      // Cross-check all three scheduling presets at every available budget.
      const generated = await page.evaluate(() => {
        const rows = [];
        for (const mode of ["fifo", "rotate", "owners"])
          for (let n = 1; n <= 12; n++) rows.push(scenario(mode, n));
        return rows;
      });
      const observed = await page.evaluate(
        (rows) => rows.map((row) => audit(parse(JSON.stringify(row)))),
        [...records, ...generated],
      );
      assert.deepEqual(observed, [...expected, ...reference(generated)]);
      await page.click("#custom");
      const submit = async (text) => {
        await page.fill("#log", text);
        assert.equal(await read("out"), "");
        await page.click("#apply");
      };
      for (const name of ["arrival", "rotate", "terms", "delay"]) {
        const data = readFileSync(
          resolve(file, "../../examples/turns/measured-" + name + ".json"),
          "utf8",
        );
        await page.click("#store");
        await page.selectOption("#trace", name);
        assert.deepEqual(JSON.parse(await read("source")), JSON.parse(data));
        await fit();
        await page.click("#custom");
        await page.click("#clear");
        await submit(data);
        assert.deepEqual(await report(), reference([JSON.parse(data)])[0]);
        await fit();
      }
      const good = JSON.stringify(preset[0]);
      for (const raw of [
        "{",
        "null",
        "[]",
        good.replace("owners", "name"),
        good.replace('"owners"', '"owners":[],"owners"'),
        good.replace('"owners"', '"owne\\u0072s":[],"owners"'),
        good.replace('"budget":3', '"budget":3.0'),
        good.replace('"budget":3', '"budget":3e0'),
        good.replace('"budget":3', '"budget":-1'),
        good.replace('"budget":3', '"budget":true'),
        good.replace('"owners":[1', '"owners":[0'),
        JSON.stringify({
          owners: [1],
          events: [event("R", 1, 0), event("Y", 1, 1)],
        }),
        JSON.stringify({
          owners: [1],
          events: [{ ...event("Y", 0, 0), shown: [2] }],
        }),
        JSON.stringify({
          owners: [1],
          events: [{ ...event("Y", 0, 0), wrong: null }],
        }),
        JSON.stringify({
          owners: [1],
          events: [event("Y", 0, 0)],
          address: "<img src=x>",
        }),
      ]) {
        await submit(raw);
        assert.equal(await page.isVisible("#result"), false);
        assert.ok((await read("problem")).length > 0);
      }
      await submit(JSON.stringify(big));
      assert.deepEqual(await report(), edge);
      await fit();
      assert.equal(await page.locator(".tile").count(), 8192);
      await submit(JSON.stringify(preset[3]));
      assert.deepEqual(await report(), examples[3]);
      await page.click("#clear");
      assert.equal(await read("out"), "");
      assert.equal(await page.inputValue("#log"), "");
      assert.equal(await page.locator("#matrix tbody tr").count(), 0);
      assert.deepEqual(errors, []);
      console.log(
        width +
          "px · 4 store traces, 4 presets, 36 schedules, " +
          records.length +
          " traces, 8192 cells and malformed input verified",
      );
      await context.close();
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
