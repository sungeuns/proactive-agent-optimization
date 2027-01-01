"use strict";

// Optional Chromium parity check. Use only the recorded, synthetic Woo fixture.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {createHash} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {chromium} = require("playwright");
const {PNG} = require("pngjs");

const root = resolve(__dirname, "..");
const progress = process.argv[2] === "--progress";
assert.equal(
  process.argv.length,
  progress ? 3 : 2,
  "Usage: node tests/start-pages.cjs [--progress]",
);
const fixture = progress ? "artifacts/start-progress.json" : "results/woo-start-trial.json";
const {trials, lanes} = JSON.parse(readFileSync(resolve(root, fixture), "utf8"));
assert.deepEqual(lanes, ["html", "native", "plain", "offer", "time", "language", "json", "signal"]);
const examples = ["2032-01-01T01:02:03Z", "2032-12-31T23:59:59Z"];
const widths = [320, 1280];

function templates() {
  // Rebuild the exact trial inputs using the advertised start, including shifted sales.
  const input = {
    examples,
    trials: trials.map(({spec, source, base}) => ({spec, source, base})),
  };
  const program = `
import json, sys
from tools.sale_times import render
from optional.woo.start_trial import CASES, pages
data = json.load(sys.stdin)
fixtures = []
for stamp in data["examples"]:
    for ko in (False, True):
        hint = {"sku":"UTC", "validFrom":stamp}
        fixtures.append({k:render(hint, style, ko) for k,style in
                         (("c","plain"),("d","markup"),("e","time"),("g","json"))})
for row in data["trials"]:
    _, ko, ad, _ = row["spec"]
    origin = row["base"] // 1000
    fixtures.append(pages(row["source"], origin+ad, origin, ko))
print(json.dumps({"fixtures":fixtures,"cases":CASES}))
`;
  const result = JSON.parse(
    execFileSync("python3", ["-B", "-c", program], {
      cwd: root,
      input: JSON.stringify(input),
      encoding: "utf8",
      timeout: 15000,
    }),
  );
  assert.ok(trials.length > 0);
  assert.deepEqual(
    trials.map((t) => t.spec),
    progress ? result.cases.slice(0, trials.length) : result.cases,
  );
  assert.equal(result.fixtures.length, examples.length * 2 + trials.length);
  return result.fixtures;
}

async function render(page, source) {
  assert.ok(typeof source === "string" && source.length > 0 && source.length < 16384);
  await page.setContent(
    '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><body>' +
      source,
  );
  const data = await page.evaluate(async () => {
    await document.fonts.ready;
    return {
      visible: document.body.innerText,
      overflow: document.documentElement.scrollWidth > innerWidth,
      scripts: Array.from(document.scripts, (tag) => [tag.type, tag.textContent]),
      times: Array.from(document.querySelectorAll("time"), (tag) => [tag.dateTime, tag.innerText]),
    };
  });
  assert.equal(data.overflow, false, "Unexpected horizontal overflow");
  assert.ok(data.visible.trim());
  const image = PNG.sync.read(await page.screenshot({fullPage: true, animations: "disabled"}));
  const pixels = createHash("sha256").update(image.data).digest("hex");
  return {...data, pixels: [image.width, image.height, pixels]};
}

function same(left, right, label) {
  assert.equal(right.visible, left.visible, label + " text changed");
  assert.deepEqual(right.pixels, left.pixels, label + " pixels changed");
}

function graph(page) {
  assert.equal(page.scripts.length, 1);
  assert.equal(page.scripts[0][0], "application/ld+json");
  assert.deepEqual(page.times, []);
  return JSON.parse(page.scripts[0][1]);
}

function visibleTime(stamp, ko) {
  if (!ko) return stamp.slice(0, 10) + " " + stamp.slice(11, 19) + " UTC";
  const t = new Date(Date.parse(stamp) + 9 * 3600000).toISOString();
  return (
    t.slice(0, 4) +
    "년 " +
    t.slice(5, 7) +
    "월 " +
    t.slice(8, 10) +
    "일 " +
    t.slice(11, 13) +
    "시 " +
    t.slice(14, 16) +
    "분 " +
    t.slice(17, 19) +
    "초 (한국 시각)"
  );
}

