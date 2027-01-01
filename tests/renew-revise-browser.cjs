"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm"),
  assert = require("node:assert/strict"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-revise.ko.html"),
  html = fs.readFileSync(file, "utf8");
const extract = (id) =>
  html.match(new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'))[1];
const doc = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-revise.json"),
    "utf8",
  ),
);
assert.deepEqual(JSON.parse(extract("records")), doc);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:iframe|link|img|a)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const { collect, counts, inspect } = vm.runInNewContext(
    extract("model") + "\n({collect,counts,inspect})",
    Object.create(null),
    { timeout: 1500 },
  ),
  scenes = collect(doc);
const cases = [],
  fmt = (n) => n.toLocaleString("ko-KR"),
  totals = { stale: 0, kept: 0, success: 0, frames: 0, span: 0 };
function nearest(rows, t) {
  return [...rows].sort((a, b) => Math.abs(a[0] - t) - Math.abs(b[0] - t))[0];
}
for (const b of doc.blocks) {
  const { scene, rotation } = b;
  for (const [i, r] of b.rows.entries()) {
    const map = doc.templates[i],
      x = scenes[scene][r.policy][rotation];
    const frames = r.frames.flatMap(([h, ts]) => ts.map((t) => [t, map[h]]));
    totals.frames += frames.length;
    const sale = !["stock", "stock_wait"].includes(scene);
    const period = frames.filter(([t]) => t >= 900 && t < 2900);
    let bad = null,
      gain = null,
      span = 0,
      duration = 0,
      stale = false,
      newSeen = false;
    for (let j = 0; j < period.length; j++) {
      const [t, k] = period[j];
      if (k === "old" || (!sale && k === "new")) {
        stale = true;
        if (bad !== null) span += t - bad;
        bad = t;
      } else bad = null;
      if (k === "new") {
        newSeen = true;
        if (gain === null) gain = t;
        duration = Math.max(duration, t - gain);
      } else gain = null;
    }
    const kept = sale && period.at(-1)[1] === "new",
      success = !stale && (!sale || (kept && duration >= 1000));
    const reads = r.events.filter((e) => e.read !== null).length;
    for (const [k, v] of Object.entries({
      span,
      duration,
      stale,
      kept,
      success,
      reads,
    }))
      assert.equal(x[k], v, k);
    for (const [k, v] of Object.entries({ stale, kept, success, span }))
      totals[k] += Number(v);
    const status = !sale
      ? stale
        ? "품절 후 노출"
        : "품절 반영"
      : kept
        ? stale
          ? "뒤늦게 복구"
          : "새 가격 유지"
        : newSeen
          ? "새 가격 소실"
          : "새 가격 미표시";
    assert.equal(x.status, status);
    const broken = structuredClone(r);
    broken.frames[0][0] = "0".repeat(64);
    assert.equal(inspect(broken, map, scene).success, false);
    const tick = [350, 990, 1480, 1790, 2150, 2830, 720, 995][i],
      [t, k] = nearest(frames, tick),
      [q, p, d, w] = nearest(r.queue, tick);
    const change = r.events.find((e) => e.kind === 2);
    cases.push({
      scene,
      rotation,
      policy: r.policy,
      sale,
      success,
      kept,
      stale,
      status,
      tick,
      pixel:
        fmt(t) +
        "ms · " +
        { old: "90,000원", new: "85,000원", blank: "빈 화면" }[k],
      queue:
        fmt(q) +
        "ms · " +
        (p ? "정지" : "작동") +
        " · 표시 " +
        d +
        " · 대기 " +
        w,
      measure:
        "오표시 " +
        (stale ? fmt(span) + "ms" : "없음") +
        (sale ? " · 새 가격 연속 " + fmt(duration) + "ms" : "") +
        " · 원본 확인 " +
        reads +
        "회",
      operation:
        "처음 #" +
        r.events[0].state[1] +
        " → 변경 " +
        (change
          ? change.state[1]
            ? "#" + change.state[1]
            : "품절"
          : "신호 유실"),
    });
  }
}
assert.equal(cases.length, 512);
assert.deepEqual(totals, {
  stale: 112,
  kept: 272,
  success: 352,
  frames: 115856,
  span: 170386,
});
for (const c of cases) {
  const group = cases.filter(
    (x) => x.scene === c.scene && x.policy === c.policy,
  );
  const stats = counts(scenes[c.scene][c.policy]);
  for (const field of ["success", "kept", "stale"])
    assert.equal(stats[field], group.filter((x) => x[field]).length);
  c.good = stats.success;
  c.metric = c.sale ? stats.kept : stats.stale;
}
console.log("PASS 512 revisions, 115856 pixel samples and original IDs");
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
      assert.equal(
        await page.locator("#comparison").textContent(),
        "0회 → 8회",
      );
      assert.equal(
        await page.locator(".status").first().textContent(),
        "새 가격 미표시",
      );
      for (const [idx, status] of [
        "새 가격 미표시",
        "새 가격 소실",
        "품절 후 노출",
        "새 가격 미표시",
      ].entries()) {
        await page.locator("#presets button").nth(idx).click();
        assert.equal(
          await page.locator(".status").first().textContent(),
          status,
        );
      }
      await page.locator("#options button").first().click();
      assert.equal(
        await page.locator("#right").inputValue(),
        "arrival_replace",
      );
      await page.locator("[data-t='1480']").click();
      assert.equal(await page.locator("#clock").textContent(), "1.480초");
      const problems = await page.evaluate((cases) => {
        const el = (id) => document.getElementById(id),
          errors = [];
        document.querySelectorAll("details").forEach((v) => (v.open = true));
        for (const [i, c] of cases.entries()) {
          const d = cases[i - (i % 8) + ((i + 1) % 8)],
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
          el("left").dispatchEvent(new Event("change"));
          if (
            el("comparison").textContent !==
            c.metric + "회 → " + d.metric + "회"
          )
            fail("counts");
          if (
            !el("headline").textContent.endsWith(
              c.good + "회 → " + d.good + "회",
            )
          )
            fail("good");
          const lanes = document.querySelectorAll(".lane");
          for (const [j, item] of [c, d].entries()) {
            el("playhead").value = item.tick;
            el("playhead").dispatchEvent(new Event("input"));
            for (const key of ["pixel", "queue", "measure", "status"])
              if (lanes[j].querySelector("." + key).textContent !== item[key])
                fail(key);
            if (
              !lanes[j]
                .querySelector(".operation")
                .textContent.startsWith(item.operation)
            )
              fail("id");
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail("layout");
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
      "512 revision pairs × 5 offline widths",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
