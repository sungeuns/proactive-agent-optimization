"use strict";
const assert = require("node:assert/strict"),
  vm = require("node:vm"),
  fs = require("node:fs"),
  path = require("node:path");
const base = path.resolve(__dirname, "..");
const read = (file) => fs.readFileSync(path.join(base, file), "utf8");
const html = read("docs/renew-firstwire.ko.html");
const source = JSON.parse(
  html.match(
    /<script type="application\/json" id="source">([\s\S]*?)<\/script>/,
  )[1],
);
const history = JSON.parse(read("results/catch-renew-firstwire.json"));
assert.deepEqual(source, history.calculator);
for (const [name, row] of Object.entries(source)) {
  const runs = history.runs.filter((record) => record.mode === name);
  assert.equal(runs.length, 3);
  const cpu = runs
    .map((record) => record.shopNs + record.ingestNs)
    .sort((a, b) => a - b);
  assert.equal(row.cpu_us, Math.floor(cpu[1] / 1000));
  for (const r of runs) {
    assert.equal(row.bytes, r.sent + r.returned);
    assert.equal(row.frames, r.requestFrames + r.responseFrames);
    assert.equal(r.eligible, 104517);
    assert.equal(row.short, r.short);
    assert.equal(row.long, r.long);
  }
}
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|fetch|WebSocket|XMLHttpRequest|sendBeacon|innerHTML|indexedDB)\b/,
);
const context = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  context,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const keys = ["poll5", "hour", "shared", "public", "cursor5", "cursor1"];
assert.deepEqual(Object.keys(source).sort(), [...keys].sort());
for (const row of Object.values(source)) {
  for (const v of ["bytes", "cpu_us", "short", "long", "frames"])
    assert.ok(Number.isSafeInteger(row[v]) && row[v] > 0, v);
  assert.ok(row.short <= row.long && row.long <= 104517);
}
const defaults = {
  from: "poll5",
  to: "shared",
  period: "long",
  target: 10,
  perGB: 1000,
  perSec: 100,
  common: 0,
  extra: 0,
  miss: 0,
};
const calc = (overrides = {}, dataset = source) =>
  context.firstWire(dataset, { ...defaults, ...overrides });
const upper = 1_000_000_000_000;
for (const bad of [
  "0.1",
  "1,000",
  "00",
  "1\n",
  " 1",
  "1 ",
  "0e3",
  "１",
  "-1",
  "+1",
  "",
  "1000000000001",
  false,
  null,
  1,
])
  assert.throws(() => context.integer(bad));
assert.equal(context.integer("0"), 0);
assert.equal(context.integer(String(upper)), upper);
for (const invalid of [
  { from: "other" },
  { from: "shared" },
  { to: "" },
  { target: 2 },
  { period: "longer" },
  { perGB: 0, perSec: 0 },
  { miss: source.shared.long + 1 },
])
  assert.throws(() => calc(invalid));
for (const f of ["perGB", "perSec", "common", "extra", "miss"]) {
  for (const x of [
    NaN,
    Infinity,
    "1",
    null,
    undefined,
    false,
    -1,
    0.1,
    upper + 1,
  ])
    assert.throws(() => calc({ [f]: x }));
}
const unit = 1_000_000_000n;
const checkTotal = (row, r, extra) =>
  BigInt(row.bytes) * BigInt(r.perGB) +
  BigInt(row.cpu_us) * 1000n * BigInt(r.perSec) +
  (BigInt(r.common) + BigInt(extra)) * unit;
