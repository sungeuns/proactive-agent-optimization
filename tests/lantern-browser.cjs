"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
async function main() {
  const root = path.resolve(__dirname, "..");
  const url = pathToFileURL(path.join(root, "docs/lantern.ko.html")).href;
  const obs = JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/lantern-timing.json"),
      "utf8",
    ),
  );
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url && !r.url().startsWith("blob:"))
        errors.push(r.url().slice(0, 60));
    });
    await page.goto(url);
    const text = (id) => page.locator("#" + id).innerText();
    assert.equal(await page.locator("#case option").count(), 16);
    assert.equal(await text("original"), "5/16");
    assert.equal(await text("hits"), "10/16");
    assert.match(await text("shared"), /100회에서 1회.*10건.*90건/);
    assert.match(await text("release"), /9초.*기다립니다/);
    assert.equal(await page.inputValue("#case"), "oneSpent");
    assert.equal(await text("result"), "알림 미표시");
    const fit = () =>
      page.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth &&
          Array.from(
            document.querySelectorAll(
              "td,th,button,#download,#notice,.bar,.comparison,.resumed,.example",
            ),
          ).every((e) => e.scrollWidth <= e.clientWidth + 1),
      );
    for (const w of [320, 375, 414, 768, 800, 1000, 1366]) {
      await page.setViewportSize({ width: w, height: 1100 });
      await page.selectOption("#case", "oneSpent");
      await page.locator("#choices button[value=json]").press("Enter");
      assert.equal(await text("result"), "지금 · 94,200원");
      assert.ok(await fit(), w + "px");
      if (process.env.LANTERN_SHOTS && [320, 375, 1366].includes(w))
        await page.screenshot({
          path: path.join(process.env.LANTERN_SHOTS, w + ".png"),
          fullPage: true,
        });
      if (w !== 320 && w !== 1366) continue;
      await page.locator('nav a[href="#discovery"]').press("Enter");
      await page.locator("#wording").press("End");
      assert.equal(await text("false"), "2/32건");
      assert.doesNotMatch(await text("description"), /get_coupon_timing/);
      const observed = {
        main: [
          [5, 8, 10, 10],
          [1, 0, 2, 3],
          [1, 4, 4, 3],
          [3, 4, 4, 4],
        ],
        small: Array(4).fill([0, 0, 0, 0]),
        panel: [
          [8, 16, 16, 16],
          [4, 8, 8, 8],
          [2, 4, 4, 4],
          [2, 4, 4, 4],
        ],
      };
      for (const [model, scores] of Object.entries(observed)) {
        await page.selectOption("#model", model);
        for (const [i, lang] of ["all", "ko", "en", "ja"].entries()) {
          await page.selectOption("#locale", lang);
          const n = [16, 8, 4, 4][i];
          for (const [j, wording] of [
            "current",
            "specific",
            "localized",
            "opaque",
          ].entries()) {
            await page.selectOption("#wording", wording);
            assert.equal(await text("original"), scores[i][0] + "/" + n);
            assert.equal(await text("hits"), scores[i][j] + "/" + n);
            const bad = model === "main" && j === 3 && i < 2 ? 2 : 0;
            assert.equal(await text("false"), bad + "/" + n * 2 + "건");
            assert.equal(
              (await text("description")).includes("get_coupon_timing"),
              j !== 3,
            );
            assert.ok(await fit(), [w, model, lang, wording].join(" "));
          }
        }
      }
      await page.selectOption("#model", "main");
      await page.selectOption("#locale", "all");
      await page.selectOption("#wording", "localized");
      assert.match(await text("retrieval"), /16\/16건/);
      await page.locator('nav a[href="#scope"]').press("Enter");
      assert.equal(await page.locator("#scope-query option").count(), 24);
      assert.match(await text("scope-next"), /내 계정/);
      assert.match(await text("scope-choices"), /쿠폰 시점.*쿠폰 시점/);
      for (const [name, hits, bad] of [
        ["current", 2, 7],
        ["scoped", 2, 8],
        ["guided", 0, 2],
        ["names", 7, 9],
      ]) {
        await page.selectOption("#scope-mode", name);
        assert.match(
          await text("scope-score"),
          new RegExp(hits + "/8건.* " + bad + "/16건"),
        );
      }
      for (let i = 1; i <= 24; i++) {
        await page.selectOption(
          "#scope-query",
          "S" + String(i).padStart(2, "0"),
        );
        assert.ok(await fit(), w + "px scope request " + i);
      }
      await page.selectOption("#scope-model", "small");
      assert.match(await text("scope-score"), /0\/8건.* 0\/16건/);
      await page.selectOption("#scope-model", "main");
      await page.selectOption("#scope-query", "S03");
      await page.locator('nav a[href="#binding"]').click();
      for (const [kind, n] of [
        ["separate", 100],
        ["ten", 10],
        ["shared", 1],
      ]) {
        await page.selectOption("#group", kind);
        assert.equal(
          await text("count"),
          "공개 조회 " + n + "회 · 지금 10건 · 대기 90건",
        );
        assert.match(await text("elapsed"), /\d+\.\d{3}초 \/ \d+\.\d{3}초/);
        assert.ok(await fit(), w + "px group " + kind);
      }
      for (const [scope, state] of Object.entries({
        global: "지금 카트 확인",
        unsure: "조회 보류",
        revoked: "감시 중지",
        end: "희망 시각까지 대기",
      })) {
        await page.selectOption("#purpose", scope);
        assert.equal(await text("action"), state);
        assert.ok(await fit(), w + "px " + scope);
      }
      for (const mode of ["immediate", "scheduled", "end", "json"]) {
        await page
          .locator("#choices button[value=" + mode + "]")
          .press("Enter");
        assert.equal(
          await page.locator("button[aria-pressed=true]").count(),
          1,
        );
        let hits = 0,
          early = 0,
          avoidable = 0,
          carts = 0;
        for (const t of obs.trials) {
          await page.selectOption("#case", t.name);
          const now = t.now[mode],
            s = t.slots[Number(!now)],
            view = s?.display[mode];
          assert.equal(
            await text("result"),
            view
              ? (now ? "지금" : "4초 뒤") +
                  " · " +
                  view[1].toLocaleString("ko-KR") +
                  "원"
              : s
                ? "알림 미표시"
                : "감시 종료",
          );
          assert.equal(await text("view"), t.view + "초");
          assert.equal(
            await text("last"),
            t.last === null ? "비공개" : t.last ? "예" : "아니요",
          );
          assert.equal(
            await text("expiry"),
            t.expiry === null ? "알 수 없음" : t.expiry + "초 뒤",
          );
          assert.equal(await page.locator(".steps .active").count(), s ? 1 : 0);
          if (view) {
            assert.ok(
              (await text("record")).includes(
                view[2].toLocaleString("ko-KR") + "ms",
              ),
            );
            hits++;
            early += +now;
            avoidable += Number(now && !!t.slots[1]?.reference);
          }
          carts += Number(!!s?.carts.includes(mode));
          assert.ok(await fit(), w + "px " + t.name);
        }
        assert.deepEqual(
          (await page.locator(".chosen td").allTextContents()).map(Number),
          [hits, avoidable, carts],
        );
        assert.ok(
          (await text("summary")).includes(
            hits + "/14건 표시, " + early + "건",
          ),
        );
      }
    }
    await page.locator("summary").press("Enter");
    assert.match(await text("formats"), /HTML은 9건, JSON은 9건/);
    assert.match(await text("race"), /8개.*8번.*1번/);
    const [plugin] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#download").click(),
    ]);
    assert.equal(plugin.suggestedFilename(), "offerwatch-lantern-0.2.0.zip");
    assert.deepEqual(
      fs.readFileSync(await plugin.path()),
      fs.readFileSync(path.join(root, "artifacts", plugin.suggestedFilename())),
    );
    assert.deepEqual(errors, []);
    console.log(
      "Lantern timing passed 7 widths, 16 cases × 4 choices, 48 discovery views and 4 scopes on desktop and mobile, keyboard, plugin bytes, local only",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
