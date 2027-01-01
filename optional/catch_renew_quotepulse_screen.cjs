"use strict";
const assert = require("node:assert/strict"),
  readline = require("node:readline");
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    const page = await browser.newPage({
        offline: true,
        viewport: { width: 900, height: 720 },
      }),
      errors = [];
    page.on("request", (r) => errors.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><style>body{padding:24px;font:24px sans-serif} div{height:80px}output{padding:8px;background:#efe}</style><h1>예산 이내로 바뀐 합계</h1><main></main></html>',
    );
    console.log(JSON.stringify(browser.version()));
    for await (const line of readline.createInterface({
      input: process.stdin,
    })) {
      const result = await page.evaluate(async ({ order, show, closeAt }) => {
        const tick = () => new Promise((r) => requestAnimationFrame(r));
        const area = document.querySelector("main");
        const visible = () => {
          const seen = {};
          for (const el of area.querySelectorAll("output")) {
            const r = el.getBoundingClientRect();
            if (
              r.width > 0 &&
              r.height > 0 &&
              r.left >= 0 &&
              r.top >= 0 &&
              r.right <= innerWidth &&
              r.bottom <= innerHeight &&
              el.checkVisibility({
                opacityProperty: true,
                visibilityProperty: true,
              }) &&
              document.elementFromPoint(
                r.x + r.width / 2,
                r.y + r.height / 2,
              ) === el
            )
              seen[el.id] = Number(el.textContent.replace(/[^0-9]/g, ""));
          }
          return seen;
        };
        if (!order) {
          const after = visible();
          area.replaceChildren();
          return { after };
        }
        area.replaceChildren();
        for (const id of order) {
          const row = document.createElement("div");
          row.textContent = id + "   ";
          if (id in show && Date.now() < closeAt) {
            const out = document.createElement("output");
            out.id = id;
            out.textContent = show[id].toLocaleString("ko-KR") + "원";
            row.append(out);
          }
          area.append(row);
        }
        setTimeout(
          () => area.replaceChildren(),
          Math.max(0, closeAt - Date.now()),
        );
        await tick();
        await tick();
        return {
          seen: visible(),
          foreground: document.visibilityState,
          stamp: Date.now(),
        };
      }, JSON.parse(line));
      assert.deepEqual(errors, []);
      console.log(JSON.stringify(result));
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
