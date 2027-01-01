"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { Script, runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const source = path.join(root, "docs/renew-pool.ko.html");
const copy = process.env.OW_POOL_COPY || source;
const html = fs.readFileSync(source, "utf8");
const marker =
  /(<script id="sample" type="application\/json">)([\s\S]*?)(<\/script>)/;
const delayMarker =
  /(<script id="sensitivity" type="application\/json">)([\s\S]*?)(<\/script>)/;
const script = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const {
  compare,
  routes,
  scenarios,
  formats,
  measures,
  presets,
  magnitude,
  sensitivityAt,
} = runInNewContext(
  script +
    "\n;({compare, routes, scenarios, formats, measures, presets, magnitude, sensitivityAt})",
);
const plain = (x) => JSON.parse(JSON.stringify(x));
const { summary, trials } = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-pool.json"),
    "utf8",
  ),
);
assert.equal(summary.products, 12);
assert.equal(summary.watchers, 1200);
assert.equal(summary.trials, 2);
assert.equal(summary.intervalMs, 500);
assert.equal(summary.fastMs, 50);
assert.deepEqual(plain(routes), ["direct", "sku", "full", "changes", "fast"]);
assert.deepEqual(plain(scenarios), ["clean", "outage"]);
assert.deepEqual(plain(formats), ["json", "html"]);
const { rows } = summary;
assert.equal(rows.length, scenarios.length * formats.length * routes.length);
const pick = (scenario, format, route) =>
  rows.find(
    (r) => r.scenario === scenario && r.format === format && r.route === route,
  );
const counts = { direct: 48000, sku: 480, full: 40, changes: 40, fast: 400 };
const fans = { direct: 1, sku: 100, full: 1200, changes: 1200, fast: 1200 };
for (const scene of scenarios)
  for (const format of formats)
    for (const route of routes) {
      const row = pick(scene, format, route);
      assert(row, "Missing " + [scene, format, route].join("/"));
      for (const field of [
        ...Object.keys(measures),
        "eligible",
        "shortEligible",
        "incorrect",
        "fullFallbacks",
      ])
        assert(Number.isSafeInteger(row[field]) && row[field] >= 0, field);
      assert.equal(row.gets, counts[route]);
      assert.equal(row.missed503, scene === "clean" ? 0 : counts[route] / 10);
      assert(row.bodyBytes > 0 && row.wireBytes > row.bodyBytes);
      assert.equal(row.downstreamBytes, fans[route] * row.bodyBytes);
      assert.equal(row.eligible, rows[0].eligible);
      assert.equal(row.shortEligible, rows[0].shortEligible);
      assert(row.shortEligible > 0 && row.shortEligible <= row.eligible);
      assert(row.hits <= row.eligible);
      assert(row.shortHits <= row.shortEligible && row.shortHits <= row.hits);
      assert(row.hits - row.shortHits <= row.eligible - row.shortEligible);
      for (const field of ["hits", "shortHits", "incorrect", "fullFallbacks"])
        assert.equal(row[field], pick(scene, "html", route)[field]);
      if (route !== "fast") {
        assert.equal(row.hits, pick(scene, format, "sku").hits);
        assert.equal(row.shortHits, pick(scene, format, "sku").shortHits);
      } else assert(row.shortHits > pick(scene, format, "changes").shortHits);
      if (route === "sku")
        assert.equal(
          row.downstreamBytes,
          pick(scene, format, "direct").downstreamBytes,
        );
    }
const shortByDelayMs = {};
const delays = [0, 100, 250, 500];
assert.equal(trials.length, 2);
for (const scenario of scenarios)
  for (const interval of [500, 50]) {
    const key = scenario + "-" + interval;
    shortByDelayMs[key] = {};
    for (const delay of delays) {
      let found = 0,
        total = 0;
      for (const trial of trials) {
        const sample = trial.shortByDelayMs[key][delay];
        assert.equal(sample.shortSales, 6);
        assert.equal(sample.phases, interval);
        found += sample.sum;
        total += sample.shortSales * sample.phases;
      }
      assert(found > 0 && found <= total);
      shortByDelayMs[key][delay] = { found, total };
    }
  }
