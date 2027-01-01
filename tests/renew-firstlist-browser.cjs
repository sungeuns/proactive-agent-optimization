"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const file = path.resolve(__dirname, "../docs/renew-firstlist.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML|indexedDB|EventSource|Notification)\b|https?:\/\//,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]+?)<\/script>/)[1] +
    "\nglobalThis.runs=examples;",
  model,
);
new vm.Script(html.match(/<script>([\s\S]+?)<\/script>/)[1]);
const normalize = (x) => JSON.parse(JSON.stringify(x));
const fixtures = normalize(model.runs);
const base = fixtures.burst;
const run = (c) => normalize(model.simulate(c));
// Independent replay. Fill physical 64-entry chunks, including the cursor's
// partial chunk. Keep only the last 64 chunks in the store. Read the actual
// retained IDs and individually test every watched ID against the group file.
function replay({ watch, cursor, mine, other, cycle, order }) {
  const events = mine + other;
  const marks = new Uint32Array(64);
  const log = [],
    needed = new Set(),
    pieces = [];
  let pageNum = Math.trunc(cursor / 64);
  const firstPage = pageNum;
  let active = new Array(cursor % 64).fill(0);
  if (active.length) pieces.push(active);
  const start = order === "first" ? 0 : other;
  let inside = 1,
    outside = watch + 1;
  const insideEnd = cycle ? Math.min(cycle, watch) : watch;
  const outsideEnd = watch + (cycle || 5000);
  for (let i = 0; i < events; i++) {
    const interested = i >= start && i < start + mine;
    const id = interested ? inside : outside;
    if (interested) {
      needed.add(id);
      if (++inside > insideEnd) inside = 1;
    } else if (++outside > outsideEnd) outside = watch + 1;
    marks[id % 64] = cursor + i + 1;
    if (active.length === 64) {
      active = [];
      pageNum++;
    }
    if (!active.length) {
      pieces.push(active);
      if (pieces.length > 64) pieces.shift();
    }
    active.push(id);
    log.push(id);
  }
  const recent = log.slice(-64);
  const seen = new Set(recent.filter((id) => id <= watch));
  const missed = [...needed].filter((id) => !seen.has(id));
  let grouped = 0;
  for (let id = 1; id <= watch; id++) if (marks[id % 64] > cursor) grouped++;
  const lastPage = active.length ? pageNum : pageNum - 1;
  const pages = events ? lastPage - firstPage + 1 : 0;
  const retained = events ? pieces.flat().filter((id) => id > 0) : [];
  const exact = new Set(retained.filter((id) => id <= watch));
  const gap = retained.length < events;
  if (!gap) assert.deepEqual(exact, needed);
  function row(items, files) {
    const products = Math.trunc((items + 99) / 100);
    return { items, products, files, total: products + files };
  }
  return {
    events,
    needed: needed.size,
    groups: marks.filter((t) => t > cursor).length,
    firstPage,
    lastPage,
    pages,
    tail: recent.map((id) => id <= watch),
    loss: missed.length,
    sample: missed.slice(0, 5),
    rows: [
      row(watch, 0),
      row(grouped, 1),
      row(events > recent.length ? watch : seen.size, 1),
      row(gap ? watch : exact.size, gap ? 1 : 1 + (events ? pieces.length : 0)),
    ],
  };
}
let trials = 0;
function check(c) {
  const result = run(c);
  assert.deepEqual(result, replay(c), JSON.stringify(c));
  assert(
    result.rows.every((r) => r.items >= result.needed && r.items <= c.watch),
  );
  trials++;
  return result;
}
const expected = {
  burst: [100, 101, 101, 4, 4],
  small: [1, 2, 2, 4, 4],
  exact: [100, 95, 2, 3, 0],
  repeat: [100, 3, 101, 4, 0],
  expired: [100, 101, 101, 101, 1],
  quiet: [100, 1, 1, 1, 0],
};
for (const [key, vector] of Object.entries(expected)) {
  const s = check(fixtures[key]);
  assert.deepEqual([...s.rows.map((r) => r.total), s.loss], vector, key);
}
const reordered = check({ ...base, order: "last" });
assert.equal(reordered.loss, 0);
assert.deepEqual(reordered.rows, run(base).rows);
assert.equal(check({ ...base, mine: 1 }).loss, 1);
assert.equal(check({ ...fixtures.expired, cursor: 0 }).rows[3].total, 66);
assert.equal(check({ ...fixtures.expired, cursor: 63 }).rows[3].total, 101);
assert.equal(check({ ...base, mine: 0, other: 1, watch: 64 }).rows[1].items, 1);
assert.equal(check({ ...base, mine: 0, other: 1, watch: 63 }).rows[1].items, 0);
for (const cursor of [0, 1, 32, 63, 64, 127, 9999])
  for (const mine of [0, 1, 4, 63, 64, 65, 99, 100, 101, 5000])
    for (const other of [
      0, 1, 60, 63, 64, 65, 128, 4032, 4095, 4096, 4097, 5000,
    ])
      for (const cycle of [0, 1, 4])
        for (const order of ["first", "last"])
          check({ ...base, cursor, mine, other, cycle, order });
