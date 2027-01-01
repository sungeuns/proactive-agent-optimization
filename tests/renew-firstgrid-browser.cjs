"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstgrid.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML|indexedDB|EventSource|Notification|document\.cookie)\b|https?:\/\//,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]+?)<\/script>/)[1] +
    "\nglobalThis.cases=examples;",
  model,
  { timeout: 2000 },
);
new vm.Script(html.match(/<script>([\s\S]+?)<\/script>/)[1]);
const clone = (x) => JSON.parse(JSON.stringify(x));
const fixtures = clone(model.cases);
const base = fixtures.base;
const execute = (c) => clone(model.simulate(c));
// Independent replay. Populate product ID queues using integer remainders.
// Every dispatch rotates forward through an actual array of batches. Count
// all requests before expiry even if the same page has already been fetched.
function pick(rows, size) {
  const out = [];
  let pos = 0,
    carry = 0;
  while (out.length < size) {
    out.push(rows[pos]);
    carry += rows.length;
    while (carry >= size) {
      carry -= size;
      pos++;
    }
  }
  return out;
}
function replay(c) {
  const { store, watch, deals, cap, life, delay, place, limit, field } = c;
  const all = Array.from({ length: store }, (_, i) => i + 1);
  const tracked = pick(all, watch);
  const discounted =
    place === "front"
      ? tracked.slice(0, deals)
      : place === "back"
        ? tracked.slice(-deals)
        : pick(tracked, deals);
  const hits = new Set(discounted),
    active = new Set(tracked);
  const indexed = new Map(),
    printed = [],
    targeted = [];
  for (let offset = 0; offset < all.length; offset += 24) {
    const page = all.slice(offset, offset + 24);
    if (!page.some((id) => active.has(id))) continue;
    printed.push(page);
    page.forEach((id, slot) => {
      if (hits.has(id))
        indexed.set(id, { id, page: offset / 24 + 1, slot: slot + 1 });
    });
  }
  for (let i = 0; i < tracked.length; i += 100)
    targeted.push(tracked.slice(i, i + 100));
  let rounds = 0;
  for (let t = delay; t < life; t += 5) rounds++;
  function drive(queue) {
    let calls = 0,
      next = 0;
    const first = new Map();
    const found = new Set();
    for (let t = delay; t < life || first.size < deals; t += 5) {
      const contacted = new Set();
      while (contacted.size < cap && !contacted.has(next)) {
        const batch = queue[next];
        contacted.add(next);
        if (t < life) calls++;
        for (const id of batch) {
          if (!hits.has(id)) continue;
          if (!first.has(id)) first.set(id, t);
          if (t < life) found.add(id);
        }
        next = (next + 1) % queue.length;
      }
    }
    return { first, found, tally: { found: found.size, calls } };
  }
  const direct = drive(tracked.map((id) => [id])),
    publicRows = drive(printed),
    group = drive(targeted);
  const opportunities = discounted.map((id) => ({
    ...indexed.get(id),
    minutes: [
      direct.first.get(id),
      publicRows.first.get(id),
      group.first.get(id),
    ],
  }));
  let clipped = 0;
  const readers = [0, 0, 0];
  for (const id of publicRows.found) {
    const cut = indexed.get(id).slot > limit;
    if (cut) clipped++;
    if (field === "both") {
      readers[1]++;
      if (!cut) readers[0]++;
    }
    if (field !== "none") readers[2]++;
  }
  return {
    rounds,
    budget: cap * rounds,
    pages: printed.length,
    limits: [tracked, printed, targeted].map((queue) => {
      if (!rounds) return null;
      let low = 1,
        high = queue.length;
      while (low < high) {
        const m = (low + high) >> 1;
        if (m * rounds >= queue.length) high = m;
        else low = m + 1;
      }
      return high;
    }),
    opportunities,
    clipped,
    rows: [direct.tally, publicRows.tally, publicRows.tally, group.tally],
    readers,
  };
}
let count = 0;
function check(c) {
  const got = execute(c),
    expected = replay(c);
  assert.deepEqual(got, expected, JSON.stringify(c));
  assert(
    got.rows.every((row) => row.calls <= got.budget && row.found <= c.deals),
  );
  assert.equal(got.rows[1].found, got.rows[2].found);
  assert(got.rows[1].found >= got.rows[0].found);
  assert(got.rows[3].found >= got.rows[1].found);
  assert(got.readers[0] <= got.readers[1] && got.readers[1] <= got.readers[2]);
  count++;
  return got;
}
const expected = {
  base: [1, 8, 8, 60, 3, 8, 8],
  last: [0, 0, 0, 60, 0, 0, 0],
  sparse: [6, 6, 6, 60, 2, 6, 6],
  enough: [12, 12, 12, 12, 12, 12, 12],
  late: [0, 0, 0, 0, 0, 0, 0],
  field: [1, 8, 8, 60, 0, 0, 8],
};
for (const [key, vector] of Object.entries(expected)) {
  const r = check(fixtures[key]);
  assert.deepEqual([...r.rows.map((x) => x.found), ...r.readers], vector, key);
}
assert.deepEqual(check({ ...base, field: "none" }).readers, [0, 0, 0]);
assert.deepEqual(check({ ...base, limit: 24 }).rows, execute(base).rows);
assert.equal(check({ ...base, delay: 4, life: 5 }).rounds, 1);
assert.equal(check({ ...base, delay: 4, life: 9 }).rounds, 1);
assert.equal(check({ ...base, delay: 4, life: 10 }).rounds, 2);
const max = {
  ...base,
  store: 24000,
  watch: 24000,
  deals: 24000,
  life: 240,
  cap: 100,
  limit: 1,
};
check(max);
const low = { ...base, store: 1, watch: 1, deals: 1, life: 1, cap: 1 };
check(low);
for (const store of [
  1, 6, 7, 23, 24, 25, 47, 48, 49, 99, 100, 101, 199, 200, 201, 241,
]) {
  for (const cap of [1, 2, 24, 100]) {
    for (const delay of [0, 1, 4])
      for (const life of [1, 5, 6, 10, 11, 240])
        for (const place of ["front", "spread", "back"]) {
          check({
            ...base,
            store,
            watch: store,
            deals: Math.ceil(store / 2),
            cap,
            delay,
            life,
            place,
          });
        }
  }
}
let seed = 358;
function draw(limit) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return Math.floor((limit * seed) / 4294967296);
}
for (let i = 0; i < 1200; i++) {
  const store = 1 + draw(2400),
    watch = 1 + draw(store),
    deals = 1 + draw(Math.min(watch, 160));
  check({
    store,
    watch,
    deals,
    delay: draw(5),
    life: 1 + draw(240),
    cap: 1 + draw(100),
    place: ["front", "back", "spread"][draw(3)],
    limit: [1, 6, 12, 24][draw(4)],
    field: ["both", "script", "none"][draw(3)],
  });
}
const bad = [
  ["store", 0],
  ["store", 24001],
  ["store", "20"],
  ["store", NaN],
  ["store", 599],
  ["watch", 59],
  ["watch", 0],
  ["watch", 1201],
  ["watch", null],
  ["deals", 0],
  ["deals", 60.5],
  ["deals", 601],
  ["life", 0],
  ["life", 241],
  ["life", Infinity],
  ["delay", -1],
  ["delay", 5],
  ["delay", true],
  ["cap", 0],
  ["cap", 101],
  ["limit", 23],
  ["place", "late"],
  ["field", "text"],
];
for (const [k, v] of bad)
  assert.throws(() => execute({ ...base, [k]: v }), /실습 범위/);
