"use strict";
const assert = require("node:assert/strict");
async function main() {
  const browser = await require("playwright").chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      viewport: { width: 860, height: 620 },
    });
    const errors = [];
    page.on("request", (req) => errors.push(req.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><style>body{font:24px sans-serif;padding:18px}section{height:60px}output{padding:6px;background:#e0fad2;margin:18px}</style><h1>예산 안에 들어온 할인</h1><main></main></html>',
    );
    console.log(JSON.stringify(browser.version()));
    for await (const raw of require("node:readline").createInterface({
      input: process.stdin,
    })) {
      const result = await page.evaluate(async ({ cards, until, reset }) => {
        const root = document.querySelector("main");
        root.replaceChildren();
        if (reset) window.displayed = new Set();
        const committed = [],
          repeats = [];
        if (!cards) return { clear: root.childElementCount === 0 };
        for (const [name, card] of Object.entries(cards)) {
          if (name === "screen" && displayed.has(card.entry)) {
            repeats.push(card.entry);
            continue;
          }
          if (Date.now() >= until) continue;
          const line = document.createElement("section"),
            price = document.createElement("output");
          price.dataset.name = name;
          price.textContent = card.amount + "원";
          line.append(name + " · #" + card.entry, price);
          root.append(line);
          setTimeout(() => line.remove(), Math.max(0, until - Date.now()));
        }
        for (let i = 0; i < 2; i++)
          await new Promise((r) => requestAnimationFrame(r));
        const visible = {};
        for (const el of root.querySelectorAll("output")) {
          const r = el.getBoundingClientRect(),
            name = el.dataset.name;
          if (
            document.visibilityState === "visible" &&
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
            document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) ===
              el
          ) {
            visible[name] = Number(el.textContent.slice(0, -1));
            if (name === "screen") {
              displayed.add(cards[name].entry);
              committed.push(cards[name].entry);
            }
          }
        }
        return {
          visible,
          committed,
          repeats,
          stamp: Date.now(),
          foreground: document.visibilityState,
        };
      }, JSON.parse(raw));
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
