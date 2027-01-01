"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");

const root = path.resolve(__dirname, "..");
const stem = "lantern-latch-pulse-gap-window-overlap-run";
const moduleName = stem.replaceAll("-", "_");
const file = path.join(root, "docs", stem + ".ko.html");
const source = path.join(root, "tools", moduleName + ".js");
const api = require(source);
const arms = [
  "html_opening",
  "json_opening",
  "run_opening",
  "html_waiting",
  "json_waiting",
  "run_waiting",
];
const delays = [1, 2, 3];
const fmt = (n) => n.toLocaleString("ko-KR");

function panels() {
  return JSON.parse(
    fs.readFileSync(
      path.join(root, "results", "measured", stem + ".json"),
      "utf8",
    ),
  ).panels;
}

function reference() {
  const code = [
    "import json,base64",
    "from optional import " + moduleName + "_shop as shop",
    "from optional." + moduleName + "_kit import build",
    "result=shop.grade(shop.read())",
    "print(json.dumps([result['methods'],base64.b64encode(build()).decode('ascii')]))",
  ].join("\n");
  const [data, zip] = JSON.parse(
    execFileSync("python3", ["-B", "-c", code], {
      cwd: root,
      encoding: "utf8",
      timeout: 30000,
    }),
  );
  return { data, zip: Buffer.from(zip, "base64") };
}

// Build opportunity intervals from the full log, then locate their first visit.
// A fresh interval cannot be claimed after a missing observation interrupted it.
function oracle(prices, cap, delay) {
  const visits = [];
  for (let t = 1; t < prices.length; t += delay) visits.push(t);
  const low = (t) => prices[t] !== null && prices[t] <= cap;
  const starts = [],
    reachable = new Set();
  for (let t = 2; t < prices.length; t++) {
    if (!(prices[t - 1] > cap && low(t))) continue;
    starts.push(t);
    const v = visits.find((x) => x >= t);
    if (v === undefined) continue;
    let h = t;
    while (h <= v && low(h)) h++;
    if (h > v) reachable.add(v);
  }
  const methods = {};
  for (const key of arms) {
    const start = key.endsWith("_waiting")
      ? visits.find((t) => prices[t] !== null)
      : prices[1] === null
        ? undefined
        : 1;
    const asked = visits.filter((t) => {
      if (!(start < t && low(t)) || prices[t - delay] === null) return false;
      return key.startsWith("run_")
        ? reachable.has(t)
        : prices[t - delay] > cap;
    });
    const hits = asked.filter((t) => reachable.has(t));
    methods[key] = {
      enrolled: start !== undefined,
      visits: asked,
      hits,
      reviews: asked.length,
      valid: hits.length,
      unproven: asked.length - hits.length,
    };
  }
  return {
    target: starts.length,
    events: starts,
    reachable: reachable.size,
    methods,
  };
}

test("all 2,187 seven-hour paths at three visit intervals agree with episode scoring", () => {
  for (let i = 0; i < 3 ** 7; i++) {
    const row = Array.from(
      i.toString(3).padStart(7, "0"),
      (c) => [null, 100000, 100001][c],
    );
    for (const d of delays) {
      assert.deepEqual(api.evaluate(row, 100000, d), oracle(row, 100000, d));
    }
  }
});

