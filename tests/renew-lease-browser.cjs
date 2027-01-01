"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm"),
  crypto = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-lease.ko.html"),
  html = fs.readFileSync(file, "utf8"),
  raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-lease.json"),
  );
const digest = (raw) => crypto.createHash("sha256").update(raw).digest("hex");
assert.equal(
  digest(raw),
  "08e710fe4ede6a835122c953cc8953972b521e34a6b4b784acfdfa23d54a3626",
);
const doc = JSON.parse(raw);
const embedded = (id) =>
  html.match(new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'))[1];
assert.deepEqual(JSON.parse(embedded("records")), doc);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const { collect, inspect, stats, read } = vm.runInNewContext(
  embedded("model") + "\n({collect,inspect,stats,read})",
  Object.create(null),
  { timeout: 1000 },
);
const data = collect(doc),
  cases = [],
  fmt = (n) => n.toLocaleString("ko-KR");

const names = {
  old: "90,000원",
  new: "95,000원",
  blank: "빈 화면",
  unknown: "미확인",
};
const same = (s) => ["stable", "same"].includes(s);
const active = (s) => (same(s) ? "old" : s === "sold" ? "blank" : "new");
let total = 0;
for (const { scene, rotation, rows } of doc.blocks)
  for (const [lane, row] of rows.entries()) {
    const x = data[scene][row.policy][rotation],
      ticks = [];
    for (const [h, ts] of row.frames) {
      const key = doc.templates[lane][h];
      assert.ok(["old", "new", "blank"].includes(key));
      for (const t of ts) ticks.push([t, key]);
    }
    total += ticks.length;
    assert.ok(
      ticks[0][0] < 0 && ticks[0][1] === "blank" && ticks.at(-1)[0] >= 3080,
    );
    const target = active(scene);
    let last,
      previous = ticks[0][0] - 1,
      kind,
      wrong = false,
      start = null,
      valid = 0,
      stale = 0,
      after = false,
      gap = 0,
      late = false;
    for (const [t, k] of ticks) {
      assert.ok(t > previous && t - previous <= 80);
      if (t >= 2900 && k !== "blank") late = true;
      if (t >= 900 && t < 2900 && k !== target && k !== "blank") {
        wrong = true;
        if (t >= 1000) after = true;
        if (kind === k && previous >= 900) stale += t - previous;
      }
      if (t < 2780 && previous >= 100 && k === "blank" && kind === "blank")
        gap += t - previous;
      if (t >= 900 && t < 2780) {
        last = k;
        if (k !== target) start = null;
        else {
          start ??= t;
          valid = Math.max(valid, t - start);
        }
      }
      previous = t;
      kind = k;
    }
    const held = scene === "sold" ? !after : valid >= 500 && last === target;
    const success = held && !after && !late;
    const status = late
      ? "마감 뒤 표시"
      : after
        ? "지난 금액 잔류"
        : !held
          ? "유지 부족"
          : wrong
            ? "전환 중 오표시"
            : "두 기준 통과";
    const log = row.actors.flatMap((a) => a[3]).sort((a, b) => a[1] - b[1]);
    const calls = (name) => log.filter((e) => e[0] === name);
    const gets = row.wire.length,
      shows = calls("show").length,
      closes = calls("close").length;
    assert.equal(calls("get").length, gets);
    const results = {
      stale,
      gap,
      valid,
      held,
      success,
      after,
      invalid: false,
      late,
      gets,
      shows,
      closes,
      status,
    };
    for (const [key, v] of Object.entries(results)) assert.equal(x[key], v);
    const ticksToCheck = [0, 520, 925, 1240, 1570, 1950, 2750, 3000];
    function current(t) {
      const response = calls("answer")
        .filter((e) => e[1] <= t)
        .at(-1);
      const action = log
        .filter((e) => ["close", "show"].includes(e[0]) && e[2] <= t)
        .at(-1);
      const deadline = !action
        ? "요청 전"
        : action[0] === "close"
          ? "닫기 요청"
          : fmt(action[7]) + "ms" + (action[7] <= t ? " 경과" : "");
      if (!response) return { last: "확인 전", deadline };
      const [requested, cause, source, terms] = row.wire.find(
        ([req]) => req === response[3],
      );
      assert.equal(source, response[2]);
      assert.deepEqual(terms, response[4]);
      assert.equal(terms[5], terms[4] ? terms[1] - terms[2] + terms[3] : null);
      return {
        last:
          fmt(source) + "ms · " + (terms[5] ? fmt(terms[5]) + "원" : "품절"),
        deadline,
      };
    }
    for (const t of ticksToCheck)
      assert.deepEqual({ ...read(x, t) }, current(t));
    const tick = ticksToCheck[rotation + 1];
    const [at, what] = [...ticks].sort(
      (a, b) => Math.abs(a[0] - tick) - Math.abs(b[0] - tick),
    )[0];
    const latePrice = what !== "blank" && what !== (at >= 900 ? target : "old");
    cases.push({
      scene,
      rotation,
      policy: row.policy,
      tick,
      ...results,
      ...current(tick),
      pixel:
        fmt(at) + "ms · " + names[what] + (latePrice ? " · 지난 가격" : ""),
      measure:
        "오표시 " +
        fmt(stale) +
        "ms · " +
        (scene === "sold" ? "품절 후 빈 화면 " : "현재 가격 ") +
        fmt(valid) +
        "ms",
      cost: gets + " · " + shows + " · " + closes + "회",
    });
  }
const keys = [
  "held",
  "success",
  "after",
  "invalid",
  "gets",
  "shows",
  "closes",
  "stale",
  "gap",
  "valid",
];
function sum(items, k) {
  return items.reduce((s, y) => s + Number(y[k]), 0);
}
assert.deepEqual(
  [cases.length, total, ...keys.slice(0, 9).map((k) => sum(cases, k))],
  [360, 86616, 282, 120, 234, 0, 2298, 1392, 420, 115645, 162083],
);
for (const c of cases) {
  const peers = cases.filter(
    (v) => v.scene === c.scene && v.policy === c.policy,
  );
  assert.equal(peers.length, 6);
  c.count = Object.fromEntries(keys.map((k) => [k, sum(peers, k)]));
  assert.deepEqual({ ...stats(data[c.scene][c.policy]) }, c.count);
  c.mean = fmt(Math.round((same(c.scene) ? c.count.gap : c.count.stale) / 6));
}
const damaged = structuredClone(doc.blocks[0].rows[0]);
damaged.frames[1][0] = "missing";
assert.equal(inspect(damaged, doc.templates[0], "stable").success, false);
console.log("PASS offline 360 trials / 86,616 samples / 115,645 stale ms");
async function main() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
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
        offline: true,
        viewport: { width, height },
        hasTouch: width <= 390,
        isMobile: width <= 390,
        locale: "ko-KR",
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      page.setDefaultTimeout(5000);
      await page.goto(url);

      assert.equal(await page.locator("#stale").textContent(), "811 → 210");
      for (const [i, scene] of [
        "dead",
        "parked",
        "disconnect",
        "sold",
        "lost",
        "same",
      ].entries()) {
        await page.locator("#presets button").nth(i).click();
        assert.equal(await page.locator("#scene").inputValue(), scene);
      }
      await page.locator("#analysis button").first().click();
      assert.equal(await page.locator("#right").inputValue(), "push");
      await page.locator("#options button").last().click();
      assert.equal(await page.locator("#right").inputValue(), "guard");
      await page.locator("[data-t='1570']").click();
      assert.equal(await page.locator("#clock").textContent(), "1.570초");

      for (const [threshold, totals] of [
        [0, [12, 12, 18, 12, 12, 18]],
        [100, [18, 18, 24, 18, 18, 24]],
        [250, [18, 24, 42, 18, 48, 54]],
        [500, [18, 24, 42, 25, 48, 54]],
      ]) {
        await page.locator("#grace").selectOption(String(threshold));
        assert.deepEqual(
          await page.locator("#sensitivity b").allTextContents(),
          totals.map((n) => n + " / 60"),
        );
      }
      const problems = await page.evaluate((cases) => {
        const el = (id) => document.getElementById(id),
          errors = [];
        document.querySelectorAll("details").forEach((v) => (v.open = true));
        for (const [i, c] of cases.entries()) {
          const d = cases[i - (i % 6) + ((i + 1) % 6)],
            fail = (k) => {
              if (errors.length < 10) errors.push([i, k]);
            };
          for (const [k, v] of Object.entries({
            scene: c.scene,
            round: c.rotation,
            left: c.policy,
            right: d.policy,
          })) {
            el(k).value = String(v);
            if (el(k).value !== String(v)) fail(k);
          }
          el("right").dispatchEvent(new Event("change"));

          if (el("stale").textContent !== c.mean + " → " + d.mean) fail("mean");
          if (
            el("success").textContent !==
            c.count.held + "회 → " + d.count.held + "회"
          )
            fail("held");
          if (
            !el("headline").textContent.endsWith(
              c.count.success + "회 → " + d.count.success + "회",
            )
          )
            fail("headline");
          const key = ["stale", "gap", "valid", "gets"][Math.floor(i / 6) % 4];
          el("axis").value = key;
          el("axis").dispatchEvent(new Event("change"));
          for (const item of [c, d]) {
            const line = el("analysis").querySelector(
              'button[value="' + item.policy + '"]',
            ).parentElement;
            const expected =
              key === "gets"
                ? String(Number((item.count.gets / 6).toFixed(1)))
                : Math.round(item.count[key] / 6).toLocaleString("ko-KR");
            if (
              line.querySelector("b").textContent !== expected ||
              line.lastElementChild.textContent !== item.count.success + "/6"
            )
              fail("measures");
          }
          const lanes = document.querySelectorAll(".lane");
          for (const [j, item] of [c, d].entries()) {
            el("playhead").value = item.tick;
            el("playhead").dispatchEvent(new Event("input"));
            for (const key of [
              "status",
              "pixel",
              "last",
              "deadline",
              "cost",
              "measure",
            ])
              if (lanes[j].querySelector("." + key).textContent !== item[key])
                fail(key);
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail("overflow");
        }
        return errors;
      }, cases);
      assert.deepEqual(problems, []);
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [url]);
      await page.close();
    }
    console.log(
      "PASS Chromium",
      browser.version(),
      "360 trials × 5 viewport sizes",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