let n = 0;
for (const from of keys)
  for (const to of keys)
    if (from !== to)
      for (const period of ["short", "long"])
        for (const target of [1, 10, 100])
          for (const rates of [
            {},
            { perSec: 0 },
            { perGB: 0 },
            { common: 1000, extra: 50, miss: 10 },
            {
              common: upper,
              perSec: upper,
              extra: upper,
              perGB: upper,
              miss: source[to][period],
            },
          ]) {
            const spec = { ...defaults, from, to, target, period, ...rates };
            const result = calc(spec);
            const t = BigInt(target);
            const baseCost = checkTotal(source[from], spec, 0);
            const altCost = checkTotal(source[to], spec, spec.extra);
            const noExtra = checkTotal(source[to], spec, 0);
            assert.equal(result.a.total, baseCost);
            assert.equal(result.b.total, altCost);
            assert.equal(
              result.margin,
              source[to][period] - source[from][period] - spec.miss,
            );
            assert.equal(
              result.goal,
              baseCost >= altCost * t && result.margin >= 0,
            );
            const end = noExtra + result.maxExtra * unit;
            assert.ok(baseCost >= end * t && baseCost < (end + unit) * t);
            if (target === 1) assert.equal(result.maxCommon, null);
            else {
              const diff = (result.maxCommon - BigInt(spec.common)) * unit;
              assert.ok(baseCost + diff >= (altCost + diff) * t);
              assert.ok(baseCost + diff + unit < (altCost + diff + unit) * t);
            }
            n++;
          }
const fake = {
  poll5: { bytes: 100_000_000, cpu_us: 10, short: 20, long: 22, frames: 1 },
  shared: { bytes: 1_000_000, cpu_us: 11, short: 30, long: 40, frames: 1 },
};
for (const target of [1, 10, 100]) {
  const extra = 100 / target - 1;
  assert.equal(calc({ target, perSec: 0, extra, miss: 18 }, fake).goal, true);
  assert.equal(calc({ target, perSec: 0, extra: extra + 1 }, fake).goal, false);
  assert.equal(calc({ target, perSec: 0, extra, miss: 19 }, fake).goal, false);
}
assert.equal(
  calc({}, { ...fake, poll5: { ...fake.poll5, long: 0, short: 0 } }).goal,
  false,
);
assert.throws(() =>
  calc({}, { ...fake, shared: { ...fake.shared, short: 120 } }),
);
console.log(
  "FirstWire verified",
  n,
  "estimates across 30 pairs at both price durations, target boundaries and invalid inputs.",
);
if (process.argv.includes("--data-only")) process.exit(0);