test("the local ledger keeps missing prices and rejects ambiguous input", () => {
  const header = "hour,sku,total\n";
  const sample = "0,B,8\n0,A,99\n1,A,\n2,B,9\n3,A,100\n";
  const data = api.parse("\ufeff" + (header + sample).replaceAll("\n", "\r\n"));
  assert.deepEqual(data.skus, ["A", "B"]);
  assert.deepEqual(data.prices.get("A"), [99, null, null, 100]);
  assert.deepEqual(data.prices.get("B"), [8, null, 9, null]);
  for (const bad of [
    sample,
    header + sample + "1,A,8\n",
    header + sample + "1,A,\n",
    header + sample + "1,b,8\n",
    header + sample + "5,C,8\n",
    header + sample + "4,B,0\n",
    header + sample + "4,B,1.0\n",
    header + sample + "4,=A1,8\n",
    header + sample + "4,<svg>,8\n",
    header + sample + "168,A,1\n",
    header + sample + "4,A,1000000000000\n",
    header + "0,A,1\n1,A,2\n2,A,3\n",
  ])
    assert.throws(() => api.parse(bad));
  const edge = api.parse(
    header +
      Array.from({ length: 168 }, (_, hour) => hour + ",X,999999999999").join(
        "\n",
      ),
  );
  assert.equal(edge.hours, 168);
  assert.equal(edge.prices.get("X")[167], 999999999999);
  const rows = Array.from(
    { length: 2000 },
    (_, i) => (i % 4) + ",X" + i + ",8\n",
  ).join("");
  assert.equal(api.parse(header + rows).skus.length, 2000);
  assert.throws(() => api.parse(header + rows + "1,OTHER,9\n"));
  const longest = "B".repeat(50);
  assert.ok(
    api.parse(header + sample + "4," + longest + ",1\n").prices.has(longest),
  );
  assert.throws(() => api.parse(header + sample + "4," + longest + "X,1\n"));
  assert.throws(() => api.parse("x".repeat(8 * 1024 * 1024 + 1)));
  const row = data.prices.get("A");
  for (const cap of [NaN, "100", 100.5, 0, -1, 1e12])
    assert.throws(() => api.evaluate(row, cap, 2));
  for (const d of [0, 4, 2.5, "1"])
    assert.throws(() => api.evaluate(row, 100, d));
});

test("the Korean file is sealed and contains the same offline scorer", () => {
  const html = fs.readFileSync(file, "utf8");
  assert.ok(html.includes(fs.readFileSync(source, "utf8").trim()));
  assert.match(html, /connect-src 'none'/);
  assert.doesNotMatch(
    html,
    /\b(?:eval|fetch|XMLHttpRequest|localStorage|sessionStorage|innerHTML)\b/,
  );
  for (const name of ["script", "style"]) {
    const tags = [
      ...html.matchAll(
        new RegExp("<" + name + ">([\\s\\S]*?)</" + name + ">", "g"),
      ),
    ];
    assert.equal(tags.length, 1);
    const stamp = crypto
      .createHash("sha256")
      .update(tags[0][1])
      .digest("base64");
    assert.ok(html.includes(name + "-src 'sha256-" + stamp + "'"));
  }
});

function expectedCells(row) {
  const { target, reachable } = row.totals || row;
  const { methods: m } = row;
  const expected = {
    target,
    reachable,
    extra: m.run_waiting.valid - m.html_waiting.valid,
    unproven: m.html_waiting.unproven,
  };
  for (const key of arms) expected[key] = m[key].valid;
  return Object.fromEntries(
    Object.entries(expected).map(([id, n]) => [id, fmt(n)]),
  );
}

test("rendered retail counts and the isolated screen denominators stay separate", () => {
  const html = fs.readFileSync(file, "utf8");
  const payload = JSON.parse(html.match(/const panels\s*=\s*(\{.*\});/)[1]);
  const records = panels();
  assert.deepEqual(Object.keys(payload), ["2014", "2015"]);
  for (const [year, record] of Object.entries(records)) {
    assert.deepEqual(payload[year], {
      watches: record.meta.watches,
      delays: record.delays,
    });
    assert.deepEqual(Object.keys(record.delays), ["1", "2", "3"]);
  }
  for (const [i, key] of arms.entries()) {
    const count = [1, 1, 2, 2, 2, 4][i];
    assert.ok(html.includes(`<td id="woo_${key}">${count}/5</td>`));
  }
});

