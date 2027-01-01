"use strict";
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const { trial } = require("../tools/tray_demo.cjs");
const assert = require("node:assert/strict");
const duration = 14000;
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const input = createInterface({ input: process.stdin });
  const iterator = input[Symbol.asyncIterator]();
  const send = (v) => process.stdout.write(JSON.stringify(v) + "\n");
  const get = async () => JSON.parse((await iterator.next()).value);
  const browser = await chromium.launch();
  try {
    const spec = await get();
    const p = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 1240, height: 870 },
    });
    const errors = [];
    p.on("request", () => errors.push("network"));
    p.on("pageerror", (e) => errors.push(e.message));
    await p.setContent(
      `<!doctype html><html lang="ko"><meta charset=utf-8><meta http-equiv=Content-Security-Policy content="default-src 'none'; style-src 'unsafe-inline'; connect-src 'none'"><title>단품 확인</title><style>body{padding:36px;background:#f3f6f3;font:17px system-ui;color:#17443e}h1{margin:4px 0 8px}main{margin-top:20px;display:grid;grid-template-columns:repeat(5,1fr);gap:14px}article{padding:15px 20px;background:white;border-radius:12px;border:1px solid #dae7df}strong{display:block;font-size:23px;color:#167452;min-height:35px}</style>OfferWatch · 로컬 실험<h1>장바구니에서 확인한 금액</h1>상품 한 개와 배송비를 합친 금액입니다. 주문이나 재고 확보는 하지 않았습니다.<main></main></html>`,
    );
    await p.evaluate((items) => {
      const root = document.querySelector("main");
      window.stamps = {};
      window.cells = new Map(
        items.map((k) => {
          const el = document.createElement("article"),
            v = document.createElement("strong");
          el.textContent = k;
          el.append(v);
          root.append(el);
          return [k, v];
        }),
      );
      window.visible = (el) => {
        const b = el.getBoundingClientRect(),
          css = getComputedStyle(el);
        return (
          !document.hidden &&
          css.display !== "none" &&
          css.visibility === "visible" &&
          Number(css.opacity) > 0 &&
          b.width > 0 &&
          b.height > 0 &&
          b.top >= 0 &&
          b.left >= 0 &&
          b.right <= innerWidth &&
          b.bottom <= innerHeight &&
          document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === el
        );
      };
    }, spec.items);
    await p.evaluate(() => document.fonts.ready.then(() => true));
    const row = await trial({
      ...spec,
      approved: true,
      duration,
      async read(skus, signal) {
        signal.throwIfAborted();
        send({ skus });
        const rows = await get();
        signal.throwIfAborted();
        return rows;
      },
      async onReport(t, signal) {
        signal.throwIfAborted();
        await p.evaluate(
          ([sku, total, deadline, ms]) => {
            const val = Number(total).toLocaleString("ko-KR") + "원";
            const cell = window.cells.get(sku),
              start = deadline - ms;
            if (Date.now() >= deadline || cell.textContent) throw Error("late or duplicate");
            cell.textContent = val;
            setTimeout(() => {
              cell.textContent = "";
            }, deadline - Date.now());
            function mark() {
              if (!window.visible(cell) || cell.textContent !== val || Date.now() >= deadline)
                throw Error("invalid display");
              return Date.now() - start;
            }
            requestAnimationFrame(() => {
              const first = mark();
              requestAnimationFrame(() => {
                window.stamps[sku] = [val, first, mark()];
              });
            });
          },
          [t.item, t.total, t.before, duration],
        );
        signal.throwIfAborted();
      },
    });
    await p.waitForFunction((n) => Object.keys(window.stamps).length === n, row.reports.length, {
      timeout: 1800,
    });
    const screen = await p.evaluate(async () => {
      const read = () =>
        Array.from(window.cells, ([sku, v]) => [sku, v.textContent, window.visible(v)]);
      const entries = read();
      for (const el of window.cells.values()) el.textContent = "";
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      return { entries, stamps: window.stamps, cleared: read().filter((r) => r[1]).length };
    });
    assert.deepEqual(errors, []);
    send({ record: { ...row, screen } });
  } finally {
    input.close();
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e.name, e.message);
  process.exitCode = 1;
});
