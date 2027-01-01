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

    emit({ browser: browser.version() });
    for await (const raw of input) {
      const m = JSON.parse(raw);
      const reply = await page.evaluate(
        async ({ reset, hide, mode, key, sku, total, until }) => {
          const root = document.querySelector("main");
          if (reset) {
            root.replaceChildren();
            return true;
          }
          if (hide) {
            for (const n of root.children) {
              n.hidden = true;
              n.textContent = "";
            }
            return true;
          }
          if (
            !/^(grid|inbox)$/.test(mode) ||
            !/^(grid|[a-f0-9]{32})$/.test(key) ||
            !/^OW-(0[1-9]|1[0-9]|2[0-4])$/.test(sku) ||
            ![105000, 110000].includes(total) ||
            Date.now() >= until
          )
            throw Error("bad offer");
          const id = mode + "-" + key;
          let card = document.getElementById(id);
          const reused = !!card;
          if (!card) {
            card = document.createElement("output");
            card.id = id;
            card.dataset.mode = mode;
            root.appendChild(card);
          }
          const append = Date.now();
          card.hidden = false;
          card.textContent =
            mode + " · " + sku + " · " + total.toLocaleString("ko-KR") + "원";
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
            document.elementFromPoint(rect.x + 6, rect.y + 6) !== card ||
            Date.now() >= until
          )
            throw Error("not visible");
          return {
            key,
            reused,
            text: card.textContent,
            append,
            shown: Date.now(),
            nodes: root.querySelectorAll('[data-mode="' + mode + '"]').length,
          };
        },
        m,
      );
      if (!m.hide && !m.reset) assert.equal(reply.nodes, 1);
      emit(reply);
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exit(1);
});