if (process.argv.includes("--embed")) {
  function embed(text, re, value) {
    const data = JSON.stringify(value, null, 2)
      .replaceAll("<", "\\u003c")
      .split("\n")
      .map((line) => "      " + line)
      .join("\n");
    assert(re.test(text));
    return text.replace(
      re,
      (_, start, old, end) => start + "\n" + data + "\n    " + end,
    );
  }
  process.stdout.write(
    embed(embed(html, marker, summary), delayMarker, shortByDelayMs),
  );
  return;
}
const matrix = JSON.parse(html.match(delayMarker)[2]);
assert.deepEqual(matrix, shortByDelayMs);
for (const scenario of scenarios)
  for (const delay of delays) {
    const [slow, fast] = sensitivityAt(matrix, scenario, delay);
    assert.equal(slow.interval, 500);
    assert.equal(fast.interval, 50);
    if (scenario === "outage" && delay === 250)
      assert.equal(slow.pct, fast.pct);
    else assert(slow.pct < fast.pct);
    for (const item of [slow, fast])
      assert.equal(item.pct, (100 * item.found) / item.total);
  }
assert.deepEqual(
  plain(sensitivityAt(matrix, "clean", 250).map((r) => r.found)),
  [2600, 400],
);
assert.deepEqual(
  plain(sensitivityAt(matrix, "outage", 0).map((r) => r.found)),
  [2812, 455],
);
assert.equal(html, fs.readFileSync(copy, "utf8"));
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|indexedDB|sessionStorage|sendBeacon|XMLHttpRequest)\b/i,
);
const data = JSON.parse(html.match(marker)[2]);
assert.deepEqual(
  data,
  summary,
  "Embedded summary differs from the measured pool trial",
);
let checks = 0;
for (const scenario of scenarios)
  for (const format of formats)
    for (const baseline of routes)
      for (const candidate of routes)
        for (const measure of Object.keys(measures)) {
          const opts = { baseline, candidate, scenario, format, measure };
          if (baseline === candidate) {
            assert.throws(() => compare(data, opts));
            continue;
          }
          const got = compare(data, opts);
          const a = pick(scenario, format, baseline),
            b = pick(scenario, format, candidate);
          assert.deepEqual(got.before, a);
          assert.deepEqual(got.after, b);
          const maximum = Math.max(
            ...rows
              .filter((row) => row.scenario === scenario)
              .map((row) => row[measure]),
          );
          assert.equal(got.max, maximum);
          assert.equal(got.bars.length, routes.length);
          for (const { route, lanes } of got.bars) {
            assert.equal(lanes.length, formats.length);
            for (const { kind, value, width } of lanes) {
              const row = pick(scenario, kind, route);
              assert.equal(
                parseInt(value.replaceAll(",", ""), 10),
                row[measure],
              );
              assert.equal(width, maximum ? (row[measure] / maximum) * 100 : 0);
            }
          }
          assert.equal(got.metrics.length, 4);
          for (const m of got.metrics) {
            assert.equal(
              m.worse,
              m.key === "hits" ? a.hits > b.hits : a[m.key] < b[m.key],
            );
            assert.deepEqual(
              m.label.replaceAll(",", "").match(/\d+/g).map(Number),
              [a[m.key], b[m.key]],
            );
          }
          checks++;
        }
const defaults = {
  baseline: "sku",
  candidate: "changes",
  measure: "gets",
  scenario: "clean",
  format: "json",
  delayMs: 250,
};
for (const key of Object.keys(defaults).filter((key) => key !== "delayMs"))
  assert.throws(() => compare(data, { ...defaults, [key]: "toString" }));
