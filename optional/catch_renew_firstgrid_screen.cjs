"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const input = require("node:readline").createInterface({
  input: process.stdin,
});
const emit = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const html =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><title>할인 확인</title><style>body{margin:20px;color:#12253c;background:#eef4f9;font:20px sans-serif}main{display:grid;grid-template-columns:1fr 1fr;gap:12px}output{padding:20px;background:white;font-weight:bold}</style><h1>관심 상품 · 비용 포함 금액</h1><main></main></html>';
async function run() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 960, height: 640 },
      serviceWorkers: "block",
    });
    await page.route("**/*", (r) => r.abort());
    await page.setContent(html);
    let jobs = [];
    emit({ browser: browser.version() });
    for await (const raw of input) {
      const m = JSON.parse(raw);
      if (m.start) {
        await page.evaluate(() =>
          document.querySelector("main").replaceChildren(),
        );
        jobs = [];
        emit({ ready: true });
      } else if (m.end) {
        const rows = await Promise.all(jobs);
        assert.equal(await page.locator("output").count(), rows.length);
        emit(rows);
      } else {
        jobs.push(
          page.evaluate(async ({ key, amount }) => {
            if (
              !/^(one|html|graph|both|api|reflow) · OW-(0[1-9]|1[0-9]|2[0-4])$/.test(
                key,
              ) ||
              amount !== 110000
            )
              throw Error("Unexpected product or amount");
            const card = document.createElement("output");
            card.textContent =
              key + " · " + amount.toLocaleString("ko-KR") + "원";
            const append = Date.now();
            document.querySelector("main").appendChild(card);
            await new Promise((r) =>
              requestAnimationFrame(() => requestAnimationFrame(r)),
            );
            const rect = card.getBoundingClientRect();
            if (
              document.visibilityState !== "visible" ||
              !card.checkVisibility({
                opacityProperty: true,
                visibilityProperty: true,
              }) ||
              rect.width < 300 ||
              rect.bottom > innerHeight ||
              rect.top < 0 ||
              document.elementFromPoint(rect.x + 6, rect.y + 6) !== card
            )
              throw Error("not visible");
            return { key, text: card.textContent, append, shown: Date.now() };
          }, m),
        );
      }
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exit(1);
});