let seed = 357;
function draw(n) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return Math.floor((seed / 4294967296) * n);
}
for (let i = 0; i < 1200; i++)
  check({
    watch: 1 + draw(50000),
    cursor: draw(10000),
    mine: draw(5001),
    other: draw(5001),
    cycle: [0, 1, 4][draw(3)],
    order: draw(2) ? "first" : "last",
  });
const errors = [
  ["watch", 0],
  ["watch", 50001],
  ["watch", "50"],
  ["cursor", 10000],
  ["cursor", 0.1],
  ["cursor", -1],
  ["mine", null],
  ["mine", -1],
  ["mine", 5001],
  ["other", Infinity],
  ["other", 5001],
  ["other", 1.5],
  ["cycle", 5],
  ["order", "unknown"],
];
for (const [key, v] of errors)
  assert.throws(() => run({ ...base, [key]: v }), /실습 범위/);
console.log(
  "FirstList matched",
  trials,
  "independent replays for four policies and one unsafe shortcut. Rejected",
  errors.length,
  "invalid inputs.",
);

async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1280, height: 900 },
      serviceWorkers: "block",
      offline: true,
    });
    const url = pathToFileURL(file).href;
    const failures = [];
    page.setDefaultTimeout(5000);
    await page.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    page.on("pageerror", (e) => failures.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) failures.push(r.url());
    });
    page.on("console", (msg) => {
      if (msg.type() === "error") failures.push(msg.text());
    });
    await page.goto(url);
    const el = (id) => page.locator("#" + id);
    const preset = (k) => page.locator('[data-case="' + k + '"]');
    const order = (k) => page.locator('[data-order="' + k + '"]');
    async function compare(c) {
      const s = replay(c);
      const data = await page.evaluate(() => {
        const all = (selector) =>
          Array.from(document.querySelectorAll(selector));
        const text = (id) => document.getElementById(id).textContent;
        return {
          cards: all("dd").map((n) => n.textContent),
          costs: all("tbody tr").map((tr) =>
            Array.from(tr.cells, (cell) => cell.textContent).slice(1),
          ),
          tape: all("#tape i").map((n) => n.className),
          loss: text("risk"),
          live: text("live"),
          threshold: text("threshold"),
          why: text("why"),
          order: document.querySelector('[data-order][aria-pressed="true"]')
            .dataset.order,
          bars: all(".row").map((n) => ({
            min: !n.querySelector("em").hidden,
            total: n.querySelector("b").textContent,
            sizes: Array.from(n.querySelectorAll("i"), (i) =>
              parseFloat(i.style.width),
            ),
          })),
        };
      });
      assert.deepEqual(
        data.cards,
        [c.watch, s.events, s.needed].map(
          (n, i) => n.toLocaleString("ko-KR") + (i === 1 ? "회" : "개"),
        ),
      );
      assert.equal(data.order, c.order);
      assert.deepEqual(
        data.tape,
        Array.from({ length: 64 }, (_, i) =>
          i >= s.tail.length ? "empty" : s.tail[i] ? "mine" : "other",
        ),
      );
      assert(data.live.includes(data.loss) && data.live.includes(data.why));
      const difference = s.rows[0].products - s.rows[3].products;
      if (difference) {
        assert(data.threshold.includes("파일 " + s.rows[3].files + "개"));
        assert(data.threshold.includes("상품 조회 " + difference + "회"));
      } else assert(data.threshold.includes("횟수가 같아요"));
      assert(
        data.loss.includes(
          s.loss
            ? s.loss.toLocaleString("ko-KR") + "개를 놓쳐요"
            : "누락이 없어요",
        ),
      );
      const totals = s.rows.map((r) => r.total);
      const max = Math.max(...totals),
        min = Math.min(...totals);
      assert.equal(data.costs.length, 4);
      for (let i = 0; i < 4; i++) {
        const r = s.rows[i],
          b = data.bars[i];
        assert.deepEqual(data.costs[i], [
          r.items.toLocaleString("ko-KR") + "개",
          r.products + "회",
          r.files + "회",
          r.total + "회",
        ]);
        assert.equal(b.min, r.total === min);
        assert.equal(b.total, r.total + "회");
        assert(Math.abs(b.sizes[0] - (100 * r.products) / max) < 0.001);
        assert(Math.abs(b.sizes[1] - (100 * r.files) / max) < 0.001);
      }
    }
    await compare(base);
    for (const [key, s] of Object.entries(fixtures)) {
      await preset(key).press("Enter");
      assert.equal(await preset(key).getAttribute("aria-pressed"), "true");
      await compare(s);
      await order("last").press("Space");
      await compare({ ...s, order: "last" });
      await order("first").press("Enter");
      await compare(s);
    }
    await el("reset").press("Space");
    await compare(base);
    const custom = { ...base };
    for (const [key, value] of [
      ["watch", 50000],
      ["mine", 5000],
      ["other", 5000],
      ["cursor", 9999],
      ["cycle", 4],
      ["order", "last"],
    ]) {
      if (["watch", "cycle", "order"].includes(key))
        await el(key).selectOption(String(value));
      else await el(key).fill(String(value));
      custom[key] = value;
      await compare(custom);
    }
    assert.equal(
      await page.locator('[data-case][aria-pressed="true"]').count(),
      0,
    );
    for (const bad of ["", "-1", "2.5", "5001"]) {
      await el("mine").fill(bad);
      assert(await el("invalid").isVisible());
      assert(await el("report").isHidden());
      assert(await page.locator(".row b").first().isHidden());
      await el("mine").fill("5000");
      assert(await el("invalid").isHidden());
      await compare(custom);
    }
    assert(
      await page.evaluate(() =>
        Array.from(document.querySelectorAll("input,select")).every(
          (n) => n.labels.length === 1,
        ),
      ),
    );
    await page.locator("summary").press("Enter");
    assert(await el("details").evaluate((n) => n.open));
    const widths = [
      280, 300, 320, 337, 338, 349, 360, 375, 390, 400, 420, 421, 430, 480, 540,
      570, 571, 640, 720, 768, 799, 800, 820, 840, 900, 959, 960, 961, 1024,
      1100, 1280, 1440,
    ];
    const states = ["manual", ...Object.keys(fixtures)];
    for (const state of states) {
      if (state !== "manual") await preset(state).press("Enter");
      for (const width of widths) {
        await page.setViewportSize({ width, height: 850 });
        const data = await page.evaluate(() => {
          const all = (sel) => Array.from(document.querySelectorAll(sel));
          const overflow = all("body *:not(.sr,thead)")
            .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
            .map((n) => [
              n.tagName,
              n.id,
              n.className,
              n.clientWidth,
              n.scrollWidth,
            ]);
          const tracks = all(".track").map((n) => n.getBoundingClientRect());
          const bars = all(".track i").map((n) => n.getBoundingClientRect());
          const labels = all("#inputs label").map((n) =>
            n.getBoundingClientRect(),
          );
          const overlaps = labels.some((a, i) =>
            labels.some(
              (b, j) =>
                i < j &&
                a.bottom > b.top &&
                a.right > b.left &&
                a.left < b.right,
            ),
          );
          const contained = bars.every(
            (n) =>
              n.left >= tracks[0].left - 0.1 &&
              n.right <= tracks[0].right + 0.1,
          );
          return {
            overflow,
            overlaps,
            contained,
            noScroll: document.documentElement.scrollWidth <= innerWidth,
          };
        });
        assert.deepEqual(
          data,
          { overflow: [], overlaps: false, contained: true, noScroll: true },
          JSON.stringify({ state, width, data }),
        );
      }
    }
    await el("reset").press("Enter");
    await page.locator("summary").press("Enter");
    if (process.argv.includes("--screenshots")) {
      for (const width of [1280, 390, 280, 800]) {
        await page.setViewportSize({ width, height: 900 });
        await page.screenshot({
          path: path.resolve(
            __dirname,
            "../artifacts/ow-firstlist-ui/ui-" + width + ".png",
          ),
          fullPage: true,
        });
      }
    }
    await page.setViewportSize({ width: 390, height: 800 });
    for (const [selector, hash] of [
      ["#chart .jump", "#inputs"],
      ["#inputs .jump", "#chart"],
      ["#lossLink", "#trap"],
      ["footer a", "#top"],
    ]) {
      await page.locator(selector).click();
      assert.equal(await page.evaluate(() => location.hash), hash);
    }
    assert.deepEqual(failures, []);
    console.log(
      "FirstList local Chromium verified keyboard controls, counterexamples, invalid inputs, 32 viewport widths × 7 states, labels and navigation without external requests.",
    );
  } finally {
    await browser.close();
  }
}
if (process.argv[2] !== "--data-only")
  live().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
