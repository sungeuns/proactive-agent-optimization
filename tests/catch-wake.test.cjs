"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const file = join(__dirname, "..", "docs", "catch-wake.ko.html");
const html = readFileSync(file, "utf8");
const payload = JSON.parse(
  Buffer.from(html.match(/data-kit="([a-zA-Z0-9+/=]+)"/)[1], "base64"),
);
const sha = (data, format = "hex") =>
  createHash("sha256").update(data).digest(format);
test("The local Wake report pins inline content, private guides and experimental totals", () => {
  assert.ok(html.includes("default-src 'none'; connect-src 'none';"));
  assert.doesNotMatch(
    html,
    /\b(innerHTML|Notification|localStorage|sessionStorage|indexedDB|eval|WebSocket|sendBeacon|XMLHttpRequest)\b|\bsrc="|\bfetch\s*\(/,
  );
  const blocks = [...html.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.equal(blocks.length, 2);
  for (const [, tag, body] of blocks)
    assert.ok(html.includes(tag + "-src 'sha256-" + sha(body, "base64") + "'"));
  assert.equal(Object.keys(payload.cases).length, 21);
  assert.equal(
    Object.values(payload.cases).filter((c) => c.eligible).length,
    14,
  );
  for (let i = 0; i < 7; i++) {
    const successes = Object.values(payload.cases).filter((c) => c.runs[i][1]);
    assert.equal(successes.length, payload.stats[i][0]);
    assert.ok(successes.every((c) => c.eligible && c.runs[i][2] >= 3000));
  }
  assert.deepEqual(
    payload.stats.map((r) => r[0]),
    [4, 7, 7, 6, 9, 9, 10],
  );
  for (const [name, [fname, encoded]] of Object.entries(payload.downloads)) {
    const data = Buffer.from(encoded, "base64");
    if (name === "app") {
      assert.equal(sha(data), payload.sha);
      assert.equal(fname, "OfferWatch-Wake.pyz");
      assert.equal(data.length, payload.size);
    } else {
      const path = join(
        __dirname,
        "..",
        "pilot",
        "catch-" +
          { guide: "wake", mcp: "wake-mcp", cart: "finish" }[name] +
          ".ko.md",
      );
      assert.ok(data.equals(readFileSync(path)));
    }
  }
});
test(
  "Offline experiment selector, all receipts, outages, keyboard, downloads and widths",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 40000 },
  async () => {
    const b = await require("playwright").chromium.launch();
    try {
      const page = await b.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        acceptDownloads: true,
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!/^(blob:|file:)/.test(r.url())) errors.push(r.url());
      });
      await page.goto(pathToFileURL(file).href);
      assert.equal(await page.locator("#case option").count(), 21);
      await page.locator('[data-id="short"]').press("Enter");
      assert.equal(await page.inputValue("#case"), "short");
      await page.click('[data-id="stair"]');
      assert.equal(await page.locator("#runs .hit").count(), 4);
      await page.locator(".details summary").click();
      assert.equal(await page.locator("#all tr").count(), 7);
      for (const width of [
        320, 360, 393, 540, 768, 920, 981, 1024, 1220, 1600,
      ]) {
        await page.setViewportSize({ width, height: 900 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      for (const [key, c] of Object.entries(payload.cases)) {
        await page.selectOption("#case", key);
        assert.equal(
          await page.locator("#runs .hit").count(),
          c.runs.filter((r) => r[1]).length,
        );
        assert.equal(
          await page.locator("#runs .miss").count(),
          c.eligible ? c.runs.filter((r) => !r[1]).length : 0,
        );
        assert.equal(await page.locator("#labels circle").count(), 3);
        const text = await page.textContent("#chartTitle");
        for (const n of c.prices)
          assert.ok(text.includes(n.toLocaleString("ko-KR")));
      }
      for (const [cap, t] of Object.entries(payload.history)) {
        await page.selectOption("#budget", cap);
        for (const [k, rows] of Object.entries(t.cases)) {
          await page.selectOption("#fault", k);
          const last = await page
            .locator("#attempts tr:last-child td")
            .allTextContents();
          assert.deepEqual(
            last.slice(1),
            [rows[3][1], rows[3][0]].map((n) => n.toLocaleString("ko-KR")),
          );
        }
      }
      assert.match(await page.innerText("#saving"), /92.6%/);
      for (const [key, [name, raw]] of Object.entries(payload.downloads)) {
        const pending = page.waitForEvent("download");
        await page.click("#" + key);
        const dl = await pending;
        assert.equal(dl.suggestedFilename(), name);
        assert.ok(
          readFileSync(await dl.path()).equals(Buffer.from(raw, "base64")),
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await b.close();
    }
  },
);
