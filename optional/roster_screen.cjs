"use strict";
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const modes = ["plain", "json", "table", "roster", "direct"];
// Same display and continuity criteria as the pinned Allowance trial.
// Measure the continuously visible period; break the run at a 100ms frame gap.
function start({ modes, end }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const lines = {},
    result = { frames: 0, late: 0, visible: {}, writes: [], first: {} };
  for (const k of modes) {
    const box = document.createElement("div"),
      label = document.createElement("span"),
      el = document.createElement("strong");
    label.textContent = k;
    box.append(label, el);
    main.append(box);
    lines[k] = { el, since: null, expected: "" };
    result.visible[k] = 0;
    result.first[k] = null;
  }
  window.record = (entries) => {
    for (const [mode, { sku, total }] of Object.entries(entries)) {
      const line = lines[mode];
      if (!line || line.expected || Date.now() >= end - 100)
        throw Error("unsupported write");
      line.el.textContent = line.expected =
        sku + " · " + total.toLocaleString("ko-KR") + "원";
      result.writes.push({ mode, sku, total });
    }
  };
  function clear() {
    if (Date.now() < end - 100)
      return setTimeout(clear, Math.max(0, end - 100 - Date.now()));
    for (const { el } of Object.values(lines)) el.textContent = "";
  }
  clear();
  window.ended = new Promise((resolve) => {
    let prev = 0;
    function tick() {
      const now = Date.now();
      result.frames++;
      for (const [k, line] of Object.entries(lines)) {
        const { el, expected } = line;
        if (now >= end && el.textContent) result.late++;
        const r = el.getBoundingClientRect(),
          css = getComputedStyle(el);
        if (
          !expected ||
          el.textContent !== expected ||
          document.hidden ||
          now >= end ||
          css.display === "none" ||
          css.visibility !== "visible" ||
          Number(css.opacity) !== 1 ||
          r.width <= 0 ||
          r.height <= 0 ||
          r.x < 0 ||
          r.y < 0 ||
          r.bottom > innerHeight ||
          r.right > innerWidth ||
          document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) !==
            el
        ) {
          line.since = null;
          continue;
        }
        if (now - prev > 100 || now < prev) line.since = null;
        line.since ??= now;
        result.first[k] ??= now;
        result.visible[k] = Math.max(result.visible[k], now - line.since);
      }
      prev = now;
      if (now >= end) resolve(result);
      else requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    await page.route("**/*", (r) => r.abort());
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setContent(
      "<!doctype html><meta charset=utf-8><style>body{font:20px system-ui;color:#193e38}div{padding:12px}span{display:inline-block;width:160px}</style><main></main>",
    );
    await page.evaluate(() => document.fonts.ready.then(() => true));
    send({ ready: browser.version() });

    for await (const line of createInterface({ input: process.stdin })) {
      const msg = JSON.parse(line);
      if (msg === null) break;
      if (msg.op === "start") {
        await page.evaluate(start, { modes, end: msg.end });
        send({ ok: true });
      } else if (msg.op === "parse") {
        const result = await page.evaluate((docs) => {
          const out = {};
          for (const [name, markup] of Object.entries(docs)) {
            const doc = new DOMParser().parseFromString(markup, "text/html");
            const table = doc.querySelector("table");
            const meta = JSON.parse(table.caption.textContent);
            const rows = [],
              eligible = [];
            for (const row of table.tBodies[0].rows) {
              const v = Array.from(row.cells, (c) => c.textContent);
              if (v.length !== (name === "plain" ? 5 : 6))
                throw Error("wrong width");
              rows.push([Number(v[0]), v[1], v[2], Number(v[3]), Number(v[4])]);
              if (v[5] === "yes") eligible.push(Number(v[0]));
              else if (name !== "plain" && v[5] !== "no")
                throw Error("missing eligibility");
            }
            out[name] = { ...meta, rows };
            if (name !== "plain") out[name].eligible = eligible;
          }
          return out;
        }, msg.docs);
        send(result);
      } else if (msg.op === "show") {
        await page.evaluate((entries) => window.record(entries), msg.entries);
        send({ ok: true });
      } else if (msg.op === "finish") {
        const result = await page.evaluate(() => window.ended);
        assert.deepEqual(errors, []);
        send(result);
      } else throw Error("unknown operation");
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
