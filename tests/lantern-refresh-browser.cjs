"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
async function main() {
  const url = pathToFileURL(
    path.resolve(__dirname, "../docs/refresh.ko.html"),
  ).href;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url().slice(0, 80));
    });
    page.setDefaultTimeout(5000);
    await page.goto(url);
    const { trials, scores, texts, queue, queueScores } = JSON.parse(
      await page.locator("#data").textContent(),
    );
    assert.equal(trials.length, 24);
    assert.deepEqual(
      await page.locator("#reason-scores td").allTextContents(),
      ["4/4", "4", "8", "4/4", "3", "8", "3/4", "2", "8", "2/4", "2", "4"],
    );
    assert.equal(queue.length, 20);
    assert.equal(queueScores.structured.wrong, 8);
    assert.equal(queueScores.revisit.wrong, 4);
    assert.equal(Object.keys(scores).length, 7);
    assert.equal(trials.filter((t) => t.permitted.some(Boolean)).length, 20);
    assert.match(await page.innerText("#prior"), /잘못 앞당김/);
    assert.match(await page.innerText("#structured"), /희망 시각에 표시/);
    for (const [k, score] of Object.entries(scores)) {
      assert.deepEqual(
        await page.locator('tr[data-mode="' + k + '"] td').allTextContents(),
        [score.hit + "/20", String(score.wrong), String(score.carts)],
      );
    }
    await page.locator("summary").press("Enter");
    for (const width of [320, 1366]) {
      await page.setViewportSize({ width, height: 1100 });
      if (process.env.LANTERN_SHOTS)
        await page.screenshot({
          path: path.join(
            process.env.LANTERN_SHOTS,
            "refresh-" + width + ".png",
          ),
          fullPage: true,
        });
      for (const event of ["steady", "cart", "cancel", "after", "queue"]) {
        await page.selectOption("#queue-event", event);
        const part = queue.filter((r) => r.event === event);
        assert.equal(part.length, 4);
        const delays = part.map((r) => r.delayMs);
        const checks = part.filter((r) => r.extra !== null).length;
        assert.equal(
          await page.innerText("#queue-delay"),
          "대기 시작 후 " +
            Math.min(...delays) +
            "~" +
            Math.max(...delays) +
            "ms · 네 번째 조회 " +
            checks +
            "회",
        );
        for (const [k, s] of Object.entries(queueScores)) {
          const n = part.filter((r) => r.shown[k]).length;
          assert.deepEqual(
            await page
              .locator('tr[data-queue="' + k + '"] td')
              .allTextContents(),
            [n + "/4", s.hit + "/4", String(s.wrong)],
          );
          if (event === "cancel") assert.equal(n, 0);
        }
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      for (const t of trials) {
        await page.selectOption("#event", t.event);
        await page.selectOption("#style", String(t.style));
        const [a, b] = t.slots;
        for (const k of Object.keys(scores)) {
          await page.selectOption("#mode", k);
          const view = await page.evaluate(() => {
            const $ = (id) => document.getElementById(id).textContent;
            return {
              mode: document.querySelector(".chosen").dataset.mode,
              texts: [$("text0"), $("text1")],
              verdict: $("verdict"),
              record: $("record"),
              cart: $("cart"),
              late: $("late"),
              fit:
                document.documentElement.scrollWidth <= innerWidth &&
                Array.from(
                  document.querySelectorAll("td,th,.outcome,.pair div,select"),
                ).every((e) => e.scrollWidth <= e.clientWidth + 1),
            };
          });
          assert.equal(view.mode, k);
          assert.ok(view.fit, [width, t.style, t.event, k].join(" "));
          assert.deepEqual(
            view.texts,
            [a.before, a.after].map((x) => texts[t.style][x.structured]),
          );
          assert.equal(view.late, t.permitted[1] ? "표시 가능" : "표시 불가");
          assert.ok(
            view.cart.includes(
              "조기 " +
                (a.carts.includes(k) ? "조회" : "미조회") +
                " / 정시 " +
                (b.carts.includes(k) ? "조회" : "미조회"),
            ),
          );
          const i = t.slots.findIndex((s) => s.visible[k] >= 500);
          if (i < 0)
            assert.equal(
              view.verdict,
              t.permitted.some(Boolean) ? "표시 기회를 놓침" : "표시 기회 없음",
            );
          else {
            const s = t.slots[i];
            assert.equal(
              view.verdict,
              t.permitted[i]
                ? i
                  ? "희망 시각에 표시"
                  : "조기 표시"
                : "잘못 앞당김",
            );
            assert.equal(
              view.record,
              s.shown[k][1].toLocaleString("ko-KR") +
                "원 · 연속 " +
                s.visible[k] +
                "ms",
            );
          }
        }
      }
      await page.selectOption("#event", "release");
      await page.selectOption("#style", "0");
      await page.selectOption("#mode", "structured");
    }
    assert.deepEqual(errors, []);
    console.log(
      "Refresh replay passed 2 widths × 24 cases × 7 modes and 5 queue conditions × 5 modes offline",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
