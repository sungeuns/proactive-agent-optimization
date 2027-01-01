"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-clear.ko.html"),
  html = fs.readFileSync(file, "utf8");
function embedded(id) {
  return html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
}
const doc = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-clear.json"),
    "utf8",
  ),
);
assert.deepEqual(JSON.parse(embedded("records")), doc);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const { collect, inspect, counts } = vm.runInNewContext(
  embedded("model") + "\n({collect,inspect,counts})",
  Object.create(null),
  { timeout: 1000 },
);
const scenes = collect(doc),
  cases = [],
  totals = {},
  fmt = (t) => t.toLocaleString("ko-KR");
const labels = {
  clean: "성공",
  short: "1초 미만",
  suppressed: "요청 생략",
  missing: "미표시",
  first_late: "늦은 첫 표시",
  overrun: "마감 뒤 잔류",
  reappeared: "마감 뒤 재등장",
  boundary: "경계 미확인",
};
let frames = 0;
function closest(rowset, at) {
  let best = null,
    diff = Infinity;
  for (const row of rowset)
    if (Math.abs(row[0] - at) < diff) {
      best = row;
      diff = Math.abs(row[0] - at);
    }
  return best;
}
for (const block of doc.blocks) {
  const { scene, rotation } = block;
  for (const [lane, row] of block.rows.entries()) {
    const match = scenes[scene][row.policy][rotation];
    const text = doc.templates[lane];
    const samples = row.frames.flatMap(([hash, ts]) =>
      ts.map((t) => [t, text[hash]]),
    );
    frames += samples.length;
    assert.ok(samples.every(([, state]) => ["blank", "exact"].includes(state)));
    const exact = samples.filter(([, x]) => x === "exact").map((x) => x[0]),
      before = exact.filter((t) => t < 1600),
      late = exact.filter((t) => t >= 1600);
    const runs = row.frames
      .filter(([h]) => text[h] === "exact")
      .map(([, ticks]) => [ticks[0], ticks.at(-1)]);
    const blank = samples.filter(([, k]) => k === "blank").map((x) => x[0]);
    const span = before.length ? before.at(-1) - before[0] : 0;
    let expected;
    if (!row.sent) expected = "suppressed";
    else if (!exact.length) expected = "missing";
    else if (!before.length) expected = "first_late";
    else if (late.length) expected = runs.length > 1 ? "reappeared" : "overrun";
    else if (!blank.some((t) => t > before.at(-1) && t < 1600))
      expected = "boundary";
    else expected = span >= 1000 ? "clean" : "short";
    assert.equal(match.state, expected);
    assert.equal(match.duration, span);
    assert.equal(match.post, late.length > 0);
    assert.equal(match.lane, lane);
    assert.deepEqual(
      Array.from(match.intervals, (x) => Array.from(x)),
      runs,
    );
    totals[expected] = (totals[expected] || 0) + 1;
    const bad = structuredClone(row);
    bad.frames[0][1][0] -= 100;
    assert.equal(inspect(bad, text, lane).state, "invalid");
    const points = [1100, 1520, 1910, 2900][lane % 4],
      [ts, k] = closest(samples, points),
      [q, p, d, w] = closest(row.queue, points);
    cases.push({
      scene,
      round: rotation,
      policy: row.policy,
      points,
      status: labels[expected],
      pixel: fmt(ts) + "ms · " + (k === "exact" ? "90,000원 표시" : "빈 화면"),
      queue:
        fmt(q) +
        "ms · " +
        (p ? "정지" : "작동") +
        " · 표시 " +
        d +
        " · 대기 " +
        w,
      bars: runs.length,
      span: fmt(span) + "ms",
      post: late.length > 0,
    });
  }
}
assert.equal(frames, 55584);
assert.equal(cases.length, 180);
assert.deepEqual(totals, {
  clean: 42,
  short: 6,
  suppressed: 12,
  missing: 6,
  first_late: 24,
  overrun: 60,
  reappeared: 24,
  boundary: 6,
});
for (const c of cases) {
  const refs = cases.filter(
    (x) => x.policy === c.policy && x.scene === c.scene,
  );
  const stats = counts(scenes[c.scene][c.policy]);
  c.postCount = refs.filter((r) => r.post).length;
  c.cleanCount = refs.filter((r) => r.status === "성공").length;
  assert.equal(stats.post, c.postCount);
  assert.equal(stats.clean, c.cleanCount);
}
console.log(
  "PASS 55,584 pixel samples and queue records · 180 displays across 6 strategies",
);
async function main() {
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright"),
    browser = await chromium.launch();
  try {
    const url = pathToFileURL(file).href;
    for (const [width, height] of [
      [320, 720],
      [390, 844],
      [768, 1024],
      [1024, 768],
      [1440, 960],
    ]) {
      const page = await browser.newPage({
          locale: "ko-KR",
          offline: true,
          viewport: { width, height },
          hasTouch: width < 600,
          isMobile: width < 600,
        }),
        errors = [],
        requests = [];
      page.setDefaultTimeout(7000);
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      await page.goto(url);
      assert.equal(
        await page.locator("#comparison").textContent(),
        "6회 → 0회",
      );
      assert.equal(
        await page.locator(".status").first().textContent(),
        "마감 뒤 재등장",
      );
      await page.locator('button[data-t="1520"]').click();
      assert.match(
        await page.locator(".queue").first().textContent(),
        /대기 1/,
      );
      assert.match(await page.locator(".queue").last().textContent(), /대기 0/);
      await page.locator("#options button").first().click();
      assert.equal(await page.locator("#right").inputValue(), "fixed");
      const issues = await page.evaluate((cases) => {
        const el = (id) => document.getElementById(id),
          issues = [];
        for (const d of document.querySelectorAll("details")) d.open = true;
        for (const [i, c] of cases.entries()) {
          const next = cases[i - (i % 6) + ((i + 1) % 6)];
          const fail = (key) => {
            if (issues.length < 5) issues.push([i, key]);
          };
          for (const [key, value] of Object.entries({
            scene: c.scene,
            round: c.round,
            left: c.policy,
            right: next.policy,
          })) {
            el(key).value = String(value);
            if (el(key).value !== String(value)) fail("option");
          }
          el("round").dispatchEvent(new Event("change"));
          if (
            el("comparison").textContent !==
            c.postCount + "회 → " + next.postCount + "회"
          )
            fail("summary");
          if (
            !el("headline").textContent.endsWith(
              c.cleanCount + "회 → " + next.cleanCount + "회",
            )
          )
            fail("clean");
          const lanes = document.querySelectorAll(".lane");
          for (const [j, x] of [c, next].entries()) {
            el("playhead").value = x.points;
            el("playhead").dispatchEvent(new Event("input"));
            const lane = lanes[j];
            for (const key of ["status", "pixel", "queue"])
              if (lane.querySelector("." + key).textContent !== x[key])
                fail(key);
            if (
              lane.querySelectorAll(".track span:not(.shade)").length < x.bars
            )
              fail("bars");
            if (!lane.querySelector(".measure").textContent.includes(x.span))
              fail("duration");
            if (el("clock").textContent !== (x.points / 1000).toFixed(3) + "초")
              fail("clock");
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail("overflow");
        }
        return issues;
      }, cases);
      assert.deepEqual(issues, []);
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
      await page.close();
    }
    console.log(
      "PASS Chromium",
      browser.version(),
      "180 measured timelines × 5 desktop and mobile viewports",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
