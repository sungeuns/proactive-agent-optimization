"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const history = require("../results/refill-history.json").total;
const costs = require("../results/refill-cost.json");
const wire = require("../results/measured/refill-wire.json").cases;
const url = pathToFileURL(path.resolve(__dirname, "../docs/refill.ko.html")).href;
const fmt = (n) => n.toLocaleString("ko-KR");
const mb = (n) => (n / 1e6).toFixed(2);
const range = ([lo, hi], format) => (lo === hi ? format(lo) : [lo, hi].map(format).join("~"));

// The browser reads only its rendered DOM. All expectations come from
// the original results files, independently of the embedded page projection.
function exerciseControls() {
  const el = (id) => document.getElementById(id);
  const options = (id) => Array.from(el(id).options, (o) => o.value);
  const choose = (id, value) => {
    if (el(id).value === value) return;
    el(id).value = value;
    el(id).dispatchEvent(new Event("change", { bubbles: true }));
  };
  const text = (id) => el(id).textContent;
  const bars = (id) =>
    Array.from(el(id).children, (bar) => {
      const get = (s) => bar.querySelector(s);
      const width = (s) => get(s).getBoundingClientRect().width;
      return {
        label: get("b").firstChild.textContent,
        opens: get("small").textContent,
        data: [bar.dataset.bytes, bar.dataset.opens],
        amount: get(".value").textContent,
        title: get(".value").title,
        pixels: [".rail", ".base", ".uncertain"].map(width),
      };
    });
  const model = [],
    http = [];
  const checkFit = () => {
    if (
      document.documentElement.scrollWidth > innerWidth ||
      [...document.querySelectorAll("header,.panel,.intro,.bar,.note")].some(
        (x) => x.scrollWidth > x.clientWidth + 1,
      )
    )
      throw Error("Horizontal overflow at " + innerWidth);
  };
  for (const schedule of options("online"))
    for (const risk of options("risk"))
      for (const mode of options("mode"))
        for (const beat of options("beat")) {
          choose("online", schedule);
          choose("risk", risk);
          choose("mode", mode);
          choose("beat", beat);
          checkFit();
          model.push({
            schedule,
            risk,
            mode,
            beat: Number(beat),
            bars: bars("history"),
            stats: ["extra", "early", "lost", "gain", "sooner", "loss"].map(text),
            advice: text("advice"),
            outcome: text("outcome"),
          });
        }
  for (const count of options("count")) {
    choose("count", count);
    for (const fault of count === "sparse" ? ["one"] : options("fault")) {
      if (!el("fault").disabled) choose("fault", fault);
      checkFit();
      const carts = ["0", "96", "97", "5052", "5333", "100000000", "-1", "", "1.5", "100000001"].map(
        (value) => {
          el("cart").value = value;
          el("cart").dispatchEvent(new Event("input", { bubbles: true }));
          checkFit();
          return { value, combined: text("combined"), threshold: text("threshold") };
        },
      );
      http.push({
        carts,
        count,
        fault,
        selected: el("fault").value,
        disabled: el("fault").disabled,
        bars: bars("wire"),
        actual: text("actual"),
        limit: text("limit"),
      });
    }
  }
  return { model, http };
}
function verifyBars(bars, expected, historyMode) {
  assert.equal(bars.length, expected.length);
  const max = Math.max(...expected.map((x) => x.bytes[1]));
  for (const [i, { label, opens, bytes }] of expected.entries()) {
    const b = bars[i];
    assert.equal(b.label, label);
    assert.deepEqual(b.data, [bytes.join(","), String(opens)]);
    assert.equal(b.opens, "연결 " + fmt(opens) + "회");
    assert.equal(b.title, range(bytes, fmt) + " 바이트");
    assert.equal(b.amount, historyMode ? range(bytes, mb) + " MB" : fmt(bytes[0]) + " B");
    const [rail, base, extra] = b.pixels;
    assert(rail > 0 && Math.abs(base - (rail * bytes[0]) / max) < 1);
    assert(Math.abs(base + extra - (rail * bytes[1]) / max) < 1);
  }
}
function verifyModel({ schedule, risk, mode, beat, bars, stats, advice, outcome }) {
  const sample = history.cases[schedule][risk];
  const fees = costs.cases[schedule][risk][mode];
  const { methods, possible, eligible, failed } = sample;
  const { ever, first, delayedDays } = methods.adjacent;
  const sooner = ever - first;
  assert.deepEqual(stats.slice(0, 4), [
    fmt(possible - ever) + "건",
    fmt(sooner) + "건",
    fmt(eligible - possible) + "건",
    fmt(ever) + "건 → " + fmt(possible) + "건",
  ]);
  assert(stats[4].includes(sooner ? (delayedDays / sooner).toFixed(2) + "일" : "같습니다"));
  assert(stats[5].includes(fmt(failed) + "건"));
  assert.deepEqual(
    outcome.match(/\d+(?:,\d+)*/g),
    [eligible, possible, methods.refill.attempts, first, ever].map(fmt),
  );
  const [lo, hi] = fees.repeatMinusRefill;
  if (["odd", "even"].includes(schedule)) assert.match(advice, /1바이트/);
  else if (lo > 0) {
    assert.match(advice, /다시 연결하면/);
    assert(advice.includes(range([lo, hi], mb) + " MB"));
  } else if (hi < 0) {
    assert.match(advice, /한 번 더 보내면/);
    assert(advice.includes(range([-hi, -lo], mb) + " MB"));
  } else assert.match(advice, /겹칩니다/);
  verifyBars(
    bars,
    [
      ["refill", "실패 후 다시 연결"],
      ["repeat", "매장이 한 번 더 전송"],
      ["all", "매회 전체 할인 전송"],
    ].map(([key, label]) => ({
      label,
      opens: methods[key][mode][0],
      bytes: fees.traffic[key][costs.heartbeats.indexOf(beat)],
    })),
    true,
  );
}
function verifyHTTP({ count, fault, selected, disabled, bars, actual, limit, carts }) {
  const sparse = count === "sparse",
    n = sparse ? 25 : Number(count);
  assert.equal(disabled, sparse);
  assert.equal(selected, fault);
  const matches = wire.filter((x) => x.sparse === sparse && x.n === n && x.problem === fault);
  const labels = {
    separate: "상품별 재접속",
    shared: "공유 후 재접속",
    repeat: "공유 후 한 번 더 전송",
  };
  assert.equal(matches.length, n === 100 ? 2 : 3);
  verifyBars(
    bars,
    matches.map(({ arm, links, total }) => ({
      label: labels[arm],
      opens: links,
      bytes: [total, total],
    })),
    false,
  );
  const totals = Object.fromEntries(matches.map((x) => [x.arm, x.total]));
  const original = totals.separate ?? totals.shared,
    calls = matches[0].calls;
  const limitB = Math.floor((original - 10 * totals.repeat) / (9 * calls));
  for (const { value, combined, threshold } of carts) {
    const c = Number(value);
    if (!value || !Number.isInteger(c) || c < 0 || c > 1e8) {
      assert.match(combined, /정수로 입력/);
      continue;
    }
    const a = original + calls * c,
      b = totals.repeat + calls * c;
    assert(combined.includes(fmt(a) + " B"));
    assert(combined.includes(fmt(b) + " B"));
    assert(combined.endsWith((a / b).toFixed(3) + "배"));
    assert.equal(a >= 10 * b, c <= limitB);
    if (limitB < 0) assert.match(threshold, /차이가 나지/);
    else assert(threshold.includes(" " + fmt(limitB) + "바이트 이하"));
  }
  if (fault === "none") {
    assert.equal(totals.shared - totals.repeat, 1);
    assert.match(actual, /1바이트/);
  } else {
    const expected = n > 1 && totals.separate ? [totals.separate, totals.shared] : [totals.shared];
    assert.deepEqual(
      actual.match(/[0-9]+\.\d+배/g),
      expected.map((x) => (x / totals.repeat).toFixed(2) + "배"),
    );
  }
  for (const x of matches) {
    assert(limit.includes(x.calls + "번"));
    assert(limit.includes(x.first + x.second + "건씩"));
  }
  if (sparse) assert.match(limit, /24개/);
  if (n === 100) assert.match(limit, /32개/);
}
async function exercise(browser, width, preview) {
  const page = await browser.newPage({
    viewport: { width, height: 910 },
    serviceWorkers: "block",
    offline: true,
  });
  const network = [],
    errors = [];
  page.setDefaultTimeout(5000);
  page.on("request", (r) => network.push(r.url()));
  page.on("pageerror", (e) => errors.push(e.message));
  const snapshot = () =>
    page.evaluate(() => ({
      values: Array.from(document.querySelectorAll("select"), (s) => [s.value, s.disabled]),
      cost: document.getElementById("cart").value,
      content: document.querySelector("main").textContent,
      overflow: document.documentElement.scrollWidth > innerWidth,
    }));
  try {
    await page.goto(url);
    const first = await snapshot();
    assert.equal(first.overflow, false);
    assert.equal(first.cost, "5052");
    assert(first.content.includes("5,052~5,333바이트"));
    assert(first.content.includes("1.276배"));
    assert.deepEqual(
      first.values,
      ["item10", "always", "shared", "0", "25", "one"].map((s) => [s, false]),
    );
    await page.click("summary");
    const { model, http } = await page.evaluate(exerciseControls);
    assert.equal(model.length, 128);
    assert.equal(new Set(model.map((x) => [x.schedule, x.risk, x.mode, x.beat].join("/"))).size, 128);
    assert.equal(http.length, 16);
    assert.equal(new Set(http.map((x) => x.count + "/" + x.fault)).size, 16);
    model.forEach(verifyModel);
    http.forEach(verifyHTTP);
    await page.selectOption("#count", "sparse");
    assert(await page.isDisabled("#fault"));
    await page.click("#reset");
    assert.deepEqual(await snapshot(), first);
    await page.click("summary");
    if (preview && width === 1280)
      await page.screenshot({
        path: path.resolve(__dirname, "../artifacts/OfferWatch-refill.ko.png"),
        fullPage: true,
      });
    assert.deepEqual(network, [url]);
    assert.deepEqual(errors, []);
    console.log(
      width,
      "128 model combinations, 16 HTTP controls, 160 cart costs, reset, no overflow, offline",
    );
  } finally {
    await page.close();
  }
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all(
      [360, 570, 800, 1280].map((w) => exercise(browser, w, process.argv.includes("--preview"))),
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
