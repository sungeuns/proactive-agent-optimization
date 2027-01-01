"use strict";
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const file = path.resolve(__dirname, "../docs/renew-firstknock.ko.html");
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
const base = fixtures.quick;
const results = (c) => normalize(model.simulate(c));
// Independent event clock. No access to the page's arrays or helper functions.
function replay(c) {
  const count = 1800;
  const start = [80, 565, 1205];
  const product = [99000, 105000, 109000];
  const updates = new Uint8Array(count);
  const delivered = new Uint8Array(count);
  function change(t, skip = false) {
    updates[t]++;
    if (!skip && t + c.lag < count) delivered[t + c.lag]++;
  }
  for (const t of start) {
    change(t, c.miss && t === 80);
    change(t + c.duration);
  }
  for (let i = 0; i < c.noise; i++)
    change(Math.trunc(((2 * i + 1) * 900) / c.noise));
  const methods = Array.from({ length: 4 }, () => ({
    reads: 0,
    files: 0,
    signals: 0,
    cart: 0,
    total: 0,
    hits: 0,
    missed: 0,
    late: 0,
    over: 0,
    events: start.map((at, i) => ({
      at,
      price: product[i],
      amount: product[i] + 1000,
      end: at + c.duration,
      within: product[i] + 1000 <= c.limit,
      read: null,
      finish: null,
      status: "miss",
    })),
  }));
  let outstanding = false,
    loss = c.miss;
  for (let t = 1; t < count; t++) {
    let wake = false;
    outstanding ||= Boolean(updates[t]);
    const heartbeat = t % c.regular === 0;
    const sample = t % c.light === 0;
    if (sample) {
      methods[1].files++;
      if (t >= 80 && loss) loss = false;
      else {
        if (outstanding) wake = true;
        outstanding = false;
      }
    }
    methods[2].signals += delivered[t];
    const queries = [heartbeat, wake, heartbeat || delivered[t], sample];
    for (let k = 0; k < 4; k++) {
      if (!queries[k]) continue;
      const method = methods[k];
      method.reads++;
      for (const item of method.events) {
        if (item.at > t || item.read !== null) continue;
        item.read = t;
        if (item.end <= t) continue;
        if (item.price <= c.limit) {
          method.cart++;
          item.finish = t + c.delay;
        }
        if (!item.within) {
          item.status = "over";
          method.over++;
        } else if (item.finish >= item.end) {
          item.status = "late";
          method.late++;
        } else {
          item.status = "hit";
          method.hits++;
        }
      }
    }
  }
  for (const m of methods) {
    m.total = m.reads + m.files + m.cart;
    for (const item of m.events)
      if (item.within && item.status === "miss") m.missed++;
  }
  return {
    eligible: product.filter((p) => p + 1000 <= c.limit).length,
    results: methods,
  };
}
let trials = 0;
function compare(c) {
  const got = results(c);
  assert.deepEqual(got, replay(c), JSON.stringify(c));
  for (const row of got.results) {
    assert.equal(row.hits + row.missed + row.late, got.eligible);
    assert(row.cart <= 3 && row.cart <= row.reads);
    for (const event of row.events) {
      if (event.status === "hit")
        assert(
          event.amount <= c.limit &&
            event.finish >= event.at &&
            event.finish < event.end,
        );
    }
  }
  const [regular, marker, push, direct] = got.results;
  assert(marker.reads <= direct.reads);
  assert(marker.hits <= direct.hits);
  if (!c.miss) assert.equal(marker.hits, direct.hits);
  assert(push.hits >= regular.hits);
  trials++;
}
for (const c of Object.values(fixtures)) compare(c);
assert.deepEqual(
  results(base).results.map((r) => [
    r.hits,
    r.cart,
    r.reads,
    r.files,
    r.total,
    r.signals,
  ]),
  [
    [1, 1, 5, 0, 6, 0],
    [3, 3, 6, 59, 68, 0],
    [3, 3, 11, 0, 14, 6],
    [3, 3, 59, 0, 62, 0],
  ],
);
assert.equal(results(fixtures.lost).results[1].events[0].read, 120);
assert.equal(results(fixtures.lost).results[2].events[0].read, 300);
assert.equal(results(fixtures.lost).results[2].events[0].finish, 310);
assert.equal(results(fixtures.delay).results[1].events[1].finish, 655);
assert.equal(results(fixtures.delay).results[1].events[1].status, "late");
assert.equal(results(fixtures.busy).results[1].reads, 59);
assert.equal(results(fixtures.busy).results[1].over, 2);
for (const [noise, reads, total, signals] of [
  [0, 6, 68, 6],
  [6, 11, 73, 12],
  [30, 30, 92, 36],
  [90, 59, 121, 96],
]) {
  const [periodic, marker, instant, direct] = results({
    ...base,
    noise,
  }).results;
  assert.deepEqual(
    [marker.reads, marker.total, instant.signals],
    [reads, total, signals],
  );
  assert.equal(instant.total, signals + 8);
  assert.equal(direct.total, 62);
  assert.deepEqual(
    [periodic.hits, marker.hits, instant.hits, direct.hits],
    [1, 3, 3, 3],
  );
}
let seed = 356;
function random(n) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return Math.floor((seed / 4294967296) * n);
}
const choose = (a) => a[random(a.length)];
for (let i = 0; i < 4800; i++) {
  compare({
    regular: choose([60, 120, 180, 300, 600, 900]),
    light: choose([10, 15, 30, 60, 120]),
    lag: choose([0, 2, 15, 60, 120]),
    duration: 30 + random(79) * 5,
    delay: random(31) * 5,
    limit: 95000 + random(26) * 1000,
    noise: choose([0, 6, 30, 90]),
    miss: random(2) === 1,
  });
}
for (const duration of [30, 35, 40, 45, 80, 85, 90, 120, 240, 420]) {
  for (const delay of [0, 5, 20, 25, 30, 35, 40, 60, 80, 85, 90, 120, 150]) {
    for (const lag of [0, 2, 15, 60, 120]) {
      for (const limit of [99000, 100000, 105000, 106000, 109000, 110000])
        compare({ ...base, duration, delay, lag, limit });
    }
  }
}
for (const [k, v] of [
  ["regular", 0],
  ["light", 0],
  ["light", "10"],
  ["lag", -1],
  ["delay", 151],
  ["duration", 39],
  ["noise", 100],
  ["limit", Infinity],
  ["miss", 1],
]) {
  assert.throws(() => model.simulate({ ...base, [k]: v }), /실습 범위/);
}
console.log(
  "FirstKnock matched",
  trials,
  "independent second-by-second replays for four schedules and three offers. Rejected nine invalid inputs.",
);
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 1280, height: 900 },
      serviceWorkers: "block",
    });
    const url = pathToFileURL(file).href,
      errors = [];
    page.setDefaultTimeout(4000);
    await page.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await page.goto(url);
    const el = (id) => page.locator("#" + id);
    const sample = (key) => page.locator('[data-case="' + key + '"]');
    const offer = (i) => page.locator('[data-index="' + i + '"]');
    async function check(c, i = 0) {
      const expected = replay(c);
      const primary = expected.results.slice(0, 3);
      assert.equal(await offer(i).getAttribute("aria-pressed"), "true");
      const data = await page.evaluate(() => ({
        statuses: Array.from(
          document.querySelectorAll(".lane"),
          (el) => el.dataset.status,
        ),
        rows: Array.from(
          document.querySelectorAll(".sheet:not(.colnames)"),
          (r) =>
            Array.from(r.querySelectorAll(".cell span"), (n) => n.textContent),
        ),
        summary: Array.from(
          document.querySelectorAll("#snapshot small"),
          (n) => n.textContent,
        ),
        positions: Array.from(document.querySelectorAll(".finish"), (n) =>
          parseFloat(n.style.left),
        ),
      }));
      assert.deepEqual(
        data.statuses,
        primary.map((r) => r.events[i].status),
      );
      assert.deepEqual(
        data.rows,
        primary.map((r) =>
          [
            expected.eligible
              ? r.hits + " / " + expected.eligible + "건"
              : "기회 없음",
            r.files,
            r.reads,
            r.cart,
            r.total,
            r.signals,
          ].map(String),
        ),
      );
      assert.deepEqual(
        data.summary,
        primary.map((r) => "요청 " + r.total + "회"),
      );
      primary.forEach((r, j) => {
        const e = r.events[i],
          end = e.finish ?? e.read ?? Infinity;
        assert(
          Math.abs(
            data.positions[j] - Math.min(100, ((end - e.at) * 50) / c.duration),
          ) < 0.001,
        );
      });
      assert.match(
        await el("fair").textContent(),
        new RegExp(
          "총 " +
            expected.results[3].total +
            "회.*상품 조회가 " +
            expected.results[3].reads +
            "회",
        ),
      );
      assert(
        (await el("live").textContent()).includes(
          await el("why").textContent(),
        ),
      );
    }
    await check(base);
    for (const key of Object.keys(fixtures)) {
      await sample(key).press("Enter");
      assert.equal(await sample(key).getAttribute("aria-pressed"), "true");
      for (let i = 0; i < 3; i++) {
        await offer(i).press("Space");
        await check(fixtures[key], i);
      }
    }
    await el("reset").press("Enter");
    await check(base);
    const changed = { ...base };
    for (const [key, v] of [
      ["limit", 95000],
      ["delay", 150],
      ["duration", 420],
    ]) {
      await el(key).press(key === "limit" ? "Home" : "End");
      changed[key] = v;
      await check(changed);
      assert.equal(
        await el(key).getAttribute("aria-valuetext"),
        await el(key + "Value").textContent(),
      );
    }
    await el("limit").press("End");
    changed.limit = 120000;
    for (const [key, v] of [
      ["regular", 900],
      ["light", 120],
      ["noise", 30],
      ["lag", 120],
    ]) {
      await el(key).selectOption(String(v));
      changed[key] = v;
      await check(changed);
    }
    await el("miss").press("Space");
    changed.miss = true;
    await check(changed);
    assert.equal(
      await page.locator('[data-case][aria-pressed="true"]').count(),
      0,
    );
    await page.locator("summary").press("Enter");
    assert(await el("details").evaluate((e) => e.open));
    const widths = [
      280, 300, 320, 349, 350, 351, 360, 375, 390, 400, 430, 480, 540, 565, 566,
      640, 720, 768, 770, 771, 820, 840, 841, 880, 881, 900, 950, 1024, 1025,
      1100, 1280, 1440,
    ];
    for (const state of ["manual", "quick", "lost", "delay", "busy"]) {
      if (state !== "manual") await sample(state).press("Space");
      if (state === "busy") await offer(1).press("Space");
      for (const width of widths) {
        await page.setViewportSize({ width, height: 840 });
        const data = await page.evaluate(() => {
          // Endpoints straddle the track by their radius. Verify both edges against the padded timeline.
          const overflow = [
            ...document.querySelectorAll("body *:not(.sr,.track)"),
          ]
            .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
            .map((e) => [
              e.tagName,
              e.className,
              e.id,
              e.clientWidth,
              e.scrollWidth,
            ]);
          const tracks = Array.from(
            document.querySelectorAll(".track"),
            (n) => [
              n.getBoundingClientRect().left,
              n.getBoundingClientRect().width,
            ],
          );
          const bars = Array.from(
            document.querySelectorAll(".finish,.start,.work,.trail"),
            (n) => n.getBoundingClientRect(),
          );
          const clamp = document
            .querySelector(".timeline")
            .getBoundingClientRect();
          const labels = Array.from(document.querySelectorAll(".axis>*"), (n) =>
            n.getBoundingClientRect(),
          );
          return {
            overflow,
            tracks,
            ok:
              bars.every(
                (x) => x.left >= clamp.left && x.right <= clamp.right,
              ) &&
              labels[0].right <= labels[1].left &&
              labels[1].right <= labels[2].left,
            noScroll: document.documentElement.scrollWidth <= innerWidth,
          };
        });
        assert.deepEqual(
          data.overflow,
          [],
          JSON.stringify({ state, width, data }),
        );
        assert.equal(data.tracks.length, 3);
        assert.equal(new Set(data.tracks.map((x) => x.join("/"))).size, 1);
        assert(
          data.ok && data.noScroll,
          JSON.stringify({ state, width, data }),
        );
      }
    }
    await page.setViewportSize({ width: 390, height: 810 });
    await page.locator("#race .jump").click();
    assert.equal(await page.evaluate(() => location.hash), "#inputs");
    await page.locator("#inputs .jump").click();
    assert.equal(await page.evaluate(() => location.hash), "#race");
    assert.deepEqual(errors, []);
    console.log(
      "Local Chromium verified examples, keyboard, direct controls, 32 viewport widths × 5 states, accessible summary, and offline-only operation.",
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
