"use strict";
const { chromium } = require("playwright");
const readline = require("node:readline");
async function main() {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 1120, height: 860 },
    });
    let errors = 0;
    page.on("pageerror", () => errors++);
    page.on("request", () => errors++);
    await page.setContent(
      '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><style>body{font:20px system-ui;color:#153d34;background:#eef4f1;padding:20px}main{display:grid;grid-template-columns:1fr 1fr;gap:12px}section{background:#fff;padding:12px 22px;border-radius:12px;border:1px solid #dee7e2}p{font-size:26px;min-height:42px;font-weight:bold;margin:8px 0 0}small{color:#4a5f59}</style></head><body><h2>OfferWatch · PriceBuddy</h2><main></main></body></html>',
    );
    const send = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
    send(browser.version());
    for await (const raw of readline.createInterface({
      input: process.stdin,
    })) {
      const request = JSON.parse(raw);
      if (request.init) {
        await page.evaluate((keys) => {
          const names = {
            cache: "기본 캐시",
            open: "시작 한 번",
            twice: "행사 중 두 번",
            timer: "3초마다",
            edges: "시작과 종료",
          };
          window.rows = [];
          for (const key of keys) {
            const box = document.createElement("section"),
              label = document.createElement("small"),
              price = document.createElement("p");
            label.textContent =
              names[key.split("_")[1]] +
              " · " +
              key.split("_")[0].toUpperCase();
            price.id = key;
            box.append(label, price);
            document.querySelector("main").append(box);
          }
        }, request.init);
        send(true);
      } else if (request.stop) {
        send({ errors, rows: await page.evaluate(() => window.rows) });
        break;
      } else {
        send(
          await page.evaluate(({ key, title, end }) => {
            const el = document.getElementById(key),
              at = Date.now();
            const row = { key, title, at, end, samples: [] };
            window.rows.push(row);
            if (at >= end) return at;
            el.textContent = title;
            const observe = () => {
              const now = Date.now();
              if (now >= end || now >= at + 950) {
                el.textContent = "";
                return;
              }
              const rect = el.getBoundingClientRect();
              const seen =
                el.innerText === title &&
                rect.bottom <= innerHeight &&
                rect.top >= 0 &&
                rect.width > 0 &&
                el.scrollWidth <= el.clientWidth &&
                document.visibilityState === "visible" &&
                document.elementFromPoint(rect.x + 8, rect.y + 9) === el;
              row.samples.push([now, seen]);
              requestAnimationFrame(observe);
            };
            requestAnimationFrame(() => requestAnimationFrame(observe));
            return at;
          }, request),
        );
      }
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  process.stderr.write(String(e));
  process.exitCode = 1;
});
