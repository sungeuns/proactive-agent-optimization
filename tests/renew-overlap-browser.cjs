"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  vm = require("node:vm"),
  crypto = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-overlap.ko.html"),
  html = fs.readFileSync(file, "utf8"),
  raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-overlap.json"),
  );
const digest = (raw) => crypto.createHash("sha256").update(raw).digest("hex");
assert.equal(
  digest(raw),
  "5a29d03a42c255c02e0fa608c7bbccb75756ef928fde7a33e9bfc672339e3239",
);
const doc = JSON.parse(raw);
const { supplement, ...original } = doc;
assert.equal(digest(JSON.stringify(original) + "\n"), supplement.trial_sha);
const embedded = (id) =>
  html.match(new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'))[1];
assert.deepEqual(JSON.parse(embedded("records")), doc);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const { collect, inspect, stats } = vm.runInNewContext(
  embedded("model") + "\n({collect,inspect,stats})",
  Object.create(null),
  { timeout: 1000 },
);
const data = collect(doc),
  cases = [],
  fmt = (n) => n.toLocaleString("ko-KR");
const labels = Object.fromEntries(
  supplement.sets[1].controls.map(([k, q, h]) => [h, k]),
);
assert.deepEqual(
  labels,
  Object.fromEntries(supplement.sets[0].controls.map(([k, q, h]) => [h, k])),
);
labels[supplement.sets[1].blank] = "blank";
const nearest = (rows, t) =>
  [...rows].sort((a, b) => Math.abs(a[0] - t) - Math.abs(b[0] - t))[0];
let total = 0,
  unresolved = 0,
  unknown = 0;
function duration(samples, key, min, max) {
  let start = null,
    longest = 0,
    count = 0;
  for (const [t, k] of samples) {
    if (t < min || t >= max) continue;
    if (k !== key) {
      start = null;
      continue;
    }
    if (start === null) {
      start = t;
      count++;
    }
    longest = Math.max(longest, t - start);
  }
  return [longest, count];
}
for (const b of doc.blocks) {
  const { rotation, scene } = b;
  for (const [lane, r] of b.rows.entries()) {
    const policy = r.policy,
      x = data[scene][policy][rotation];
    const samples = r.frames.flatMap(([h, ts]) =>
      ts.map((t) => [
        t,
        { A1: "A", A2: "A" }[labels[h]] || labels[h] || "unknown",
      ]),
    );
    total += samples.length;
    unknown += samples.filter(([, k]) => k === "unknown").length;
    unresolved += r.frames.some(([h]) => !(h in doc.templates[lane]));
    const [q, p, d, w] = r.queue[1],
      overlap = d + w > 1,
      renew = scene === "renew";
    const [aSpan, aCount] = duration(samples, "A", 100, renew ? 1760 : 2800),
      [bSpan, bCount] = duration(samples, "B", 350, 2080),
      [a2, n2] = duration(samples, "A", 1850, 2800);
    const invalid = samples.some(([, k]) => !["A", "B", "blank"].includes(k));
    const bOk = !invalid && bSpan >= 500,
      repeat = !invalid && (aCount > 1 || (renew && n2 > 1));
    const complete =
      !invalid &&
      !overlap &&
      !repeat &&
      aSpan >= 500 &&
      bOk &&
      bCount === 1 &&
      (!renew || a2 >= 500);
    assert.ok(
      samples.every(
        ([t, k], j) =>
          (j === 0 || t - samples[j - 1][0] <= 80) &&
          (k !== "B" || (t >= 350 && t < 2080)) &&
          (k !== "A" ||
            (t >= 100 && t < 2800 && (!renew || t < 1760 || t >= 1850))),
      ),
    );
    for (const [k, v] of Object.entries({
      overlap,
      bOk,
      complete,
      invalid,
      repeat,
      aSpan,
      aCount,
      bSpan,
      bCount,
      extra: renew ? a2 : null,
    }))
      assert.equal(x[k], v, k);
    const broken = structuredClone(r);
    broken.frames[0][0] = "read-gap";
    assert.equal(inspect(broken, labels, scene).complete, false);
    const tick = [275, 1090, 1930, 2150, 425, 670, 2480][lane];
    const [t, key] = nearest(samples, tick),
      [at, paused, shown, waiting] = nearest(r.queue, tick);
    const status = invalid
      ? "미확인"
      : !bCount
        ? "B 미표시"
        : !bOk
          ? "B 0.5초 미만"
          : aSpan < 500
            ? "첫 A 누락"
            : repeat
              ? "A 재등장"
              : renew && a2 < 500
                ? "새 행사 누락"
                : overlap
                  ? "중복 대기"
                  : "모두 성공";
    const posts = r.actors
      .flatMap((a) => a[3])
      .filter((row) => row[0] === "notify");
    assert.equal(x.posts.length, posts.length);
    cases.push({
      rotation,
      scene,
      policy,
      tick,
      overlap,
      bOk,
      complete,
      invalid,
      repeat,
      status,
      occupancy: fmt(q) + "ms · 표시 " + d + " · 대기 " + w,
      tiles: Math.max(d + w, 1),
      pixel:
        fmt(t) +
        "ms · " +
        {
          A: "A · 90,000원",
          B: "B · 85,000원",
          blank: "빈 화면",
          unknown: "판독 불가",
        }[key],
      queue:
        fmt(at) +
        "ms · " +
        (paused ? "정지" : "작동") +
        " · 표시 " +
        shown +
        " · 대기 " +
        waiting,
      measure:
        "첫 행사 A " +
        fmt(aSpan) +
        "ms · B " +
        fmt(bSpan) +
        "ms" +
        (renew ? " · 새 A " + fmt(a2) + "ms" : ""),
      refs: posts.map((v) => "#" + v[4]),
    });
  }
}
assert.deepEqual(
  [total, unresolved, unknown, cases.length],
  [79751, 357, 29, 392],
);
assert.deepEqual(Object.fromEntries(Object.entries(stats(cases))), {
  overlap: 91,
  complete: 227,
  bOk: 262,
  invalid: 28,
  repeat: 20,
});
for (const c of cases) {
  const group = cases.filter(
    (x) => x.scene === c.scene && x.policy === c.policy,
  );
  const expected = stats(data[c.scene][c.policy]);
  c.count = {};
  for (const key of ["overlap", "complete", "bOk", "invalid", "repeat"]) {
    c.count[key] = group.filter((r) => r[key]).length;
    assert.equal(expected[key], c.count[key]);
  }
}
console.log(
  "PASS 392 trials, 79,751 samples, two independent control sets and original payload",
);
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
      assert.equal(await page.locator("#bCount").textContent(), "0회 → 7회");
      assert.equal(await page.locator("#overlap").textContent(), "7회 → 0회");
      for (const [i, s] of [
        "apps",
        "late",
        "renew",
        "abandon",
        "outage",
        "styles",
      ].entries()) {
        await page.locator("#presets button").nth(i).click();
        assert.equal(await page.locator("#scene").inputValue(), s);
      }
      await page.locator("#options button").first().click();
      assert.equal(await page.locator("#right").inputValue(), "auto");
      await page.locator("[data-t='1930']").click();
      assert.equal(await page.locator("#clock").textContent(), "1.930초");
      const problems = await page.evaluate((cases) => {
        const el = (id) => document.getElementById(id),
          errors = [];
        document.querySelectorAll("details").forEach((v) => (v.open = true));
        for (const [i, c] of cases.entries()) {
          const d = cases[i - (i % 7) + ((i + 1) % 7)],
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
            ["headline", "complete"],
            ["overlap", "overlap"],
            ["bCount", "bOk"],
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
            for (const key of ["status", "pixel", "queue", "measure"])
              if (lanes[j].querySelector("." + key).textContent !== item[key])
                fail(key);
            const card = el("occupancy").children[j];
            if (card.querySelector("p").textContent !== item.occupancy)
              fail("occupancy");
            if (card.querySelectorAll(".tilelist span").length !== item.tiles)
              fail("tiles");
            for (const ref of item.refs)
              if (
                !el(j ? "rightLog" : "leftLog").textContent.includes(
                  "표시 요청 " + ref,
                )
              )
                fail("id");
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
      "392 trials × 5 viewport sizes",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
