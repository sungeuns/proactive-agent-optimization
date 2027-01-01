"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstbadge.ko.html");
const html = fs.readFileSync(file, "utf8");
const fixtures = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../examples/firstbadge.json"),
    "utf8",
  ),
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  model,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|localStorage|sessionStorage|sendBeacon|XMLHttpRequest|innerHTML|indexedDB|eval)\b|https?:\/\//,
);
assert(fixtures.length >= 5);
const fields = (d) => ({
  store: d.store,
  sku: d.sku,
  first: String(d.first),
  prices: d.prices.join("\n"),
});
const articles = fixtures.map((r) => r.data);
const source = fields(articles[0]);
const rawInputs = [
  { prices: "" },
  { prices: "000" },
  { prices: "1\n\n3" },
  { prices: "0" },
  { prices: "1,20" },
  { prices: "1.5" },
  { prices: "5\n-3" },
  { prices: "1e5" },
  { prices: "105000,120000,105000" },
  { prices: "1 ".repeat(3000) },
  { prices: "110,000원\n120,000.00원" },
  { prices: "1,000,000,000원" },
  { prices: "１２３" },
  { prices: "1\t\t3" },
  { prices: Array(11).fill(1).join("\n") },
  { first: "0" },
  { first: "12.0" },
  { first: "1,000" },
  { first: "999999998" },
  { first: "-1" },
  { first: "02" },
  { first: "1000000000" },
  { first: "1 " },
  { store: "" },
  { sku: "bad name" },
  { store: "x".repeat(49) },
  { sku: "a".repeat(49) },
  { store: "<a>" },
  { sku: "'><script>1</script>" },
  { store: "줄" },
  { sku: "777\n" },
  { store: 'ok"' },
];
for (const bad of rawInputs) {
  const actual = model.make({ ...source, ...bad });
  assert.equal(actual.field, Object.keys(bad)[0], JSON.stringify(bad));
  assert.equal(actual.html, undefined);
  assert.equal(actual.json, undefined);
}
function expected(data, prior, limit) {
  if (prior < data.first) return "unknown";
  if (prior > data.last) return "older";
  if (prior === data.last) return "seen";
  const steps = data.prices.slice(prior - data.first);
  if (steps.at(-1) > limit) return "over";
  if (steps[0] > limit) return "new";
  for (let i = 1; i < steps.length; i++)
    if (steps[i - 1] > limit && steps[i] <= limit) return "again";
  return "same";
}
let checked = 0;
function thresholds(data) {
  const candidates = new Set([1, 110000, 999999999]);
  for (const p of data.prices)
    for (const n of [p - 1, p, p + 1]) if (n >= 1 && n < 1e9) candidates.add(n);
  for (
    let pos = Math.max(1, data.first - 1);
    pos <= Math.min(999999999, data.last + 1);
    pos++
  ) {
    for (const limit of candidates) {
      const answer = model.judge(data, String(pos), String(limit));
      assert.equal(
        answer.code,
        expected(data, pos, limit),
        JSON.stringify([data, pos, limit]),
      );
      checked++;
    }
  }
}
for (const f of fixtures) {
  const data = f.data,
    input = fields(data);
  for (const raw of [
    input.prices,
    data.prices.join("\t"),
    data.prices.join("\r\n"),
    data.prices.map((x) => x.toLocaleString("en-US") + "원").join(" → "),
  ]) {
    const result = model.make({ ...input, prices: raw });
    assert.equal(result.html, f.html);
    assert.equal(result.json, JSON.stringify(data));
    assert.deepEqual(JSON.parse(result.json), data);
    assert(f.html.endsWith(">" + result.line + "</p>"));
  }
  thresholds(data);
}
for (let i = 0; i < 240; i++) {
  const first = i * 51 + 1;
  const prices = Array.from(
    { length: 1 + (i % 10) },
    (_, j) => 1 + ((j * 11 + i * 3) % 29) * 1001,
  );
  const result = model.make({
    store: "x".repeat(48),
    sku: "A".repeat(48),
    first: String(first),
    prices: prices.join("\n"),
  });
  assert.equal(result.data.last, first + prices.length - 1);
  thresholds(result.data);
}
for (const value of ["", "0", "-1", "0100", "1.2", "1000000000"]) {
  assert.equal(model.judge(articles[0], value, "50000").field, "cursor");
  assert.equal(model.judge(articles[0], "1", value).field, "cap");
}
console.log(
  "FirstBadge verified",
  fixtures.length,
  "Python fixtures in four notations,",
  checked,
  "cursor / cap decisions and",
  rawInputs.length,
  "invalid entries.",
);
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  const problems = [];
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1280, height: 900 },
      serviceWorkers: "block",
      acceptDownloads: true,
    });
    page.setDefaultTimeout(4500);
    const url = pathToFileURL(file).href;
    await page.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    page.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:"))
        problems.push(r.url());
    });
    page.on("pageerror", (e) => problems.push(e.message));
    await page.addInitScript(() => {
      // Never touch the host clipboard. Exercise both permission outcomes.
      window.copied = [];
      Object.defineProperty(navigator, "clipboard", {
        configurable: true,
        value: {
          async writeText(value) {
            if (window.rejectCopy) throw new Error("denied");
            window.copied.push(value);
          },
        },
      });
    });
    await page.goto(url);
    const el = (id) => page.locator("#" + id);
    const field = async (name, value) => el(name).fill(value);
    const value = () => el("source").inputValue();
    const verdict = () => el("result").getAttribute("data-code");
    const sample = (key) => page.locator('[data-sample="' + key + '"]').click();
    const fill = async (data) => {
      for (const [key, v] of Object.entries(fields(data))) await field(key, v);
    };
    async function compare(f, kind) {
      assert.equal(
        await value(),
        kind === "html" ? f.html : JSON.stringify(f.data),
      );
      assert.equal(
        await el("line").textContent(),
        model.make(fields(f.data)).line,
      );
      assert.equal(
        await el("amount").textContent(),
        Buffer.byteLength(await value()).toLocaleString("ko-KR") + " 바이트",
      );
      assert.equal(await el(kind).getAttribute("aria-pressed"), "true");
      assert(await el("copy").isEnabled());
      assert(await el("save").isEnabled());
    }
    async function transfer(kind) {
      const text = await value();
      await el("copy").click();
      assert.equal(await page.evaluate(() => window.copied.at(-1)), text);
      const pending = page.waitForEvent("download");
      await el("save").click();
      const file = await pending;
      assert.equal(file.suggestedFilename(), "firstbadge." + kind);
      assert.equal(fs.readFileSync(await file.path(), "utf8"), text);
    }
    await compare(fixtures[0], "html");
    assert.match(await el("how").textContent(), /상세 설명 맨 앞/);
    assert.match(await el("how").textContent(), /짧은 설명/);
    await transfer("html");
    for (const [i, f] of fixtures.entries()) {
      await fill(f.data);
      await el("html").click();
      await compare(f, "html");
      await field("cap", "73117");
      await field("cursor", "558902");
      await compare(f, "html");
      await el("json").press("Enter");
      await compare(f, "json");
      if (i === 0) await transfer("json");
      const { first, last } = f.data;
      for (const pos of [first, last]) {
        await field("cursor", String(pos));
        await field("cap", "110,000원");
        assert.equal(await verdict(), expected(f.data, pos, 110000));
        await compare(f, "json");
      }
    }
    await fill(articles[0]);
    await field("cap", "0");
    await compare(fixtures[0], "json");
    assert.equal(await el("cap").getAttribute("aria-invalid"), "true");
    assert.equal(await verdict(), "invalid");
    await el("html").click();
    for (const [key, status] of Object.entries({
      same: "same",
      new: "new",
      gap: "unknown",
      again: "again",
    })) {
      await sample(key);
      assert.equal(await verdict(), status);
      assert.equal(
        await page.locator("[data-sample][aria-pressed=true]").count(),
        1,
      );
    }
    await field("cursor", "4");
    assert.equal(await verdict(), "older");
    await field("cursor", "3");
    assert.equal(await verdict(), "seen");
    await field("cursor", "2");
    assert.equal(await verdict(), "new");
    await field("cursor", "1");
    for (const [cap, status] of [
      [104999, "over"],
      [105000, "again"],
      [119999, "again"],
      [120000, "same"],
    ]) {
      await field("cap", String(cap));
      assert.equal(await verdict(), status);
    }
    await compare(fixtures[0], "html");
    await page.evaluate(() => {
      window.rejectCopy = true;
    });
    await el("copy").press("Space");
    assert.match(await el("notice").textContent(), /선택/);
    assert.deepEqual(
      await el("source").evaluate((e) => [
        e.selectionStart,
        e.selectionEnd,
        e === document.activeElement,
      ]),
      [0, fixtures[0].html.length, true],
    );
    for (const [key, invalid] of [
      ["prices", "15,99"],
      ["store", "missing store"],
      ["sku", "<img onerror=1>"],
      ["first", "999999999"],
    ]) {
      await field(key, invalid);
      assert.equal(await value(), "");
      assert.equal(await el(key).getAttribute("aria-invalid"), "true");
      assert(await el("save").isDisabled());
      assert(await el("copy").isDisabled());
      assert.equal(await page.locator("img").count(), 0);
      assert.equal(await el("chart").isVisible(), false);
      await field(key, source[key]);
      await compare(fixtures[0], "html");
    }
    await sample("again");
    await page.locator("summary").press("Enter");
    assert.equal(await page.locator("details").evaluate((e) => e.open), true);
    const widths = [
      280, 300, 320, 350, 368, 370, 371, 375, 389, 390, 400, 414, 440, 480, 481,
      540, 640, 740, 768, 800, 810, 811, 820, 880, 900, 949, 950, 951, 1030,
      1120, 1280, 1440,
    ];
    for (const variant of ["initial", "long", "fail"]) {
      if (variant === "long") {
        await fill({
          store: "SHOP".repeat(12),
          sku: "CASE".repeat(12),
          first: 999999990,
          prices: Array.from({ length: 10 }, (_, i) =>
            i % 2 === 0 ? 999999999 : 1,
          ),
        });
        await field("cursor", "999999990");
        await field("cap", "999999999");
      }
      if (variant === "fail") {
        await field("prices", "no");
        await field("cap", "000");
      }
      for (const width of widths) {
        await page.setViewportSize({ width, height: 830 });
        const layout = await page.evaluate(() => {
          const overflow = [...document.querySelectorAll("*:not(input)")]
            .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
            .map((e) => [
              e.tagName,
              e.className,
              e.id,
              e.scrollWidth,
              e.clientWidth,
            ]);
          const bars = [...document.querySelectorAll(".chart .track")].map(
            (b) => [
              b.getBoundingClientRect().left,
              b.getBoundingClientRect().width,
            ],
          );
          const ticks = [...document.querySelectorAll(".chart .tick")].map(
            (t) => t.getBoundingClientRect().left,
          );
          return { overflow, bars, ticks };
        });
        assert.deepEqual(
          layout.overflow,
          [],
          JSON.stringify({ variant, width, overflow: layout.overflow }),
        );
        if (variant !== "fail") {
          assert.equal(layout.bars.length, variant === "long" ? 10 : 3);
          assert.equal(
            new Set(layout.bars.map((pair) => pair.join("/"))).size,
            1,
            JSON.stringify({ variant, width, bars: layout.bars }),
          );
          assert(layout.bars.every((b) => b[1] >= 20));
          assert.equal(new Set(layout.ticks).size, 1);
        }
      }
    }
    assert.deepEqual(problems, []);
    console.log(
      "Offline Chromium verified both download bodies, clipboard mocks, examples, local-only checks, keyboard and 3 states at",
      widths.length,
      "viewport widths.",
    );
  } finally {
    await browser.close();
  }
}
if (process.argv[2] !== "--data-only")
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
