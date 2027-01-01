"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const url = pathToFileURL(path.join(root, "docs/renew-cost.ko.html")).href;
const measured = (name) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-" + name + ".json"),
    ),
  ).panels;
const costs = measured("signal-cost"),
  prompt = measured("prompt");
const sizes = [1, 4, 16, 64, 256, 1024];
const presets = [128, 1024, 4096, 16384, 65536];
const format = (x) => x.toLocaleString("ko-KR");
const modes = {
  market: [false, "gzip", 512],
  global: [true, "gzip", 512],
  market_raw: [false, "raw", 512],
  global_raw: [true, "raw", 512],
  no_overhead: [false, "gzip", 0],
};
function expected({
  season,
  market,
  step,
  mode,
  watch,
  unit,
  custom,
  recheck = unit,
}) {
  const region = prompt[season].regions[market];
  const count = region.stats.enrolled;
  const stats = region.cases[step];
  const periodic = BigInt(stats.base.periodic_checks) * BigInt(unit);
  const triggered = BigInt(stats.delays.p0.checks) * BigInt(recheck);
  const [world, key, extra] = modes[mode] || modes.market;
  const feed = costs[season].feeds[world ? "all" : market];
  const amount = mode === "own" ? custom : feed[key] + extra * feed.bodies;
  const denom = BigInt(count * step);
  const fixed = BigInt(amount) * denom;

  const round = (n) => format((2n * n + denom) / (2n * denom));
  const row = (w) => {
    const x = periodic * BigInt(w),
      y = triggered * BigInt(w) + fixed;
    return [
      format(w),
      round(x),
      round(y),
      x > y ? "신호" : x < y ? "주기" : "동일",
    ];
  };
  function target(factor) {
    // Independent search across valid registrations, with no rounding.
    const enough = (w) =>
      periodic * BigInt(w) >= factor * (triggered * BigInt(w) + fixed);
    if (!enough(count)) return "도달 불가";
    let left = 1,
      right = count;
    while (left < right) {
      const mid = Math.floor((left + right) / 2);
      if (enough(mid)) right = mid;
      else left = mid + 1;
    }
    return format(left) + "개부터";
  }
  const now = row(watch);
  const candidate = target(1n);
  return {
    periodic: now[1] + " B",
    triggered: now[2] + " B",
    feed: format(amount) + " B",
    assumptions: `상품당 1회 · 주기 확인 ${format(unit)} B · 신호 후 재확인 ${format(recheck)} B`,
    checks: round(triggered * BigInt(watch)) + " B",
    threshold: candidate !== "도달 불가" ? candidate : "목록 한도 내 도달 불가",
    tenth: target(10n),
    hundredth: target(100n),
    rows: sizes.map(row),
  };
}
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    page.setDefaultTimeout(5000);
    await page.goto(url);
    const id = (k) => page.locator("#" + k);
    const cases = [];
    for (const season of Object.keys(costs)) {
      for (const market of Object.keys(prompt[season].regions)) {
        for (const step of [7, 14]) {
          for (const mode of Object.keys(modes)) {
            for (const unit of presets) {
              for (const cost of presets) {
                const q = { season, market, step, mode, unit, watch: 17 };
                if (cost !== unit) q.recheck = cost;
                cases.push(q);
              }
            }
          }
        }
      }
    }
    assert.equal(cases.length, 4000);
    const example = prompt.summer.regions.us;
    const tie = example.cases["14"];
    cases.push({
      season: "summer",
      market: "us",
      step: 14,
      mode: "own",
      watch: example.stats.enrolled,
      unit: 14,
      custom: tie.base.periodic_checks - tie.delays.p0.checks,
    });
    cases.push({
      season: "autumn",
      market: "de",
      step: 7,
      mode: "own",
      watch: 15000,
      unit: 100000000,
      custom: 1000000000000,
    });
    // Exact asymmetric ties at the largest permitted watch set, and zero marginal saving.
    for (const scale of [1, 10, 100]) {
      cases.push({
        season: "summer",
        market: "us",
        step: 14,
        mode: "own",
        watch: example.stats.enrolled,
        unit: 14 * scale,
        recheck: 28,
        custom: tie.base.periodic_checks - 2 * tie.delays.p0.checks,
      });
    }
    cases.push({
      season: "summer",
      market: "us",
      step: 14,
      mode: "market",
      watch: 512,
      unit: tie.delays.p0.checks,
      recheck: tie.base.periodic_checks,
    });
    assert.equal(cases.length, 4006);
    const actual = await page.evaluate((queries) => {
      const el = (k) => document.getElementById(k);
      return queries.map((q) => {
        el("split").checked = Object.hasOwn(q, "recheck");
        for (const [key, value] of Object.entries(q)) el(key).value = value;
        el("watch").dispatchEvent(new Event("input"));
        const out = {};
        for (const key of [
          "periodic",
          "triggered",
          "assumptions",
          "feed",
          "checks",
          "threshold",
          "tenth",
          "hundredth",
        ])
          out[key] = el(key).textContent;
        out.rows = [...el("compare").rows].map((row) =>
          [...row.cells].map((cell) => cell.textContent),
        );
        return out;
      });
    }, cases);
    for (const [i, q] of cases.entries())
      assert.deepEqual(actual[i], expected(q), JSON.stringify(q));
    const batched = cases.flatMap((q, i) =>
      q.mode === "market" &&
      q.step === 14 &&
      q.unit === 128 &&
      q.recheck === 4096
        ? [{ season: q.season, cutoff: actual[i].threshold }]
        : [],
    );
    assert.equal(batched.length, 16);
    assert(
      batched
        .filter((x) => x.season === "summer")
        .every((x) => x.cutoff === "목록 한도 내 도달 불가"),
    );
    const fall = batched
      .filter((x) => x.season === "autumn")
      .map((x) => parseInt(x.cutoff, 10));
    assert.deepEqual([Math.min(...fall), Math.max(...fall)], [384, 427]);
    for (const width of [1200, 390, 320]) {
      await page.setViewportSize({ width, height: 860 });
      await id("reset").click();
      assert.equal(await id("watch").inputValue(), "16");
      assert(!(await id("split").isChecked()));
      assert(!(await id("recheck").isVisible()));
      await id("jump").click();
      const crossing = Number(await id("watch").inputValue());
      assert(crossing > 1);
      assert.match(await id("verdict").textContent(), /할인 신호/);
      await id("watch").fill(String(crossing - 1));
      assert.match(await id("verdict").textContent(), /주기적/);
      await page.locator("#costs button").last().click();
      await page.locator("#sizes button").last().click();
      assert.equal(await id("unit").inputValue(), "65536");
      assert.equal(await id("watch").inputValue(), "1024");
      await id("mode").selectOption("global");
      const all = expected({
        season: "summer",
        market: "us",
        step: 14,
        watch: 1024,
        unit: 65536,
        mode: "global",
      });
      assert.equal(await id("feed").textContent(), all.feed);
      await id("unit").fill("128");
      await id("mode").selectOption("market");
      await id("split").check();
      await page.locator('#eventCosts button[data-n="4096"]').click();
      assert.equal(await id("recheck").inputValue(), "4096");
      assert(!(await id("jump").isVisible()));
      for (const value of [
        "",
        "0",
        "-1",
        "1.5",
        "1e3",
        "100000001",
        "1000000000",
      ]) {
        await id("recheck").fill(value);
        assert(!(await id("results").isVisible()));
        assert(await id("problem").isVisible());
      }
      for (const value of ["1", "100000000"]) {
        await id("recheck").fill(value);
        assert(await id("results").isVisible());
      }
      await id("recheck").fill("0");
      await id("split").uncheck();
      assert(await id("results").isVisible());
      assert.equal(
        await id("assumptions").textContent(),
        "상품당 1회 · 주기 확인 128 B · 신호 후 재확인 128 B",
      );
      await id("mode").selectOption("own");
      assert(await id("custom").isVisible());
      for (const value of ["", "0", "-12", "1.5", "2e3", "1000000000001"]) {
        await id("custom").fill(value);
        assert(await id("problem").isVisible());
        assert(!(await id("results").isVisible()));
      }
      await id("custom").fill("1000000000000");
      assert(!(await id("jump").isVisible()));
      assert.match(await id("threshold").textContent(), /불가/);
      await id("watch").fill("9450");
      assert(await id("problem").isVisible());
      await id("watch").fill("9449");
      await id("unit").fill("100000000");
      assert(await id("results").isVisible());
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Overflow " + width,
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "OfferWatch feed cost: 4006 offline scenarios, 3 widths, local inputs and integer boundaries passed",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
