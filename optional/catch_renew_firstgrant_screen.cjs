"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const emit = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const input = require("node:readline").createInterface({
  input: process.stdin,
});
async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const pages = await Promise.all(
      Array.from({ length: 6 }, async (_, i) => {
        const page = await browser.newPage({
          locale: "ko-KR",
          viewport: { width: i % 2 ? 390 : 740, height: 690 },
          serviceWorkers: "block",
        });
        await page.route("**/*", (r) => r.abort());
        await page.setContent(
          '<!doctype html><html lang="ko"><meta charset="utf-8"><title>내 알림</title><style>body{margin:16px;background:#edf3f0;color:#193c37;font:17px sans-serif}article{padding:18px;line-height:1.7;white-space:pre-line;background:white;border-radius:16px}</style><h2>내 장바구니</h2><main></main></html>',
        );
        return page;
      }),
    );
    emit({ version: browser.version(), contexts: browser.contexts().length });
    for await (const line of input) {
      const payload = JSON.parse(line);
      assert.equal(payload.length, 6);
      const output = await Promise.all(
        pages.map((p, i) =>
          p.evaluate(async (d) => {
            const root = document.querySelector("main");
            root.replaceChildren();
            if (!d) return null;
            if (Date.now() >= d.until) return { late: true };
            const el = document.createElement("article");
            el.textContent =
              "재할인 · " +
              d.skus.join(" + ") +
              "\n지원 " +
              d.amount.toLocaleString("ko-KR") +
              "원\n배송 포함 " +
              d.total.toLocaleString("ko-KR") +
              "원\n결제 전에 다시 확인하세요";
            root.appendChild(el);
            const tick = () => new Promise((r) => requestAnimationFrame(r));
            await tick();
            await tick();
            const first = Date.now(),
              text = el.textContent;
            let end = first,
              count = 0,
              largest = 0;
            do {
              const r = el.getBoundingClientRect();
              if (
                document.visibilityState !== "visible" ||
                document.elementFromPoint(r.x + 4, r.y + 4) !== el ||
                !el.checkVisibility({
                  opacityProperty: true,
                  visibilityProperty: true,
                }) ||
                r.top < 0 ||
                r.bottom > innerHeight ||
                el.scrollWidth > el.clientWidth ||
                el.textContent !== text
              )
                throw Error("hidden");
              count++;
              await tick();
              const t = Date.now();
              largest = Math.max(largest, t - end);
              end = t;
            } while (end - first < 400);
            const nodes = root.childElementCount;
            el.remove();
            return { text, first, end, count, largest, nodes };
          }, payload[i]),
        ),
      );
      emit(output);
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