async function browser() {
  const b = await require("playwright").chromium.launch({
    args: ["--disable-gpu"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await b.newPage({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => errors.push(r.url()));
    page.setDefaultTimeout(4000);
    await page.setContent(html);
    const el = (id) => page.locator("#" + id);
    const txt = (id) => el(id).textContent();
    const fill = (id, v) => el(id).fill(String(v));
    const click = (id) => el(id).click();
    const select = (id, v) => el(id).selectOption(v);
    const fmt = (x) => x.toLocaleString("ko-KR");
    const valid = async (spec = defaults) => {
      const result = calc(spec);
      assert.equal(await el("answers").isVisible(), true);
      assert.equal(await el("issue").isVisible(), false);
      assert.equal(await el("from").inputValue(), spec.from);
      assert.equal(await el("to").inputValue(), spec.to);
      assert.equal(
        await txt("pair"),
        fmt(result.start) + "건 → " + fmt(result.end) + "건",
      );
      assert.equal(await txt("aBytes"), fmt(source[spec.from].bytes) + "B");
      assert.equal(await txt("bUs"), fmt(source[spec.to].cpu_us) + "µs");
      assert.equal((await txt("badge")) === "두 조건 충족", result.goal);
      assert.equal(await el(spec.period).getAttribute("aria-pressed"), "true");
    };
    const invalid = async () => {
      assert.equal(await el("answers").isVisible(), false);
      assert.equal(await el("decision").isVisible(), false);
      assert.equal(await el("issue").isVisible(), true);
      assert.equal(await el("copy").isDisabled(), true);
      assert.equal(await el("summary").inputValue(), "");
    };
    await valid();
    const cta = page.locator(".nav a");
    assert.ok(
      await cta.evaluate(
        (e) =>
          getComputedStyle(e).color !== getComputedStyle(e).backgroundColor,
      ),
    );
    await click("fast");
    await valid({ ...defaults, from: "public", to: "cursor1" });
    await click("reset");
    await el("short").press("Enter");
    await valid({ ...defaults, period: "short" });
    await click("long");
    await click("copy");
    assert.equal(await el("fallback").isVisible(), true);
    const first = JSON.parse(await el("summary").inputValue());
    assert.deepEqual(first.settings, defaults);
    assert.equal(first.result.hit_margin, calc().margin);
    assert.equal(first.result.check_nano_points, String(calc().a.total));
    await fill("extra", "11e2");
    await invalid();
    await click("reset");
    await click("cpuOnly");
    await fill("perSec", 0);
    await invalid();
    await click("networkOnly");
    await valid({ ...defaults, perSec: 0 });
    await click("example");
    await valid();
    const initial = calc();
    if (initial.maxExtra >= 0n) {
      await click("toLimit");
      assert.equal(await el("extra").inputValue(), String(initial.maxExtra));
      await click("more");
      assert.match(await txt("badge"), /비용 목표 미달|두 조건 미달/);
      await click("reset");
    }
    if (initial.margin >= 0) {
      await fill("miss", initial.margin);
      assert.match(await txt("tolerance"), /역전/);
      await click("drop");
      assert.match(await txt("hits"), /1건 덜/);
    }
    await fill("miss", source.shared.long + 1);
    await invalid();
    await click("reset");
    await select("to", "poll5");
    await valid({ ...defaults, from: "shared", to: "poll5" });
    await select("from", "poll5");
    await valid();
    for (const from of keys)
      for (const to of keys)
        if (from !== to) {
          await select("from", from);
          await select("to", to);
          for (const period of ["short", "long"]) {
            await click(period);
            await valid({ ...defaults, from, to, period });
          }
        }
    await click("reset");
    await click("hundred");
    await valid({ ...defaults, target: 100 });
    await click("one");
    await valid({ ...defaults, target: 1 });
    const widths = [
      280, 300, 320, 329, 330, 360, 390, 410, 411, 470, 550, 610, 611, 740, 750,
      751, 820, 920, 921, 960, 1060, 1061, 1120, 1280, 1440,
    ];
    await page.locator("summary").click();
    for (const state of ["default", "longNames", "large"]) {
      await click("reset");
      if (state === "longNames") {
        await select("from", "cursor5");
        await select("to", "cursor1");
        await click("hundred");
      }
      if (state === "large") {
        for (const k of ["perGB", "perSec", "common", "extra"])
          await fill(k, upper);
        await fill("miss", source.shared.long);
      }
      for (const width of widths) {
        await page.setViewportSize({ width, height: 810 });
        const broken = await page.evaluate(() =>
          [
            document.documentElement,
            ...document.querySelectorAll(
              "section,header,main,.inputs,.group,.buttons,.readout,.labels,.rail,.tile,.stat,.figure,.line,.nav,button,select,label,details,summary",
            ),
          ]
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => [
              el.id || el.className || el.tagName,
              el.scrollWidth,
              el.clientWidth,
            ]),
        );
        assert.deepEqual(
          broken,
          [],
          state + " " + width + "px " + JSON.stringify(broken),
        );
      }
    }
    await click("reset");
    await page.evaluate(() =>
      Object.defineProperty(navigator, "clipboard", {
        configurable: true,
        value: {
          writeText: async (s) => {
            window.copied = s;
          },
        },
      }),
    );
    await click("copy");
    assert.deepEqual(
      JSON.parse(await page.evaluate(() => window.copied)),
      first,
    );
    await page.evaluate(() =>
      Object.defineProperty(navigator, "clipboard", {
        configurable: true,
        value: {
          writeText: () => new Promise((res, rej) => (window.failCopy = rej)),
        },
      }),
    );
    await click("copy");
    await click("short");
    await page.evaluate(() => window.failCopy(new Error()));
    assert.equal(await el("fallback").isVisible(), false);
    assert.deepEqual(errors, []);
    console.log(
      "Offline Chromium passed FirstWire, 30 directional comparisons, 3 layouts at",
      widths.length,
      "widths, keyboard, cost and reach thresholds, stale copy.",
    );
  } finally {
    await b.close();
  }
}
browser().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
