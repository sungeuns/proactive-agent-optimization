"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm"),
  crypto = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-acknowledge.ko.html"),
  html = fs.readFileSync(file, "utf8"),
  raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-acknowledge.json"),
  );
const digest = (raw) => crypto.createHash("sha256").update(raw).digest("hex");
assert.equal(
  digest(raw),
  "d7301ead80dcd15cafcf75e4f1d0eb1f38b360bb860a2489cd2e76cf63ea910d",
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
const { collect, inspect, count, read } = vm.runInNewContext(
  embedded("model") + "\n({collect,inspect,count,read})",
  Object.create(null),
  { timeout: 1000 },
);
const data = collect(doc),
  cases = [],
  fmt = (n) => n.toLocaleString("ko-KR");

const pixels = {
  A: "A · 90,000원",
  B: "B · 85,000원",
  blank: "빈 화면",
  unknown: "판독 미확인",
};
const answers = {
  hold: "재시도 보류",
  notify: "새 번호",
  receipt: "같은 번호",
  unknown: "불확실해 보류",
  archived: "이력 확인",
  busy: "표시·대기 중",
  late: "시간 부족",
};
function flow(row, t) {
  const [caller, receiver, again, second] = row.actors.map((a) =>
    a[3].filter((e) => e[1] <= t),
  );
  const has = (group, name) => group.find((e) => e[0] === name);
  let first = !caller.length
    ? "시도 전"
    : has(caller, "drop")
      ? "요청 미도착"
      : has(receiver, "kill")
        ? "수신기 종료"
        : has(receiver, "lost")
          ? "회신 경로 단절"
          : "요청 전달";
  const check = has(second, "check"),
    entry = has(second, "lookup"),
    saved = has(receiver, "saved"),
    reply = has(again, "reply");
  let proof = "아직 확인 전";
  if (check) {
    const counts = check[2];
    proof =
      counts[1] + counts[2]
        ? "표시 " + counts[1] + " · 대기 " + counts[2]
        : row.policy === "counts"
          ? "표시·대기 없음"
          : check[3].some(([, app, body]) => app && body)
            ? "이력 일치"
            : "이력 없음";
  } else if (entry) {
    proof = entry[2]
      ? "기존 번호 #" + entry[2]
      : entry[2] === 0
        ? "허가만 남음"
        : "기록 없음";
  } else if (has(second, "return")) {
    proof = "확인 없이 결정";
  } else if (saved) proof = "번호 #" + saved[2] + " 저장";
  else if (has(receiver, "permit") && has(receiver, "lookup"))
    proof = "호출 허가";
  const result = reply
    ? answers[reply[2]] + (reply[3] ? " #" + reply[3] : "")
    : again.length
      ? "응답 대기"
      : "시도 전";
  return { first, proof, result };
}
let total = 0;
for (const { rotation, scene, rows } of doc.blocks)
  for (const [i, row] of rows.entries()) {
    const policy = row.policy,
      x = data[scene][policy][rotation],
      ticks = [];
    for (const [h, ts] of row.frames)
      for (const t of ts) ticks.push([t, doc.templates[i][h] ?? "unknown"]);
    total += ticks.length;
    let begin = null,
      episodes = 0,
      span = 0,
      earliest = 0,
      late = false,
      invalid = false;
    assert.ok(
      ticks[0][0] < 0 &&
        ticks[0][1] === "blank" &&
        ticks.at(-1)[0] >= (scene === "paused" ? 3020 : 2180),
    );
    for (const [j, [t, k]] of ticks.entries()) {
      if (!["A", "B", "blank"].includes(k) || (j && t - ticks[j - 1][0] > 80))
        invalid = true;
      if (k !== "A") {
        begin = null;
        continue;
      }
      assert.ok(t >= 100);
      if (begin === null) {
        begin = t;
        episodes++;
      }
      if (t >= 1920) late = true;
      else {
        earliest++;
        span = Math.max(span, t - begin);
      }
    }
    const missing = !invalid && !earliest,
      repeat = !invalid && episodes > 1;
    const sends = row.actors.flatMap((a) =>
      a[3].filter((e) => e[0] === "notify"),
    );
    const calls = sends.length,
      duplicate = calls > 1;
    const screen = !invalid && episodes === 1 && span >= 500 && !late;
    const success = screen && calls === 1;
    const status = invalid
      ? "판독 미확인"
      : late
        ? "마감 뒤 표시"
        : repeat
          ? "A 재등장"
          : success
            ? "두 기준 통과"
            : screen
              ? "요청 중복"
              : missing
                ? "A 미표시"
                : "0.5초 미만";
    const attrs = {
      calls,
      span,
      invalid,
      missing,
      late,
      repeat,
      screen,
      success,
      duplicate,
      status,
    };
    for (const [k, v] of Object.entries(attrs)) assert.equal(x[k], v);
    const reply = row.actors[2][3].at(-1),
      returned = row.actors[3][3].find((e) => e[0] === "return");
    assert.deepEqual(reply.slice(2), returned.slice(2));
    if (reply[2] === "receipt") {
      assert.equal(calls, 1);
      assert.deepEqual(row.stored, [sends[0][4]]);
      assert.equal(sends[0][4], reply[3]);
    }
    const ticksToCheck = [0, 200, 570, 960, 1270, 1770, 2130];
    for (const t of ticksToCheck)
      assert.deepEqual({ ...read(x, t) }, flow(row, t));
    const tick = ticksToCheck[rotation + 1];
    const [at, label] = [...ticks].sort(
      (a, b) => Math.abs(a[0] - tick) - Math.abs(b[0] - tick),
    )[0];
    cases.push({
      scene,
      policy,
      rotation,
      tick,
      type:
        reply[2] === "receipt"
          ? "reused"
          : reply[2] === "notify"
            ? "new"
            : "none",
      ...attrs,
      ...flow(row, tick),
      pixel: fmt(at) + "ms · " + pixels[label],
      measure: "A 최장 " + fmt(span) + "ms · 화면 요청 " + calls + "회",
    });
  }
assert.deepEqual(
  [
    cases.length,
    total,
    ...["screen", "success", "duplicate", "repeat", "missing", "invalid"].map(
      (k) => cases.filter((c) => c[k]).length,
    ),
  ],
  [396, 65046, 165, 159, 72, 59, 120, 5],
);
for (const c of cases) {
  const g = cases.filter((y) => y.scene === c.scene && y.policy === c.policy);
  assert.equal(g.length, 6);
  c.count = Object.fromEntries(
    ["screen", "success", "duplicate", "repeat", "missing", "invalid"].map(
      (k) => [k, g.filter((y) => y[k]).length],
    ),
  );
  assert.deepEqual({ ...count(data[c.scene][c.policy]) }, c.count);
}
const buckets = {};
for (const type of ["reused", "new", "none"]) {
  const g = cases.filter((v) => v.type === type);
  const totals = [
    g.filter((v) => v.success).length,
    g.filter((v) => v.screen && !v.success).length,
    g.filter((v) => v.repeat).length,
    g.filter((v) => v.status === "0.5초 미만").length,
    g.filter((v) => v.missing).length,
    g.filter((v) => v.invalid).length,
  ];
  assert.equal(
    totals.reduce((a, b) => a + b),
    g.length,
  );
  buckets[type] = totals;
}
assert.deepEqual(buckets, {
  reused: [34, 0, 0, 12, 12, 2],
  new: [72, 6, 59, 24, 6, 1],
  none: [53, 0, 0, 11, 102, 2],
});
const clone = structuredClone(doc.blocks[0].rows[1]);
assert.equal(inspect(clone, doc.templates[1], "drop").success, true);
clone.frames[0][0] = "unreadable";
assert.equal(inspect(clone, doc.templates[1], "drop").success, false);
console.log("PASS offline 396 trials / 65,046 samples / 159 joint passes");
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
        "purge",
        "busy",
        "active",
        "brief",
        "paused",
        "after",
      ].entries()) {
        await page.locator("#presets button").nth(index).click();
        assert.equal(await page.locator("#scene").inputValue(), scene);
      }
      for (const [type, totals] of Object.entries(buckets)) {
        await page.locator("#receiptType").selectOption(type);
        const names = [
          "두 기준 통과",
          "화면만 통과",
          "재등장",
          "0.5초 미만",
          "마감 전 미표시",
          "판독 미확인",
        ];
        assert.deepEqual(
          await page.locator("#receiptCount span").allTextContents(),
          totals.flatMap((n, i) => (n ? [names[i] + " " + n + "회"] : [])),
        );
        assert.deepEqual(
          await page
            .locator("#bars i")
            .evaluateAll((es) => es.map((e) => Number(e.style.flexGrow))),
          totals.filter((n) => n),
        );
      }
      await page.locator("#options button").first().click();
      assert.equal(await page.locator("#right").inputValue(), "hold");
      await page.locator("#decision").selectOption("safe");
      assert.match(
        await page.locator("#twins span").first().textContent(),
        /미표시 6회/,
      );
      await page.locator("#decision").selectOption("history");
      for (const text of await page.locator("#twins span").allTextContents())
        assert.match(text, /성공 6\/6/);
      await page.locator("#decision").selectOption("receipt");
      assert.match(
        await page.locator("#twins span").last().textContent(),
        /재등장 6회/,
      );
      await page.locator("#twins button").last().click();
      assert.equal(await page.locator("#scene").inputValue(), "after");
      await page.locator("[data-t='960']").click();
      assert.equal(await page.locator("#clock").textContent(), "0.960초");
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
            ["headline", "duplicate"],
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
            for (const key of [
              "status",
              "pixel",
              "first",
              "proof",
              "result",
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
      "396 trials × 5 viewport sizes",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
