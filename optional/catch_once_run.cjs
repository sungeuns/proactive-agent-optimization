"use strict";
// One isolated document per case. Observe the twelve cells from screenshots only.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright");
const sharp = require("sharp");
const W = 216,
  H = 88;
const html = `<!doctype html><html lang="ko"><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;background:#f4f5ed;display:grid;grid-template-columns:repeat(3,${W}px)}
section{height:${H}px;padding:4px 6px;overflow:hidden}
p{width:204px;height:37px;line-height:37px;margin:1px 0;color:white;background:#104640;
text-align:center;border-radius:7px;font-family:system-ui;font-size:15px;font-weight:bold}
</style><body>${"<section></section>".repeat(12)}</body></html>`;

async function capture(cdp) {
  const { data } = await cdp.send("Page.captureScreenshot", {
    format: "png",
    optimizeForSpeed: true,
  });
  const { data: pixels, info } = await sharp(Buffer.from(data, "base64"))
    .removeAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  assert.deepEqual([info.width, info.height, info.channels], [W * 3, H * 4, 3]);
  return Array.from({ length: 12 }, (_, i) => {
    const hash = createHash("sha256");
    for (let y = 0; y < H; y++) {
      const offset = ((Math.floor(i / 3) * H + y) * W * 3 + (i % 3) * W) * 3;
      hash.update(pixels.subarray(offset, offset + W * 3));
    }
    return hash.digest("hex");
  });
}

async function main() {
  const browser = await chromium.launch();
  try {
    const errors = [];
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
      viewport: { width: W * 3, height: H * 4 },
      deviceScaleFactor: 1,
    });
    page.on("request", () => errors.push("unexpected request"));
    page.on("pageerror", (e) => errors.push(e.message));
    const cdp = await page.context().newCDPSession(page);
    await page.setContent(html);
    for (const name of [
      "seller",
      "reader",
      "carry",
      "surface",
      "mount",
      "once",
    ])
      await page.addScriptTag({ path: "docs/catch-" + name + ".js" });
    await page.evaluate(() => {
      const cells = [...document.querySelectorAll("section")];
      function build({ sku, total }) {
        const el = document.createElement("p");
        el.textContent = sku + "  ·  " + total.toLocaleString("ko-KR") + "원";
        return el;
      }
      window.sample = async (total) => {
        for (const slot of cells) {
          slot.replaceChildren();
          if (total) slot.append(build({ sku: "SKU0000", total }));
        }
        await document.fonts.ready;
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        );
      };
      window.setup = (zero) => {
        const watch = {
          series: "Shop",
          sku: "SKU0000",
          stop: 400,
          cap: 100000,
        };
        const clock = () => 200000 + Date.now() - zero;
        const owners = cells.map((slot, i) => {
          const api = i % 2 ? CatchOnce : OfferMount;
          if (api.bind(slot, watch) !== "bound") throw Error("setup");
          return api.create({ slot, build, clock });
        });
        const state = Array(6).fill(null);
        window.trigger = (i, updates) => {
          const at = updates.at(-1)[0];
          const body = CatchSeller.publish({
            series: "Shop",
            tables: updates.map(([t, total]) => [t, { SKU0000: total }]),
          });
          const [left, right] = owners.slice(i * 2, i * 2 + 2);
          const next = CatchCarry.step(state[i], watch, ["sync", at, at, body]);
          state[i] = next.state;
          const { reply } = CatchCarry.step(state[i], watch, ["peek", at, at]);
          if (reply.status !== "review") throw Error("no review");
          const ticket = {
            ...reply,
            scheduled: false,
            may_display: false,
            sent: false,
          };
          const start = clock();
          const { total } = ticket;
          const req = {
            series: "Shop",
            sku: "SKU0000",
            cap: 100000,
            observed: at,
            ticket,
            sale: 220000,
            firm: at * 1000 + 5500,
            consent: true,
            quote: {
              sku: "SKU0000",
              total,
              unit: total,
              fee: 0,
              quantity: 1,
              stock: true,
              currency: "KRW",
              at: start - 10,
              end: start,
              until: 220000,
            },
          };
          const status = [left.present(req), right.present(req)];
          return {
            i,
            start: start - 200000,
            end: clock() - 200000,
            ticket,
            status,
          };
        };
        for (let i = 0; i < 6; i++) {
          const body = CatchSeller.publish({
            series: "Shop",
            tables: [[100, { SKU0000: 120000 }]],
          });
          state[i] = CatchCarry.step(null, watch, [
            "sync",
            100,
            100,
            body,
          ]).state;
        }
        window.closePair = (index, withdraw) => {
          const status = owners
            .slice(2 * index, 2 * index + 2)
            .map((host) => (withdraw ? host.withdraw() : host.dismiss()));
          if (withdraw)
            state[index] = CatchCarry.step(state[index], watch, [
              "withdraw",
            ]).state;
          return { i: index, at: clock() - 200000, status };
        };
        // A later update should find the watch and the display both closed.
        window.withdrawnRetry = () => {
          const body = CatchSeller.publish({
            series: "Shop",
            tables: [
              [200, { SKU0000: 99000 }],
              [204, { SKU0000: 98000 }],
            ],
          });
          const { reply } = CatchCarry.step(state[5], watch, [
            "sync",
            204,
            204,
            body,
          ]);
          return {
            at: clock() - 200000,
            reader: reply.status,
            status: owners.slice(10).map((host) => host.present(null)),
          };
        };
      };
    });
    const templates = {};
    for (const v of [0, 99000, 98000, 0]) {
      await page.evaluate((x) => sample(x), v);
      const keys = await capture(cdp);
      const label = v ? String(v) : "blank";
      for (const k of keys) assert.equal((templates[k] ??= label), label);
    }
    const frames = [],
      zero = Date.now(),
      since = () => Date.now() - zero;
    const wait = async (ms) => delay(Math.max(0, ms - since()));
    await page.evaluate((t) => setup(t), zero);
    const actions = async () => {
      await wait(220);
      const first = await page.evaluate(() =>
        Array.from({ length: 6 }, (_, i) =>
          trigger(i, [
            [100, 120000],
            [200, 99000],
          ]),
        ),
      );
      await wait(830);
      const removed = await page.evaluate(() => [
        closePair(2, false),
        closePair(5, true),
      ]);
      await wait(1200);
      const changed = await page.evaluate(() =>
        trigger(3, [
          [200, 99000],
          [201, 98000],
        ]),
      );
      await wait(4250);
      const second = await page.evaluate(() => [
        trigger(0, [
          [200, 99000],
          [204, 99000],
        ]),
        trigger(1, [
          [200, 99000],
          [204, 98000],
        ]),
        trigger(2, [
          [200, 99000],
          [204, 98000],
        ]),
        trigger(4, [
          [200, 99000],
          [202, 120000],
          [204, 99000],
        ]),
        withdrawnRetry(),
      ]);
      return { first, removed, changed, second };
    };
    const observe = async () => {
      while (since() < 8450) {
        const start = since(),
          keys = await capture(cdp);
        frames.push([start, keys.map((k) => templates[k] ?? "?"), since()]);
        await delay(12);
      }
    };
    const [log] = await Promise.all([actions(), observe()]);
    assert.deepEqual(errors, []);
    process.stdout.write(
      JSON.stringify({ version: browser.version(), templates, log, frames }),
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
