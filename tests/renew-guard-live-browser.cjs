"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-guard-live.ko.html"),
  html = fs.readFileSync(file, "utf8");
function embedded(id) {
  return html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
}
const doc = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-guard-live.json"),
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
  invalid: "관측 미확인",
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
    const invalid = samples.some(
      ([, state]) => !["blank", "exact"].includes(state),
    );
    assert.equal(
      invalid,
      scene === "return" && rotation === 3 && row.policy === "pass",
    );
    const log = Object.values(row.logs).flat();
    const sent = log.find(([event]) => event === "sent");
    const close = log.find(([event]) => event === "close");
    assert.equal(match.row.sent[0], sent[1]);
    assert.equal(sent[4] + sent[1], 1600);
    assert.equal(match.row.close?.[0], close?.[1]);
    if (close) assert.equal(close[3], sent[3]);
    assert.equal(
      row.exit.agent,
      ["alive", "freeze"].includes(row.policy) ? 0 : -9,
    );
    assert.equal(
      row.logs.guard !== undefined,
      !["alive", "alone"].includes(row.policy),
    );

    const exact = samples.filter(([, x]) => x === "exact").map((x) => x[0]),
      before = exact.filter((t) => t < 1600),
      late = exact.filter((t) => t >= 1600);
    const runs = row.frames
      .filter(([h]) => text[h] === "exact")
      .map(([, ticks]) => [ticks[0], ticks.at(-1)]);
    const blank = samples.filter(([, k]) => k === "blank").map((x) => x[0]);
    const span = before.length ? before.at(-1) - before[0] : 0;
    let expected;
    if (invalid) expected = "invalid";
    else if (!exact.length) expected = "missing";
    else if (!before.length) expected = "first_late";
    else if (late.length) expected = runs.length > 1 ? "reappeared" : "overrun";
    else if (!blank.some((t) => t > before.at(-1) && t < 1600))
      expected = "boundary";
    else expected = span >= 1000 ? "clean" : "short";
    assert.equal(match.state, expected);
    assert.equal(match.duration, span);
    assert.equal(match.post, late.length > 0);
    assert.equal(match.postSpan, late.length > 1 ? late.at(-1) - late[0] : 0);
    assert.equal(match.lane, lane);
    assert.deepEqual(
      Array.from(match.intervals, (x) => Array.from(x)),
      runs,
    );
    totals[expected] = (totals[expected] || 0) + 1;
    const bad = structuredClone(row);
    bad.frames[0][1][0] -= 100;
    assert.equal(inspect(bad, text, lane).state, "invalid");
    const points = [620, 1520, 1910, 2230][lane % 4],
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
      action: close
        ? (row.logs.guard ? "감시자" : "비서") + " 닫기 " + fmt(close[1]) + "ms"
        : "닫기 요청 없음",
      fault: row.fault.length
        ? (row.fault.length === 2 ? "둘 다 " : "비서 ") +
          (row.fault[0][3] === 19 ? "정지 " : "종료 ") +
          fmt(row.fault[0][1]) +
          (row.fault.length === 2 && row.fault.at(-1)[1] !== row.fault[0][1]
            ? "–" + fmt(row.fault.at(-1)[1])
            : "") +
          "ms" +
          (row.recover.length
            ? " · 복귀 " +
              fmt(row.recover[0][1]) +
              (row.recover.at(-1)[1] !== row.recover[0][1]
                ? "–" + fmt(row.recover.at(-1)[1])
                : "") +
              "ms"
            : "")
        : "비서 계속 작동",
      bars: runs.length,
      span: fmt(span) + "ms",
      post: late.length > 0,
    });
  }
}
assert.equal(frames, 41489);
assert.equal(cases.length, 147);
assert.deepEqual(totals, {
  clean: 41,
  invalid: 1,
  missing: 21,
  first_late: 28,
  overrun: 6,
  reappeared: 28,
  boundary: 22,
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
  "PASS 41,489 pixel samples + process logs · 147 trials across 7 strategies",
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
        "7회 → 0회",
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
      assert.equal(await page.locator("#right").inputValue(), "alive");
      for (const pair of ["gap pass", "lost freeze", "alone owner"]) {
        await page.locator('button[data-pair="' + pair + '"]').click();
        if (pair === "lost freeze") {
          assert.match(
            await page.locator("#takeaway").textContent(),
            /1,455–1,476ms.*249–266ms/,
          );
          await page.locator("#scene").selectOption("late");
          assert.match(
            await page.locator("#takeaway").textContent(),
            /1,461–1,478ms.*250–268ms/,
          );
          await page.locator("#scene").selectOption("return");
        }

        assert.equal(
          await page.locator("#left").inputValue(),
          pair.split(" ")[0],
        );
        assert.equal(
          await page.locator("#right").inputValue(),
          pair.split(" ")[1],
        );
        assert.equal(
          await page.locator("#comparison").textContent(),
          pair === "lost freeze" ? "7회 → 7회" : "7회 → 0회",
        );
      }
      await page.locator("#round").selectOption("3");
      await page.locator("#right").selectOption("pass");
      assert.equal(
        await page.locator(".status").last().textContent(),
        "관측 미확인",
      );
      await page.locator("#playhead").evaluate((e) => {
        e.value = "106";
        e.dispatchEvent(new Event("input"));
      });
      assert.equal(
        await page.locator(".pixel").last().textContent(),
        "106ms · 미확인",
      );

      const issues = await page.evaluate((cases) => {
        const el = (id) => document.getElementById(id),
          issues = [];
        for (const d of document.querySelectorAll("details")) d.open = true;
        for (const [i, c] of cases.entries()) {
          const next = cases[i - (i % 7) + ((i + 1) % 7)];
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
            for (const key of ["status", "pixel", "queue", "action", "fault"])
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
      "147 measured timelines × 5 desktop and mobile viewports",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
