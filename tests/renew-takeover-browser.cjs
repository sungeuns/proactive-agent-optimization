"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm"),
  crypto = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-takeover.ko.html"),
  html = fs.readFileSync(file, "utf8"),
  raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-takeover.json"),
  );
const digest = (raw) => crypto.createHash("sha256").update(raw).digest("hex");
assert.equal(
  digest(raw),
  "f336541ad7d0ce0d4376f947267c23a855064ee15bef0a6db952bab291f3682b",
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
const { collect, inspect, count } = vm.runInNewContext(
  embedded("model") + "\n({collect,inspect,count})",
  Object.create(null),
  { timeout: 1000 },
);
const data = collect(doc),
  cases = [],
  fmt = (n) => n.toLocaleString("ko-KR");

const lookup = {
  A: "A · 90,000원",
  B: "B · 85,000원",
  blank: "빈 화면",
  unknown: "미확인",
};
const stages = {
  claim: "후보 저장",
  ready: "준비 완료",
  owned: "담당 배정",
  armed: "호출 직전",
  sent: "번호 저장",
};
let total = 0;
for (const { rotation, scene, rows } of doc.blocks)
  for (const [i, r] of rows.entries()) {
    const policy = r.policy;
    const ticks = r.frames.flatMap(([h, ts]) =>
      ts.map((t) => [t, doc.templates[i][h] ?? "unknown"]),
    );
    total += ticks.length;
    const invalid = ticks.some(
      ([t, k], j) =>
        !["A", "B", "blank"].includes(k) || (j > 0 && t - ticks[j - 1][0] > 80),
    );
    assert.ok(
      ticks[0][0] < 0 &&
        ticks[0][1] === "blank" &&
        ticks.at(-1)[0] >= (r.resume ? 3900 : 3020),
    );
    const sends = r.actors
      .flatMap((a) => a[3].filter((e) => e[0] === "notify"))
      .sort((a, b) => a[1] - b[1])
      .map((e) => e[3]);
    const x = data[scene][policy][rotation];
    function item(sku, start, end) {
      let span = 0,
        begin = null,
        episodes = 0,
        late = false;
      for (const [t, k] of ticks) {
        if (k !== sku) {
          begin = null;
          continue;
        }
        assert.ok(t >= start);
        if (begin === null) {
          episodes++;
          begin = t;
        }
        if (t >= end) late = true;
        else span = Math.max(span, t - begin);
      }
      return {
        span,
        late,
        early: false,
        repeat: episodes > 1,
        ok: span >= 500 && !invalid,
        calls: sends.filter((s) => s === sku).length,
      };
    }
    const a = item("A", 100, 2800),
      b = item("B", 350, 2080);
    const screen = [a, b].every((y) => y.ok && !y.repeat && !y.late),
      success =
        screen &&
        sends.length === 2 &&
        sends.includes("A") &&
        sends.includes("B");
    for (const [k, y] of Object.entries({ a, b, screen, success, invalid }))
      assert.deepEqual(JSON.parse(JSON.stringify(x[k])), y);
    const tick = [225, 570, 1260, 1910, 2120, 2970][rotation];
    const [at, k] = ticks
      .slice()
      .sort((a, b) => Math.abs(a[0] - tick) - Math.abs(b[0] - tick))[0];
    function state(sku) {
      const h = [...r.history]
        .reverse()
        .find((v) => v[1] === sku && v[5] <= tick);
      if (!h) return "도착 전";
      if (h[7]) return "닫기 예약 실행";
      return stages[h[2]] + (h[4] ? " · " + h[4] + "차" : "");
    }
    cases.push({
      scene,
      rotation,
      policy,
      tick,
      screen,
      success,
      invalid,
      bOk: b.ok,
      pixel: fmt(at) + "ms · " + lookup[k],
      db: "장부  A " + state("A") + " / B " + state("B"),
      status: invalid
        ? "미확인"
        : a.late || b.late
          ? "마감 뒤 표시"
          : a.repeat
            ? "A 재등장"
            : success
              ? "두 기준 통과"
              : screen
                ? "발신 중복"
                : !a.span && !b.span
                  ? "둘 다 미표시"
                  : !a.span
                    ? "A 미표시"
                    : !b.span
                      ? "B 미표시"
                      : !b.ok
                        ? "B 0.5초 미만"
                        : "표시 부족",
      measure: "마감 전 A " + fmt(a.span) + "ms · B " + fmt(b.span) + "ms",
      extra:
        "발신 순서 " +
        (sends.join(" → ") || "없음") +
        " · A " +
        a.calls +
        "회 / B " +
        b.calls +
        "회",
    });
  }
assert.deepEqual(
  [
    cases.length,
    total,
    ...["screen", "success", "invalid"].map(
      (k) => cases.filter((c) => c[k]).length,
    ),
  ],
  [432, 98298, 191, 179, 3],
);
for (const c of cases) {
  const peers = cases.filter(
    (y) => y.scene === c.scene && y.policy === c.policy,
  );
  assert.equal(peers.length, 6);
  c.count = Object.fromEntries(
    ["screen", "success", "invalid", "bOk"].map((k) => [
      k,
      peers.filter((v) => v[k]).length,
    ]),
  );
  assert.deepEqual({ ...count(data[c.scene][c.policy]) }, c.count);
}
const clone = structuredClone(doc.blocks[0].rows[0]);
clone.frames[0][0] = "unreadable";
assert.equal(inspect(clone, doc.templates[0], "normal").success, false);
console.log("PASS offline 432 trials / 98,298 screens / 179 joint passes");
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

      assert.equal(await page.locator("#success").textContent(), "0회 → 6회");
      for (const [index, scene] of [
        "delayed",
        "claim",
        "stopped",
        "after_late",
        "before_late",
        "queue_lost",
      ].entries()) {
        await page.locator("#presets button").nth(index).click();
        assert.equal(await page.locator("#scene").inputValue(), scene);
      }
      await page.locator("#options button").first().click();
      assert.equal(await page.locator("#right").inputValue(), "single");
      await page.locator("#decision").selectOption("hold");
      assert.match(
        await page.locator("#twins p").first().textContent(),
        /A 미표시 6회/,
      );
      await page.locator("#decision").selectOption("retry");
      assert.match(
        await page.locator("#twins p").last().textContent(),
        /재등장 6회/,
      );
      await page.locator("#twins button").last().click();
      assert.equal(await page.locator("#scene").inputValue(), "after_late");
      await page.locator("[data-t='570']").click();
      assert.equal(await page.locator("#clock").textContent(), "0.570초");
      await page
        .locator("details")
        .evaluateAll((nodes) => nodes.forEach((el) => (el.open = true)));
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
          for (const [id, key] of [
            ["screen", "screen"],
            ["success", "success"],
            ["headline", "bOk"],
          ]) {
            if (
              !el(id).textContent.endsWith(
                c.count[key] + "회 → " + d.count[key] + "회",
              )
            )
              fail(key);
          }
          const lanes = document.querySelectorAll(".lane");
          for (const [j, item] of [c, d].entries()) {
            el("playhead").value = item.tick;
            el("playhead").dispatchEvent(new Event("input"));
            for (const key of ["status", "pixel", "db", "extra", "measure"])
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
      "432 trials × 5 viewport sizes",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
