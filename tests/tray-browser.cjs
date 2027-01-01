"use strict";
const assert = require("node:assert/strict"),
  path = require("node:path");
const { pathToFileURL } = require("node:url"),
  { chromium } = require("playwright");
const shops = require("../results/measured/tray-wire.json").stores;
const faults = require("../results/measured/tray-loss.json").cases;
const history = require("../results/tray-history.json").total.registered;
const url = pathToFileURL(path.resolve(__dirname, "../docs/tray.ko.html")).href;
const fmt = (n) => n.toLocaleString("ko-KR");
function exercise() {
  const el = (id) => document.getElementById(id),
    text = (id) => el(id).textContent;
  const options = (id) => Array.from(el(id).options, (o) => o.value);
  function select(id, v) {
    el(id).value = v;
    el(id).dispatchEvent(new Event("change", { bubbles: true }));
    if (
      document.documentElement.scrollWidth > innerWidth ||
      Array.from(
        document.querySelectorAll("header,main,section,.controls,.command,.result,.chart,.bar,table"),
      ).some((n) => n.scrollWidth > n.clientWidth + 1)
    )
      throw Error("Overflow " + innerWidth + " " + id + " " + v);
  }
  const wire = [],
    model = [],
    loss = [];
  for (const key of options("case"))
    for (const cap of options("cap")) {
      select("case", key);
      select("cap", cap);
      const bars = Array.from(document.querySelectorAll(".rail"), (r) => ({
        width: r.getBoundingClientRect().width,
        parts: Array.from(r.children, (i) => [i.getBoundingClientRect().width, i.title]),
        label: r.previousElementSibling.textContent,
      }));
      wire.push({
        key,
        cap: +cap,
        bars,
        success: text("success"),
        total: text("total"),
        private: text("private"),
        times: ["first0", "first1", "last0", "last1", "end0", "end1"].map(text),
      });
    }
  for (const size of options("size"))
    for (const limit of options("limit")) {
      select("size", size);
      select("limit", limit);
      model.push({
        size,
        limit: +limit,
        calls: text("calls"),
        saving: text("saving"),
        density: text("density"),
        history: text("history"),
      });
    }
  for (const key of options("loss"))
    for (const cap of options("bundle")) {
      select("loss", key);
      select("bundle", cap);
      loss.push({
        key,
        cap: +cap,
        recovered: text("recovered"),
        risk: text("risk"),
        dots: el("dots").childElementCount,
        extra: document.querySelectorAll(".retry").length,
      });
    }
  return { wire, model, loss };
}
function validate({ wire, model, loss }) {
  assert.deepEqual([wire.length, model.length, loss.length], [9, 20, 12]);
  for (const row of wire) {
    const find = (cap) =>
      shops.map((s) => s.cases.find((x) => x.kind === row.key && x.batchSize === cap));
    const [a] = find(1),
      [b] = find(row.cap);
    assert.equal(row.total, (a.total / b.total).toFixed(2) + "배");
    assert.equal(row.private, (a.privateBytes / b.privateBytes).toFixed(2) + "배");
    assert.equal(row.success, "카트 " + b.cartCount + "건 확인 · 후보 " + b.reports.length + "건");
    assert.deepEqual(
      row.times,
      ["firstMs", "lastMs", "elapsedMs"].flatMap((field) =>
        [1, row.cap].map((cap) => {
          const values = find(cap).map((x) => x.timing[field]);
          if (values.includes(null)) return "없음";
          return [...new Set(values)]
            .sort((a, b) => a - b)
            .map(fmt)
            .join("~");
        }),
      ),
    );
    for (const [i, s] of [a, b].entries()) {
      const { width, label, parts } = row.bars[i];
      assert(
        width > 0 && label.includes(s.checks.length + "회") && label.endsWith(fmt(s.total) + " B"),
      );
      for (const [k, bytes] of [s.publicRequest + s.publicResponse, s.privateBytes].entries()) {
        assert.equal(parts[k][1], fmt(bytes) + " B");
        assert(Math.abs((width * bytes) / a.total - parts[k][0]) < 1);
      }
    }
  }
  for (const m of model) {
    const d = history[m.size],
      x = d.cases.always.item10;
    const calls = x.sizes.reduce((total, n, i) => total + n * Math.ceil(i / m.limit), 0);
    const base = x.first + x.retry;
    assert.equal(m.calls, fmt(base) + " → " + fmt(calls) + "회");
    assert.equal(
      m.saving,
      calls === base ? "요청 수 동일" : ((1 - calls / base) * 100).toFixed(2) + "% 감소",
    );
    assert(
      m.density.includes((base / calls).toFixed(2)) &&
        m.density.includes((d.items / d.devices).toFixed(2)),
    );
    assert(m.history.includes(fmt(x.first - x.failed + x.retry)));
  }
  for (const r of loss) {
    const lookup = (retry) =>
      faults.find((x) => x.batchSize === r.cap && x.loss === r.key && x.retry === retry);
    const first = lookup(false).reports.length,
      last = lookup(r.key !== "none");
    assert.equal(r.recovered, first + " → " + last.reports.length + "건");
    assert.equal(r.dots, last.reports.length);
    assert.equal(r.extra, r.dots - first);
    assert(r.risk.includes("총 " + last.cartCount + "번"));
  }
}
async function verify(browser, width) {
  const page = await browser.newPage({
    viewport: { width, height: 900 },
    offline: true,
    serviceWorkers: "block",
  });
  const requests = [],
    errors = [];
  page.on("request", (r) => requests.push(r.url()));
  page.on("pageerror", (e) => errors.push(e.message));
  try {
    await page.goto(url);
    assert.match(
      await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute("content"),
      /connect-src 'none'/,
    );
    assert.equal(await page.locator("a").getAttribute("href"), "./tray-display.ko.html");
    assert.equal(await page.textContent("#cmd"), "node tools/tray_demo.cjs --allow-local");
    const initial = await page.textContent("main");
    assert(initial.includes("4.78배") && initial.includes("9.53배"));
    await page.click("summary");
    validate(await page.evaluate(exercise));
    await page.click("#copy");
    await page.waitForFunction(() => document.getElementById("copy").textContent !== "복사");
    await page.click("#reset");
    await page.click("summary");
    assert.equal(await page.textContent("main"), initial);
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
    if (width === 1280 && process.argv.includes("--preview")) {
      await page.mouse.move(1, 1);
      await page.screenshot({
        path: path.resolve(__dirname, "../artifacts/OfferWatch-tray.ko.png"),
        fullPage: true,
      });
    }
    console.log(width, "9 HTTP, 20 history, 12 loss scenarios, copy and reset, offline");
  } finally {
    await page.close();
  }
}
(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([360, 570, 800, 1280].map((w) => verify(browser, w)));
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