console.log(
  "FirstGrid matched",
  count,
  "independent request-by-request replays and rejected",
  bad.length,
  "invalid settings.",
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
    const url = pathToFileURL(file).href,
      failures = [];
    page.setDefaultTimeout(4500);
    await page.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    page.on("pageerror", (e) => failures.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) failures.push(r.url());
    });
    page.on("console", (m) => {
      if (m.type() === "error") failures.push(m.text());
    });
    await page.goto(url);
    const el = (id) => page.locator("#" + id);
    const preset = (key) => page.locator('[data-case="' + key + '"]');
    const units = (x, u) => x.toLocaleString("ko-KR") + u;
    async function compare(c, selected) {
      const r = replay(c);
      const actual = await page.evaluate(() => {
        const all = (s) => Array.from(document.querySelectorAll(s)),
          msg = (id) => document.getElementById(id).textContent;
        return {
          meta: all("dd").map((n) => n.textContent),
          scores: all(".bar .score").map((n) => n.textContent),
          lengths: all(".track i").map((n) => parseFloat(n.style.width)),
          read: all(".metric b").map((n) => n.textContent),
          limits: all("[data-policy]").map((n) => [
            n.querySelector("b").textContent,
            n.disabled,
            n.classList.contains("chosen"),
          ]),
          tiles: all("#tiles span").map((n) => [n.className, n.textContent]),
          page: msg("pageNum"),
          picked: msg("picked"),
          desc: msg("lineup"),
          note: msg("meaning"),
          live: msg("live"),
          cut: document.getElementById("toCut").disabled,
          miss: document.getElementById("toMiss").disabled,
        };
      });
      assert.deepEqual(actual.meta, [
        units(c.deals, "건"),
        units(r.rounds, "회"),
        units(r.budget, "회"),
      ]);
      assert.deepEqual(
        actual.scores,
        r.rows.map(
          (x) =>
            units(x.found, "건") +
            " / " +
            units(c.deals, "건") +
            " · " +
            units(x.calls, "회"),
        ),
      );
      assert.deepEqual(
        actual.read,
        r.readers.map((x) => units(x, "건")),
      );
      assert.deepEqual(
        actual.limits,
        r.limits.map((x) => [
          x === null ? "–" : units(x, "회"),
          x === null || x > 100,
          x === c.cap,
        ]),
      );
      assert(
        actual.live.includes(actual.desc) && actual.live.includes(actual.note),
      );
      for (let i = 0; i < 4; i++)
        assert(
          Math.abs(actual.lengths[i] - (100 * r.rows[i].found) / c.deals) <
            0.001,
        );
      const cut = r.opportunities.findIndex(
        (o) => o.minutes[1] < c.life && o.slot > c.limit,
      );
      const miss = r.opportunities.findIndex((o) => o.minutes[1] >= c.life);
      assert.equal(actual.cut, cut < 0);
      assert.equal(actual.miss, miss < 0);
      const index = selected ?? Math.max(0, cut);
      const p = r.opportunities[index];
      assert.equal(
        actual.page,
        "공개 목록 " + units(p.page, "쪽") + " · " + p.slot + "행",
      );
      assert.equal(actual.picked, "상품 " + units(p.id, "번"));
      const sales = new Set(r.opportunities.map((o) => o.id));
      const tiles = [];
      for (let i = 1; i <= 24; i++) {
        const id = (p.page - 1) * 24 + i;
        const classes = [
          sales.has(id) && "sale",
          i > c.limit && "cut",
          id === p.id && "focus",
        ]
          .filter(Boolean)
          .join(" ");
        tiles.push(id > c.store ? ["empty", "–"] : [classes, String(i)]);
      }
      assert.deepEqual(actual.tiles, tiles);
      return { cut, miss };
    }
    await compare(base);
    for (const [key, c] of Object.entries(fixtures)) {
      await preset(key).press("Enter");
      assert.equal(await preset(key).getAttribute("aria-pressed"), "true");
      const { cut, miss } = await compare(c);
      if (miss !== -1) {
        await el("toMiss").press("Enter");
        await compare(c, miss);
      }
      if (cut !== -1) {
        await el("toCut").press("Space");
        await compare(c, cut);
      }
    }
    await el("reset").press("Space");
    await compare(base);
    await el("next").press("Enter");
    await compare(base, 2);
    await el("previous").press("Space");
    await compare(base, 1);
    await page.locator('[data-policy="1"]').press("Enter");
    await compare({ ...base, cap: 17 });
    await page.locator('[data-policy="2"]').press("Space");
    await compare(base);
    const custom = { ...base };
    let previous = 1;
    for (const [id, v] of [
      ["store", 24000],
      ["watch", 24000],
      ["deals", 24000],
      ["life", 240],
      ["cap", 100],
      ["limit", 1],
      ["delay", 4],
      ["field", "none"],
      ["place", "back"],
    ]) {
      if (["limit", "delay", "field", "place"].includes(id))
        await el(id).selectOption(String(v));
      else await el(id).fill(String(v));
      custom[id] = v;
      const kept = id === "limit" || id === "field";
      const { cut } = await compare(custom, kept ? previous : undefined);
      if (!kept) previous = Math.max(0, cut);
    }
    assert.equal(
      await page.locator("[data-case][aria-pressed=true]").count(),
      0,
    );
    for (const [id, val] of [
      ["store", ""],
      ["watch", "-1"],
      ["deals", "1.5"],
      ["life", "0"],
      ["cap", "101"],
      ["watch", "1"],
      ["store", "10"],
    ]) {
      await el(id).fill(val);
      assert(await el("invalid").isVisible());
      assert(await el("detail").isHidden());
      assert(await el("answers").isHidden());
      assert.deepEqual(await page.locator("dd").allTextContents(), [
        "–",
        "–",
        "–",
      ]);
      await el(id).fill(String(custom[id]));
      assert(await el("invalid").isHidden());
    }
    assert(
      await page.evaluate(() =>
        Array.from(document.querySelectorAll("input,select")).every(
          (n) => n.labels.length === 1,
        ),
      ),
    );
    await page.locator("summary").press("Enter");
    assert(await el("method").evaluate((n) => n.open));
    const widths = [
      280, 300, 320, 337, 338, 349, 360, 365, 366, 375, 390, 400, 420, 421, 430,
      480, 540, 570, 571, 640, 720, 768, 800, 819, 820, 821, 840, 900, 959, 960,
      990, 991, 1024, 1100, 1280, 1440,
    ];
    const states = ["manual", ...Object.keys(fixtures)];
    for (const state of states) {
      if (state !== "manual") await preset(state).press("Enter");
      for (const width of widths) {
        await page.setViewportSize({ width, height: 850 });
        const data = await page.evaluate(() => {
          const all = (s) => Array.from(document.querySelectorAll(s));
          const overflow = all("body *:not(.sr)")
            .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
            .map((n) => [
              n.tagName,
              n.id,
              n.className,
              n.clientWidth,
              n.scrollWidth,
            ]);
          const rects = all(
            "label,.grid span,.cases button,.step button,.track,.actions button,[data-policy]",
          ).map((n) => n.getBoundingClientRect());
          const overlaps = rects.some((a, i) =>
            rects.some(
              (b, j) =>
                i < j &&
                a.bottom > b.top &&
                a.right > b.left &&
                a.left < b.right &&
                a.top < b.bottom,
            ),
          );
          const contained = all(".track").every((node) => {
            const box = node.getBoundingClientRect(),
              value = node.firstElementChild.getBoundingClientRect();
            return (
              value.left >= box.left - 0.1 && value.right <= box.right + 0.1
            );
          });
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
            "../artifacts/ow-firstgrid-ui/ui-" + width + ".png",
          ),
          fullPage: true,
        });
      }
    }
    await page.setViewportSize({ width: 390, height: 820 });
    for (const [selector, target] of [
      ["#chart .jump", "#inputs"],
      ["#inputs .jump", "#chart"],
      ['#chart a[href="#reading"]', "#reading"],
      ['#chart a[href="#trace"]', "#trace"],
      ['footer a[href="#top"]', "#top"],
    ]) {
      await page.locator(selector).click();
      assert.equal(await page.evaluate(() => location.hash), target);
    }
    assert.equal(
      await page.locator("footer a").first().getAttribute("href"),
      "renew-firstgrid-publish.ko.html",
    );
    assert.deepEqual(failures, []);
    console.log(
      "FirstGrid offline Chromium verified keyboard, traces, clipped text, missing deadlines, labels, invalid states, navigation and",
      widths.length,
      "widths ×",
      states.length,
      "states without external requests.",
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
