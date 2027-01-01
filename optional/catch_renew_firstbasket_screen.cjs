"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const input = require("node:readline").createInterface({
  input: process.stdin,
});
const emit = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const html =
  '<!doctype html><html lang="ko"><meta charset="utf-8"><title>할인 확인</title><style>body{margin:20px;color:#12253c;background:#eef4f9;font:20px sans-serif}main{display:grid;grid-template-columns:1fr 1fr;gap:12px}output{padding:20px;background:white;font-weight:bold}</style><h1>선택한 장바구니 · 배송 포함 금액</h1><main></main></html>';
async function run() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 960, height: 1920 },
      serviceWorkers: "block",
    });
    await page.route("**/*", (r) => r.abort());
    await page.setContent(html);

    emit({ browser: browser.version() });
    const seen = new Map();
    for await (const raw of input) {
      const m = JSON.parse(raw);
      if (m.reset) seen.clear();
      if (m.lookup) {
        emit(seen.get(m.lookup) || null);
        continue;
      }
      if (!m.reset && !m.hide) assert.ok(m.ticket && !seen.has(m.ticket));
      const reply = await page.evaluate(
        async ({ reset, hide, mode, key, skus, total, until, reason }) => {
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
            !/^(price|awake|html|proof|hidden|skip|flat)$/.test(mode) ||
            !/^[0-7]$/.test(key) ||
            !Array.isArray(skus) ||
            skus.length < 2 ||
            !skus.every((v) => /^INBOX-[0-9]$/.test(v)) ||
            !/^(discount|restock|both)$/.test(reason) ||
            !Number.isInteger(total) ||
            ![45000, 110000].includes(total) ||
            !Number.isSafeInteger(until)
          )
            throw Error("bad offer");
          if (Date.now() >= until) return { expired: Date.now() };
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
            { discount: "재할인", restock: "재입고", both: "재입고·재할인" }[
              reason
            ] +
            " · " +
            skus.join(" + ") +
            " · " +
            total.toLocaleString("ko-KR") +
            "원";
          await new Promise((r) =>
            requestAnimationFrame(() => requestAnimationFrame(r)),
          );
          const shown = Date.now();
          const expire = () => {
            card.hidden = true;
            card.textContent = "";
          };
          if (shown >= until) {
            expire();
            return { expired: shown };
          }
          card.dataset.shown = String(shown);
          setTimeout(() => {
            if (card.dataset.shown === String(shown)) expire();
          }, until - shown);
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
          return {
            key,
            reused,
            text: card.textContent,
            append,
            shown,
            nodes: root.querySelectorAll("#" + id).length,
          };
        },
        m,
      );
      if (!m.hide && !m.reset) assert.ok(reply.expired || reply.nodes === 1);
      if (reply.shown)
        seen.set(m.ticket, {
          seq: m.seq,
          skus: m.skus,
          reason: m.reason,
          total: m.total,
          shown_ms: reply.shown,
        });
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