assert.equal(magnitude(12, 1), "기준의 1/12");
assert.equal(magnitude(100, 1050), "기준의 10.5배");
assert.equal(magnitude(4, 4), "동일");
assert.equal(magnitude(0, 2), "+2");
console.log(checks + " route comparisons and embedded data passed");

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 510, 511, 700, 701, 880, 881, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 840 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const url = pathToFileURL(copy).href,
        errors = [];
      page.on("request", (req) => {
        if (req.url() !== url) errors.push(req.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.setDefaultTimeout(5000);
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const fit = async () => {
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "body,main,header,section,details,footer,div,button,select,label,span,b,small,p,h1,h2,h3",
            ),
          ]
            .filter(
              (el) => el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 2,
            )
            .map((el) => [
              el.className,
              el.id,
              el.textContent.slice(0, 30),
              el.clientWidth,
              el.scrollWidth,
            ]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const snap = async (name) => {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "pool-" + name + "-" + width + ".png",
            ),
          });
      };
      const rendered = async (opts) => {
        const expected = compare(data, opts);
        assert.deepEqual(await page.evaluate(() => selection), opts);
        const rates = sensitivityAt(matrix, opts.scenario, opts.delayMs);
        assert.deepEqual(
          await at("timingChart").locator("b").allTextContents(),
          plain(
            rates.map(
              ({ pct }) =>
                pct.toLocaleString("ko-KR", { maximumFractionDigits: 2 }) + "%",
            ),
          ),
        );
        if (opts.scenario === "outage" && opts.delayMs === 250)
          assert.match(await at("timingResult").innerText(), /같습니다/);
        const pressed = await at("measures")
          .locator("button[aria-pressed=true]")
          .getAttribute("value");
        assert.equal(pressed, opts.measure);
        assert.deepEqual(
          await at("metrics").locator("b").allTextContents(),
          plain(expected.metrics.map((m) => m.delta)),
        );
        assert.deepEqual(
          await at("metrics").locator("small").allTextContents(),
          plain(expected.metrics.map((m) => m.label)),
        );
        assert.deepEqual(
          await at("chart").locator(".lane span:last-child").allTextContents(),
          plain(expected.bars.flatMap((b) => b.lanes.map((l) => l.value))),
        );
        assert.equal(
          await at("chart").locator(".active").count(),
          routes.length,
        );
        assert(
          (await at("readout").innerText()).includes(
            expected.after.shortHits.toLocaleString("ko-KR") + "건",
          ),
        );
        assert(
          (await at("cost").innerText()).includes(
            expected.after.missed503.toLocaleString("ko-KR") + "회",
          ),
        );
      };
      await rendered(defaults);
      await fit();
      await snap("sample");
      await at("scenario").selectOption("outage");
      await at("format").selectOption("html");
      const opts = { ...defaults, scenario: "outage", format: "html" };
      for (const [index, [, baseline, candidate]] of presets.entries()) {
        const button = at("presets").locator("button").nth(index);
        await button.press("Enter");
        assert.equal(await button.getAttribute("aria-pressed"), "true");
        Object.assign(opts, { baseline, candidate });
        await rendered(opts);
      }
      await at("guide").locator("summary").press("Space");
      for (const key of Object.keys(measures)) {
        await at("measures")
          .locator('button[value="' + key + '"]')
          .press("Space");
        opts.measure = key;
        await rendered(opts);
        await fit();
        if (key === "shortHits") await snap("short");
      }
      for (const delay of delays) {
        await at("delay").selectOption(String(delay));
        opts.delayMs = delay;
        await rendered(opts);
        await fit();
      }
      await at("baseline").selectOption("fast");
      Object.assign(opts, { baseline: "fast", candidate: "changes" });
      await rendered(opts);
      await at("candidate").selectOption("fast");
      Object.assign(opts, { baseline: "changes", candidate: "fast" });
      await rendered(opts);
      await at("candidate").selectOption("direct");
      opts.candidate = "direct";
      await rendered(opts);
      await fit();
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        at("save").press("Enter"),
      ]);
      assert.deepEqual(
        JSON.parse(fs.readFileSync(await download.path(), "utf8")),
        { selection: opts, summary, shortByDelayMs },
      );
      await at("reset").press("Enter");
      await rendered(defaults);
      assert(await at("methods").isHidden());
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px pool comparison, controls and download passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
