"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const input = require("node:readline").createInterface({
  input: process.stdin,
});
const emit = (x) => process.stdout.write(JSON.stringify(x) + "\n");
async function run() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 780, height: 480 },
      serviceWorkers: "block",
    });
    await page.route("**/*", (r) => r.abort());
    await page.setContent(
      `<!doctype html><html lang="ko"><meta charset="utf-8"><title>묶음 확인</title><style>body{margin:36px;font:18px sans-serif;background:#f3f5fa;color:#112d42}output{display:block;padding:24px;background:white;line-height:1.8;white-space:pre-wrap}</style><h1>내 장바구니</h1><main></main></html>`,
    );
    emit({ browser: browser.version() });
    const seen = new Set();
    for await (const line of input) {
      const req = JSON.parse(line);
      if (req.reset) {
        await page.evaluate(() =>
          document.querySelector("main").replaceChildren(),
        );
        emit(true);
        continue;
      }
      assert.ok(req.ticket && !seen.has(req.ticket));
      seen.add(req.ticket);
      const result = await page.evaluate(async (v) => {
        const root = document.querySelector("main");
        const card = document.createElement("output");
        if (Date.now() >= v.before_ms) return null;
        const title = v.reason === "discount" ? "재할인" : "다른 조건";
        card.textContent =
          title +
          " · " +
          v.skus.join(" + ") +
          "\n배송 포함 " +
          v.total.toLocaleString("ko-KR") +
          "원 이하 · 확인 시점 기준\n" +
          (v.shipping_until_ms
            ? "배송 지원 최대 " +
              v.maxKRW.toLocaleString("ko-KR") +
              "원 · 상품·수량·지역 유지 시\n지원 기한 " +
              new Date(v.shipping_until_ms).toISOString()
            : "카트에서 다시 확인하세요");
        root.append(card);
        const tick = () => new Promise((r) => requestAnimationFrame(r));
        const visible = () => {
          const b = card.getBoundingClientRect();
          return (
            document.visibilityState === "visible" &&
            card.checkVisibility({
              opacityProperty: true,
              visibilityProperty: true,
            }) &&
            b.width > 410 &&
            b.bottom < innerHeight &&
            b.top >= 0 &&
            document.elementFromPoint(b.left + 8, b.top + 8) === card
          );
        };
        await tick();
        await tick();
        const shown = Date.now(),
          text = card.textContent;
        if (!visible() || shown >= v.before_ms) return null;
        let last = shown,
          samples = 1,
          gap = 0;
        while (last - shown < 750) {
          await tick();
          if (!visible() || text !== card.textContent) return null;
          const at = Date.now();
          gap = Math.max(gap, at - last);
          last = at;
          samples++;
        }
        const nodes = root.children.length;
        card.remove();
        return { text, shown, last, samples, gap, nodes };
      }, req);
      assert.ok(result && result.nodes === 1 && result.gap <= 200);
      emit(result);
    }
  } finally {
    await browser.close();
  }
}
run().catch((err) => {
  console.error(err);
  process.exit(1);
});