async function checkResults(page, row) {
  const data = expectedCells(row);
  assert.equal(await page.locator("#result").isVisible(), true);
  assert.equal(await page.locator("#error").isVisible(), false);
  const actual = await page.evaluate(
    (ids) =>
      Object.fromEntries(
        ids.map((id) => [id, document.getElementById(id).textContent.trim()]),
      ),
    Object.keys(data),
  );
  assert.deepEqual(actual, data);
  const m = row.methods,
    totals = row.totals || row;
  const work = await page.locator("#workload").innerText();
  assert.ok(
    work.includes(
      `이력만 추가할 때 ${fmt(m.run_opening.valid - m.html_opening.valid)}건, 대기만 허용할 때 ${fmt(m.html_waiting.valid - m.html_opening.valid)}건`,
    ),
  );
  assert.ok(
    work.includes(
      `요청은 ${fmt(m.html_waiting.reviews)}건에서 ${fmt(m.run_waiting.reviews)}건`,
    ),
  );
  const limit = await page.locator("#ceiling").innerText();
  assert.ok(
    limit.includes(
      `대기로 놓친 기회 ${fmt(totals.reachable - m.run_waiting.valid)}건`,
    ),
  );
  if (m.html_waiting.valid)
    assert.ok(
      limit.endsWith(
        (totals.reachable / m.html_waiting.valid).toFixed(2) + "배입니다.",
      ),
    );
  else assert.ok(!limit.includes("배입니다"));
  const diff = row.methods.run_waiting.valid - row.methods.run_opening.valid;
  assert.ok(
    (await page.locator("#advice").innerText()).includes(fmt(diff) + "건 더"),
  );
  if (row.totals) {
    assert.equal(await page.locator("#trace").isHidden(), true);
    assert.equal(await page.locator("#graph circle").count(), 0);
  }
}

async function checkGraph(page, prices, delay) {
  const graph = page.locator("#trace");
  assert.ok(await graph.isVisible());
  const labels = await graph.locator("#graph circle title").allTextContents();
  assert.deepEqual(
    labels,
    prices.flatMap((p, i) =>
      p === null
        ? []
        : [
            i +
              "시간 · " +
              fmt(p) +
              "원" +
              (i > 0 && (i - 1) % delay === 0 ? " · 방문" : ""),
          ],
    ),
  );
  assert.equal(
    await graph.locator("#end").innerText(),
    prices.length - 1 + "시간",
  );
}

async function fit(page, width) {
  await page.setViewportSize({ width, height: 880 });
  const out = await page.evaluate(() => {
    const issues = [];
    if (document.documentElement.scrollWidth > innerWidth) issues.push("page");
    for (const el of document.querySelectorAll(
      "select,button,input,td,th,meter,strong",
    )) {
      const box = el.getBoundingClientRect();
      if (box.width === 0 || getComputedStyle(el).visibility === "hidden")
        continue;
      if (box.left < -0.5 || box.right > innerWidth + 0.5)
        issues.push([el.id || el.tagName, box.left, box.right]);
    }
    return issues;
  });
  assert.deepEqual(out, [], "width " + width + ": " + JSON.stringify(out));
}

async function download(page, id, name) {
  const saved = page.waitForEvent("download");
  await page.locator("#" + id).press("Enter");
  const result = await saved;
  assert.equal(result.suggestedFilename(), name);
  const bytes = fs.readFileSync(await result.path());
  await result.delete();
  return bytes;
}

