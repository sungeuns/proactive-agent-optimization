"use strict";
// Read a synthetic public interval, never a price, personal watch or permission.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const { epoch, pages } = require("../docs/opening.js");

// Runs unchanged in the two merchant tabs. Neither the arm nor the expected
// timestamps are passed to a reader.
function read({ reader, observed }) {
  const match = document.body.innerText.trim().match(/^Q · KRW · (행사 기간|할인 시간) · (\S+) ~ (\S+)$/u);
  let visible = null;
  if (match && (reader === "strong" || match[1] === "행사 기간")) {
    const start = OfferReader.instant(match[2]),
      end = OfferReader.instant(match[3]);
    if (observed < start && start < end) visible = { start, end };
  }
  const blocks = Array.from(document.querySelectorAll('script[type="application/ld+json"]'), (node) =>
    OfferReader.parse(node.textContent),
  );
  if (!blocks.length) return visible;
  const hint = OfferWindow.get(blocks, "Q", "KRW", observed);
  if (visible && (visible.start !== hint?.start || visible.end !== hint?.end)) return null;
  return hint;
}

async function discover({ start, end, observed = start - 60 }) {
  assert([start, end, observed].every((n) => Number.isSafeInteger(n) && n >= 0));
  assert(start < end && end <= 253402268399); // Four-digit years at UTC+09.
  const { a, b, script } = pages({ start: start - epoch, duration: end - start, layout: 1 });
  assert.notEqual(a, b);
  assert.deepEqual(Buffer.from(b.replace(script, "")), Buffer.from(a));
  const modules = ["audit-core", "offer", "window"].map((name) =>
    fs.readFileSync(path.join(__dirname, "..", "docs", name + ".js"), "utf8"),
  );
  const rows = [];
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ offline: true, serviceWorkers: "block" });
    let requests = 0,
      errors = 0,
      text;
    context.on("request", () => requests++);
    context.on("weberror", () => errors++);
    for (const [arm, html] of [
      ["A", a],
      ["B", b],
    ]) {
      const page = await context.newPage();
      page.setDefaultTimeout(5000);
      await page.setContent(html);
      assert(await page.locator("p").isVisible());
      const body = await page.innerText("body");
      if (arm === "A") text = body;
      else assert.equal(body, text);
      assert.equal(await page.locator("script").count(), arm === "A" ? 0 : 1);
      for (const source of modules) await page.evaluate(source);
      const readings = [];
      for (const reader of ["limited", "strong"]) {
        const hint = await page.evaluate(read, { reader, observed });
        readings.push({ arm, reader, start: hint?.start ?? null, end: hint?.end ?? null, sku: "Q" });
      }
      await page.close();
      assert(page.isClosed());
      for (const reading of readings) rows.push({ ...reading, closed: page.isClosed() });
    }
    assert.equal(context.pages().length, 0);
    await context.close();
    assert.equal(requests, 0);
    assert.equal(errors, 0);
  } finally {
    await browser.close();
  }
  assert(!browser.isConnected());
  return rows;
}

Promise.resolve()
  .then(() => discover(JSON.parse(fs.readFileSync(0, "utf8"))))
  .then((rows) => process.stdout.write(JSON.stringify(rows) + "\n"))
  .catch(() => {
    process.stderr.write("Offline merchant discovery failed.\n");
    process.exitCode = 1;
  });