async function verify(page, row, index, width) {
  const trial = trials[index - examples.length * 2];
  const ko = trial ? trial.spec[1] : index % 2 === 1;
  const stamp = trial
    ? new Date(trial.base + trial.spec[2] * 1000).toISOString().replace(".000Z", "Z")
    : examples[Math.floor(index / 2)];
  const label = [width, index, stamp, ko ? "KST" : "UTC"].join(" ");
  const visible = visibleTime(stamp, ko);
  const plain = await render(page, row.c);
  const markup = await render(page, row.d);
  const timed = await render(page, row.e);
  same(plain, markup, label + " Offer");
  same(plain, timed, label + " time");
  assert.deepEqual(plain.scripts, []);
  assert.deepEqual(plain.times, []);
  const notice = "UTC 할인 시작 예정 · " + visible;
  assert.equal(plain.visible, trial ? "150,000₩\n\n" + notice : notice, label);
  assert.deepEqual(timed.scripts, []);
  assert.deepEqual(timed.times, [[stamp, visible]]);
  const hint = {sku: "UTC", validFrom: stamp};
  assert.deepEqual(graph(markup), {"@context": "https://schema.org", "@type": "Offer", ...hint});
  assert.deepEqual(JSON.parse(row.g), hint);

  if (trial) {
    assert.equal(row.a, trial.source.html);
    assert.equal(row.b, trial.source.markup);
    assert.equal(row.f, row.c);
    const html = await render(page, row.a);
    const native = await render(page, row.b);
    same(html, native, label + " native Product");
    assert.equal(html.visible, "150,000₩");
    assert.deepEqual(html.scripts, []);
    assert.deepEqual(html.times, []);
    const product = graph(native);
    assert.equal(product["@type"], "Product");
    assert.equal(product.sku, "UTC");
    assert.equal(product.offers.length, 1);
    const offer = product.offers[0];
    assert.equal(offer["@type"], "Offer");
    assert.equal(offer.priceCurrency, "KRW");
    assert.equal(offer.price, "150000");
    assert.ok(offer.priceValidUntil);
    assert.doesNotMatch(JSON.stringify(product), /"(?:validFrom|availabilityStarts)"\s*:/);
    assert.notDeepEqual(native.pixels, plain.pixels, label + " announcement invisible");
    // The recorder schedules checks 550 and 2550 ms after the announced opening.
    const intended = [550, 2550].map((delay) => Date.parse(stamp) - trial.base + delay);
    for (const key of ["d", "e", "f", "g"]) assert.deepEqual(trial.checks[key], intended);
    for (const key of ["a", "b"]) assert.deepEqual(trial.checks[key], [2550, 8550]);
    assert.deepEqual(trial.checks.c, ko ? [2550, 8550] : intended);
  }
}

async function run() {
  const fixtures = templates();
  const browser = await chromium.launch({headless: true});
  try {
    const context = await browser.newContext({
      deviceScaleFactor: 1,
      timezoneId: "Asia/Seoul",
      locale: "ko-KR",
      javaScriptEnabled: false,
      offline: true,
      serviceWorkers: "block",
    });
    let requests = 0;
    context.on("request", () => requests++);
    await context.route("**/*", (route) => route.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    for (const width of widths) {
      await page.setViewportSize({width, height: 620});
      for (const [index, row] of fixtures.entries()) await verify(page, row, index, width);
    }
    assert.equal(page.url(), "about:blank");
    assert.equal(context.pages().length, 1);
    assert.equal(requests, 0);
    await context.close();
    console.log(
      JSON.stringify({
        fixture,
        chromium: browser.version(),
        widths,
        requests,
        announcementTriples: fixtures.length * widths.length,
        nativePairs: trials.length * widths.length,
      }),
    );
  } finally {
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
