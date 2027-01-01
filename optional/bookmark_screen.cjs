"use strict";

// A single offline tab. Count the longest continuous run per line, not the
// elapsed time since the controller requested a write.
const assert = require("node:assert/strict");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const modes = ["drop", "change", "always"];
const send = (data) => process.stdout.write(JSON.stringify(data) + "\n");

function start({ end, modes }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const initial = (value) => Object.fromEntries(modes.map((m) => [m, value]));
  const report = {
    frames: 0,
    visible: initial(0),
    first: initial(null),
    late: 0,
    writes: [],
  };
  const lines = new Map();
  for (const key of modes) {
    const box = document.createElement("section");
    const el = document.createElement("strong");
    box.append(key, el);
    main.append(box);
    lines.set(key, { el, expected: "", since: null });
  }
  const cutoff = end - 100;
  function clear() {
    const delay = cutoff - Date.now();
    if (delay > 0) return setTimeout(clear, delay);
    for (const { el } of lines.values()) el.textContent = "";
  }
  clear();
  window.showLines = ({ modes, sku, total }) => {
    const text = sku + " · " + total.toLocaleString("ko-KR") + "원";
    for (const mode of modes) {
      const line = lines.get(mode);
      if (Date.now() >= cutoff) break;
      line.expected = line.el.textContent = text;
      report.writes.push({ mode, sku, total });
    }
  };
  function readable({ el, expected }) {
    if (!expected || document.hidden || el.textContent !== expected) return false;
    const r = el.getBoundingClientRect();
    const css = getComputedStyle(el);
    return (
      r.width > 0 && r.height > 0 && r.top >= 0 && r.left >= 0 &&
      r.right <= innerWidth && r.bottom <= innerHeight &&
      css.visibility === "visible" && css.display !== "none" &&
      Number(css.opacity) > 0 &&
      document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === el
    );
  }
  window.finished = new Promise((resolve) => {
    let previous = null;
    function frame() {
      const now = Date.now();
      report.frames++;
      for (const [mode, line] of lines) {
        if (now >= end && line.el.textContent) report.late++;
        if (now >= end || !readable(line)) {
          line.since = null;
          continue;
        }
        if (previous !== null && (now < previous || now - previous > 100))
          line.since = null;
        report.first[mode] ??= now;
        line.since ??= now;
        report.visible[mode] = Math.max(report.visible[mode], now - line.since);
      }
      previous = now;
      if (now >= end) resolve(report);
      else requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  });
}

async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, serviceWorkers: "block" });
    const failures = [];
    page.on("request", () => failures.push("network"));
    page.on("pageerror", () => failures.push("page error"));
    await page.route("**/*", (route) => route.abort());
    await page.setContent(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><style>body{background:#f3f5f0;color:#123830;font:20px system-ui;padding:24px}section{margin:16px;padding:16px;background:white}strong{display:block;min-height:32px;overflow-wrap:anywhere}</style><h1>배송 포함 금액</h1><main></main></html>',
    );
    await page.evaluate(() => document.fonts.ready.then(() => true));
    send({ ready: browser.version() });
    let used = null;
    for await (const line of createInterface({ input: process.stdin })) {
      const msg = JSON.parse(line);
      if (msg === null) break;
      let reply;
      if (msg.op === "start") {
        assert.equal(used, null);
        const delay = msg.end - Date.now();
        assert(Number.isSafeInteger(msg.end) && delay > 0 && delay <= 2147483647);
        used = new Set();
        await page.evaluate(start, { end: msg.end, modes });
        reply = { ready: true };
      } else if (msg.op === "show") {
        const { modes: names, sku, total } = msg;
        assert(used && Array.isArray(names) && names.length <= modes.length);
        assert.match(sku, /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/);
        assert(Number.isSafeInteger(total) && total >= 0);
        for (const mode of names) {
          assert(modes.includes(mode) && !used.has(mode));
          used.add(mode);
        }
        await page.evaluate((entry) => window.showLines(entry), { modes: names, sku, total });
        reply = { ok: true };
      } else {
        assert(used && msg.op === "finish");
        reply = await page.evaluate(() => window.finished);
        used = null;
      }
      assert.deepEqual(failures, []);
      send(reply);
    }
  } finally {
    process.stdin.destroy();
    await browser.close();
  }
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
