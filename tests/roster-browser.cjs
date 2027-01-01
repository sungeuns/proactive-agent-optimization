"use strict";
// Local optional Chromium coverage. No network, cookies or external store.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const url = pathToFileURL(
  path.resolve(__dirname, "../docs/roster.ko.html"),
).href;
const raw = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/measured/roster.json"),
    "utf8",
  ),
);
const lantern = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/measured/lantern.json"),
    "utf8",
  ),
).trials;
const keys = ["plain", "json", "table", "roster", "direct"];
const num = (x) => x.toLocaleString("ko-KR");
const hit = (t, k) => {
  const m = t.modes[k];
  return (
    m.visible >= 500 && m.shown?.[0] === t.winner && m.shown?.[1] === t.truth[1]
  );
};
async function main() {
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ offline: true, serviceWorkers: "block" });
    p.setDefaultTimeout(5000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:"))
        errors.push(r.url().slice(0, 80));
    });
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text().slice(0, 120));
    });
    await p.goto(url);
    const text = (id) => p.locator("#" + id).innerText();
    const fit = async () =>
      assert.ok(
        await p.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            Array.from(
              document.querySelectorAll(
                "#positions button, table td, #download, #lantern-presets button, #lantern-download, #lantern-verdict",
              ),
            ).every((e) => e.scrollWidth <= e.clientWidth + 1),
        ),
      );
    assert.equal(await text("total"), "94,200원");
    assert.equal(await p.locator("#positions button").count(), 12);
    assert.equal(
      await p
        .locator(
          "script[src],link[href],img[src],a:not([href^='#']):not([download])",
        )
        .count(),
      0,
    );
    for (const width of [1366, 980, 801, 768, 414, 375, 320]) {
      await p.setViewportSize({ width, height: 980 });
      await fit();
      if (process.env.ROSTER_SHOTS && [1366, 375].includes(width)) {
        await p.screenshot({
          path: path.join(process.env.ROSTER_SHOTS, "roster-" + width + ".png"),
          fullPage: true,
        });
        await p.locator("#lantern").screenshot({
          path: path.join(
            process.env.ROSTER_SHOTS,
            "lantern-" + width + ".png",
          ),
        });
      }
    }
    await p.locator("#trial details summary").click();
    for (const [i, t] of raw.trials.entries()) {
      await p.locator("#positions button").nth(i).click();
      assert.equal(
        await p
          .locator("#positions button[aria-pressed=true]")
          .allTextContents()
          .then((a) => a.join()),
        String(t.winner),
      );
      assert.equal(await text("total"), num(t.truth[1]) + "원");
      const evidence = await p.locator("#evidence .row").allTextContents();
      assert.equal(evidence.length, 5);
      for (const [j, key] of keys.entries()) {
        const m = t.modes[key],
          actual = await text(key);
        assert.ok(
          actual.startsWith(
            hit(t, key) ? "성공" : m.shown ? "기준 미달" : "미표시",
          ),
        );
        assert.ok(
          actual.endsWith(
            raw.trials.filter((r) => hit(r, key)).length + " / 12회",
          ),
        );
        assert.ok(
          evidence[j].includes(m.shown ? num(m.visible) + "ms" : "표시 없음"),
        );
        assert.ok(
          evidence[j].includes(
            key === "direct"
              ? "내부 확인"
              : num(m.bytes) + "B · gzip " + num(m.gzip) + "B",
          ),
        );
      }
      await fit();
    }
    await p.locator("#positions button").first().press("Enter");
    assert.equal(await text("total"), "90,200원");
    const cap = p.locator("#cap");
    await cap.press("Home");
    for (let n = 1; n <= 12; n++) {
      if (n > 1) await cap.press("ArrowRight");
      assert.equal(await text("limit"), n + "회");
      assert.equal(
        await text("seq"),
        n + "건 성공 · 카트 " + (n * (25 - n)) / 2 + "회",
      );
      assert.ok(
        Math.abs(
          (await p.locator("#bar").evaluate((e) => parseFloat(e.style.width))) -
            (n * 100) / 12,
        ) < 0.01,
      );
      await fit();
    }
    assert.match(await text("gap"), /66회/);
    const [download] = await Promise.all([
      p.waitForEvent("download"),
      p.click("#download"),
    ]);
    assert.equal(download.suggestedFilename(), "offerwatch-roster-sample.json");
    const sample = fs.readFileSync(await download.path(), "utf8");
    assert.doesNotMatch(
      sample,
      /save10|genericRedemptionCode|@|promotionId|budget|email|coupon|password|customer/i,
    );
    assert.deepEqual(JSON.parse(sample), raw.sample);
    const selector = p.locator("#lantern-case");
    assert.equal(await selector.inputValue(), "used");
    assert.equal(await selector.locator("option").count(), 23);
    assert.equal(await text("lantern-proof"), "검사 실패");
    assert.equal(await text("lantern-cart"), "쿠폰 적용");
    const pair = (q) => q[0] + "번 · " + num(q[1]) + "원";
    for (const width of [1366, 320]) {
      await p.setViewportSize({ width, height: 980 });
      for (const t of lantern) {
        await selector.selectOption(t.name);
        assert.equal(
          await text("lantern-reads"),
          "공개 목록 " + t.reads + "회 조회",
        );
        assert.equal(
          await text("lantern-first"),
          t.first
            ? pair(t.first)
            : t.name === "anonymous"
              ? "동의 없어 보류"
              : t.firstStatus === 404
                ? "공개 정보 없음"
                : t.reads
                  ? "후보 없음"
                  : "조회 안 함",
        );
        assert.equal(
          await text("lantern-cart"),
          t.cart === "ready"
            ? "쿠폰 적용"
            : t.cart === "coupon_rejected"
              ? "쿠폰 거절"
              : "확인 안 함",
        );
        assert.equal(
          await text("lantern-proof"),
          t.proof === true
            ? "검사 통과"
            : t.proof === false
              ? "검사 실패"
              : "별도 검사 없음",
        );
        assert.equal(
          await text("lantern-final"),
          t.final
            ? (!t.first || pair(t.first) !== pair(t.final)
                ? "새 후보 · "
                : "") + pair(t.final)
            : t.finalStatus === 404
              ? "공개 정보 없음"
              : t.reads < 2
                ? "조회 안 함"
                : "후보 없음",
        );
        assert.equal(
          await text("lantern-shown"),
          t.shown ? "화면 표시 · " + pair(t.shown) : "알림 미표시",
        );
        if (t.shown)
          assert.ok(
            (await text("lantern-note")).includes(num(t.visible) + "ms"),
          );
        if (t.prior) assert.equal(await text("lantern-prior"), pair(t.prior));
        assert.ok((await text("lantern-reason")).length > 15);
        await fit();
      }
    }
    for (const key of ["person", "anonymous", "used", "race"]) {
      const button = p.locator('#lantern-presets button[value="' + key + '"]');
      await button.press("Enter");
      assert.equal(await selector.inputValue(), key);
      assert.equal(await button.getAttribute("aria-pressed"), "true");
    }
    assert.match(await text("lantern-summary"), /기본 17개 설정/);
    await selector.selectOption("reopen");
    assert.match(await text("lantern-final"), /새 후보/);
    assert.equal(await text("lantern-shown"), "알림 미표시");
    const retry = JSON.parse(
      fs.readFileSync(
        path.resolve(__dirname, "../results/measured/lantern-retry.json"),
        "utf8",
      ),
    ).trials;
    await p.locator("#lantern-retry summary").press("Enter");
    assert.equal(await p.inputValue("#retry-case"), "reopen");
    assert.match(await text("retry-summary"), /5건 중.*3건.*4건/);
    for (const width of [320, 1366]) {
      await p.setViewportSize({ width, height: 980 });
      if (process.env.ROSTER_SHOTS) {
        await p.selectOption("#retry-case", "reopen");
        await p.locator("#lantern-retry").screenshot({
          path: path.join(process.env.ROSTER_SHOTS, "retry-" + width + ".png"),
        });
      }
      for (const t of retry) {
        await p.selectOption("#retry-case", t.name);
        assert.ok((await text("retry-time")).includes(num(t.delay) + "ms"));
        for (const key of ["fresh", "late"]) {
          const m = t.modes[key];
          assert.equal(
            await text("retry-" + key),
            m.shown ? pair(m.shown) : "알림 미표시",
          );
          assert.equal(
            await text("retry-" + key + "-cost"),
            "공개 목록 " +
              m.reads +
              "회 · 카트 " +
              m.carts +
              "회" +
              (m.shown ? " · 연속 " + num(m.visible) + "ms" : ""),
          );
        }
        await fit();
      }
    }
    await p.locator("#lantern-cost summary").press("Enter");
    const counts = async (n, k) => {
      await p.fill("#cost-watches", String(n));
      await p.fill("#cost-carts", String(k));
      assert.ok(await p.isVisible("#cost-result"));
      const totals = [n, 1, 1].map((v, i) => v + (i === 2 ? +!!k : k));
      for (const [key, factor] of [
        ["one", 1],
        ["five", 5],
      ]) {
        const [each, first, all] = totals.map((v) => v + factor * k);
        assert.equal(
          await text("cost-" + key),
          num(each) + "회 → " + num(all) + "회",
        );
        assert.ok(
          (await text("cost-" + key + "-base")).includes(
            "공유하면 " + num(first) + "회",
          ),
        );
      }
      await fit();
    };
    assert.match(await text("cost-note"), /로컬 실험/);
    for (const width of [320, 375, 414, 768, 801, 980, 1366]) {
      await p.setViewportSize({ width, height: 980 });
      await counts(100, 10);
      assert.equal(await text("cost-five"), "160회 → 52회");
      assert.match(await text("cost-threshold"), /460건부터.*5,140건부터/);
      if (process.env.ROSTER_SHOTS && [320, 1366].includes(width))
        await p.locator("#lantern-cost").screenshot({
          path: path.join(process.env.ROSTER_SHOTS, "cost-" + width + ".png"),
        });
      await counts(1000000, 1000000);
    }
    for (const [n, k] of [
      [1, 0],
      [1, 1],
      [100, 0],
      [100, 1],
      [459, 10],
      [460, 10],
      [5139, 10],
      [5140, 10],
      [100, 100],
    ]) {
      await counts(n, k);
      const details = await text("cost-threshold");
      if (!k) assert.match(details, /알림도 0건/);
      if (n === 460 || n === 5140)
        assert.ok(
          (await text("cost-five-base")).includes(n === 460 ? "10배" : "100배"),
        );
    }
    for (const [n, k] of [
      [0, 0],
      [1, 2],
      [1, -1],
      [100, 1.1],
      ["", 0],
      [100, ""],
      [1000001, 12],
      [10.1, 2],
    ]) {
      await p.fill("#cost-watches", String(n));
      await p.fill("#cost-carts", String(k));
      assert.ok(!(await p.isVisible("#cost-result")));
      assert.match(await text("cost-note"), /정수로 입력/);
    }
    await counts(100, 10);
    await p.locator("#lantern-cost summary").press("Enter");
    await p.evaluate(() => {
      location.hash = "lantern-cost";
    });
    await p.waitForSelector("#lantern-cost[open] #cost-result");
    const [zip] = await Promise.all([
      p.waitForEvent("download"),
      p.click("#lantern-download"),
    ]);
    assert.equal(zip.suggestedFilename(), "offerwatch-lantern-0.1.0.zip");
    const archive = fs.readFileSync(await zip.path());
    assert.equal(archive.readUInt32LE(0), 0x04034b50);
    const plugin = path.resolve(
      __dirname,
      "../artifacts",
      zip.suggestedFilename(),
    );
    if (fs.existsSync(plugin))
      assert.deepEqual(archive, fs.readFileSync(plugin));
    assert.deepEqual(errors, []);
    console.log(
      "Roster passed 7 widths, 12 scenarios × 5 methods, 12 limits, keyboard, offline sample download, 23 Lantern cases, 8 follow-ups, shared cost calculator and plugin ZIP",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