test(
  "offline keyboard controls, six paired retail settings, no stale file data, and both downloads",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 70000,
  },
  async () => {
    const retail = panels();
    const { data, zip } = reference();
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(5000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (req) => {
        if (!req.url().startsWith("file:")) errors.push(req.url());
      });
      await page.goto(pathToFileURL(file).href);
      const $ = (id) => page.locator("#" + id);
      const upload = (buffer) =>
        $("csv").setInputFiles({
          name: "shop.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(buffer),
        });
      const defaults = async () => {
        assert.equal(await $("source").inputValue(), "demo");
        assert.equal(await $("delay").inputValue(), "2");
        assert.equal(await $("item").inputValue(), "BOOK");
        assert.equal(await $("cap").inputValue(), "100000");
      };
      await defaults();
      await $("source").press("Tab");
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "delay",
      );
      const sample = await download(page, "sample", "example.csv");
      const book = api.parse(sample.toString("utf8")).prices.get("BOOK");
      assert.ok(book);
      const demo = oracle(book, 100000, 2);
      await checkResults(page, demo);
      await checkGraph(page, book, 2);
      for (const [i, arm] of arms.entries()) {
        assert.equal(data[arm].eligible, 5);
        assert.equal(data[arm].timely, [1, 1, 2, 2, 2, 4][i]);
        assert.equal(data[arm].unwanted, 0);
        assert.equal(
          await $("woo_" + arm).innerText(),
          data[arm].timely + "/" + data[arm].eligible,
        );
      }
      let count = 0;
      const widths = [320, 375, 429, 550, 811, 1280];
      for (const year of ["2014", "2015"]) {
        await $("source").press("ArrowDown");
        assert.equal(await $("source").inputValue(), year);
        for (const delay of delays) {
          await $("delay").press(delay === 1 ? "Home" : "ArrowDown");
          assert.equal(await $("delay").inputValue(), String(delay));
          await checkResults(page, retail[year].delays[delay]);
          await fit(page, widths[count++]);
        }
      }
      assert.equal(count, 6);
      await $("example").press("Enter");
      await defaults();
      await checkResults(page, demo);
      const rows = [
        96000,
        null,
        104000,
        99000,
        119000,
        99000,
        99000,
        120000,
        null,
        98000,
        98000,
        120000,
        100000,
        99000,
        110000,
        99000,
        130000,
        99000,
        99000,
        99000,
      ];
      const pen = rows.map((_, i) => (i === 2 ? 150000 : 98000));
      const body =
        "hour,sku,total\n" +
        rows
          .map(
            (price, i) =>
              i + ",BOOK," + (price ?? "") + "\n" + i + ",PEN," + pen[i] + "\n",
          )
          .join("");
      await upload(body);
      await page.waitForFunction(
        () => document.querySelector("#source").value === "private",
      );
      await $("result").waitFor({ state: "visible" });
      await $("item").selectOption("BOOK");
      await $("cap").fill("100000");
      for (const d of [1, 3, 2]) {
        await $("delay").selectOption(String(d));
        await checkResults(page, oracle(rows, 100000, d));
        await checkGraph(page, rows, d);
      }
      const expected = oracle(rows, 100000, 2);
      assert.ok(expected.methods.html_waiting.unproven > 0);
      assert.ok(
        expected.methods.run_waiting.valid >
          expected.methods.html_waiting.valid,
      );
      await checkResults(page, expected);
      await fit(page, 320);
      assert.deepEqual(await download(page, "sample", "example.csv"), sample);
      await $("item").selectOption("PEN");
      await checkResults(page, oracle(pen, 100000, 2));
      await checkGraph(page, pen, 2);
      await $("item").selectOption("BOOK");
      await $("cap").fill("97000");
      await checkResults(page, oracle(rows, 97000, 2));
      await $("cap").fill("0");
      await $("error").waitFor({ state: "visible" });
      assert.ok(await $("result").isHidden());
      assert.equal(await $("graph").locator("circle").count(), 0);
      await $("cap").fill("100000");
      await checkResults(page, expected);
      await upload(body + "1,BOOK,99000\n");
      await $("error").waitFor({ state: "visible" });
      assert.ok(await $("result").isHidden());
      assert.equal(await $("graph").locator("circle").count(), 0);
      assert.ok(await $("item").isDisabled());
      await fit(page, 320);
      await $("example").press("Enter");
      await defaults();
      await checkResults(page, demo);
      // Inspect the native option itself. Locator.isDisabled() only sees its select here.
      assert.ok(
        await $("private").evaluate(
          (e) => e.disabled && e.matches(":disabled"),
        ),
      );
      await $("source").press("End");
      assert.equal(await $("source").inputValue(), "2015");
      await $("example").press("Enter");
      assert.equal(await $("csv").inputValue(), "");
      // Finish a deliberately delayed read after the user has changed data source.
      await page.evaluate(() => {
        document.querySelector("#csv").addEventListener(
          "change",
          (event) => {
            event.target.files[0].arrayBuffer = () =>
              new Promise((resolve) => {
                window.finishRead = () =>
                  resolve(new TextEncoder().encode("bad header").buffer);
              });
          },
          { capture: true, once: true },
        );
      });
      await upload("bad header");
      await page.waitForFunction(() => typeof window.finishRead === "function");
      assert.ok(await $("result").isHidden());
      await $("example").press("Enter");
      await page.evaluate(() => window.finishRead());
      await defaults();
      await checkResults(page, demo);
      assert.deepEqual(await download(page, "kit", "OfferWatch-Run.zip"), zip);
      assert.deepEqual(await download(page, "sample", "example.csv"), sample);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
