"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const path = join(__dirname, "..", "docs", "catch-pages.ko.html");
const html = readFileSync(path, "utf8");
test("offline comparison binds the exact local scripts and inline hashes", () => {
  assert.match(
    html,
    /default-src 'none'; connect-src 'none'; script-src 'self'/,
  );
  assert.doesNotMatch(
    html,
    /\b(innerHTML|Notification|fetch|localStorage|sessionStorage|indexedDB|eval|WebSocket|sendBeacon|XMLHttpRequest)\b/,
  );
  assert.deepEqual(
    Array.from(html.matchAll(/src="([^"]+)"/g), (m) => m[1]),
    ["catch-reader.js", "catch-carry.js", "catch-pages.js"],
  );
  const blocks = [...html.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.equal(blocks.length, 2);
  for (const [, tag, body] of blocks)
    assert.ok(
      html.includes(
        tag +
          "-src " +
          (tag === "script" ? "'self' " : "") +
          "'sha256-" +
          createHash("sha256").update(body).digest("base64") +
          "'",
      ),
    );
});
test(
  "matching seller byte counts, ordered recovery, gaps, withdrawal and age",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 40000 },
  async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(path).href);

      const status = async (value) =>
        assert.equal(await page.textContent("#result"), value);
      const reason = async (rule) =>
        assert.match(await page.textContent("#reason"), rule);
      const route = async (n) => page.locator("#routes button").nth(n).click();
      const mode = async (value) => page.selectOption("#scenario", value);
      const capture = async () => page.textContent("#bodies");
      const { publish } = require("../docs/catch-pages.js");
      const missing = "누락분 필요",
        ready = "검토 후보 99,000원";
      await status(missing);
      await reason(/09:20/);
      assert.equal(await page.locator(".missing").count(), 2);
      for (const count of [1000, 10, 100]) {
        await page.selectOption("#others", String(count));
        const articles = Object.fromEntries(
          Array.from({ length: count }, (_, i) => [
            "ITEM" + String(i + 1).padStart(4, "0"),
            10001 + i,
          ]),
        );
        const series = "Store",
          rows = [
            [32400, { ...articles, BOOK: 99000 }],
            [33600, { ...articles, BOOK: 120000 }],
            [34800, { ...articles, BOOK: 99000 }],
            [36000, { ...articles, BOOK: 99000, ITEM0001: 10501 }],
          ];
        const full = rows.map((row) => publish({ series, tables: [row] }));
        const changed = [
          full[0],
          ...rows
            .slice(1)
            .map((row, i) => publish({ series, tables: [rows[i], row] })),
        ];
        const bytes = (prices) => Buffer.byteLength(prices.join(""));
        assert.equal(
          await page.textContent("#fullBytes"),
          bytes(full).toLocaleString("ko-KR") + " B",
        );
        assert.equal(
          await page.textContent("#pageBytes"),
          bytes(changed).toLocaleString("ko-KR") + " B",
        );
        assert.equal(await capture(), changed.slice(1).join("\n"));
        assert.ok(
          (await page.textContent("#ratio")).includes(
            ((bytes(changed) * 100) / bytes(full)).toFixed(1) + "%",
          ),
        );
      }
      const original = await capture();
      await route(1);
      await status(missing);
      await reason(/09:40/);
      assert.equal(await page.locator(".missing").count(), 1);
      await page.locator("#routes button").nth(2).focus();
      await page.keyboard.press("Enter");
      await status(ready);
      await reason(/09:20.*10:00.*두 번째는 비어/);
      assert.equal(await page.locator(".missing").count(), 0);
      await page.fill("#cap", "99000");
      await status(ready);
      await page.fill("#cap", "120000");
      await status("새 진입 없음");
      await page.fill("#cap", "98999");
      await status("예산 초과");
      assert.equal(await capture(), original);
      await page.fill("#cap", "100000");
      await page.fill("#low", "97000");
      await status("검토 후보 97,000원");
      await page.fill("#high", "100000");
      await status("새 진입 없음");
      await page.fill("#low", "99000");
      await page.fill("#high", "120000");
      await status(ready);
      await mode("unknown");
      await status("연속 기록 부족");
      assert.match(await capture(), /\["BOOK",null\]/);
      await route(0);
      await status(missing);
      await route(2);
      await status("연속 기록 부족");
      await mode("withdraw");
      await status("동의 철회");
      assert.equal(await capture(), original);
      await route(0);
      await status("동의 철회");
      await route(2);
      await mode("old");
      await status("검토 기한 경과");
      await reason(/3시간/);
      await mode("return");
      await status(ready);
      for (const invalid of [
        "",
        "01",
        "12,000",
        "1e3",
        "-1",
        "1000000000000",
        "<img>",
      ]) {
        await page.fill("#low", invalid);
        await status("비교 대기");
        assert.equal(await capture(), "");
        assert.equal(await page.locator("#track li").count(), 0);
        assert.equal(await page.locator("#routes button:disabled").count(), 3);
        assert.equal(await page.textContent("#pageBytes"), "—");
        assert.equal(await page.locator("#changed").getAttribute("value"), "0");
      }
      await page.fill("#low", "99000");
      await status(ready);
      await page.click("summary");
      await page.fill("#high", "999999999999");
      await page.fill("#low", "999999999999");
      await page.fill("#cap", "999999999999");
      await mode("old");
      for (const width of [320, 375, 440, 640, 850, 900, 1280]) {
        await page.setViewportSize({ width, height: 850 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "page at " + width,
        );
      }
      await page.click("footer a");
      assert.ok(await page.locator("#bundle").isVisible());
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
test(
  "seller file privacy, costs, native compression and stale reads",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 40000 },
  async () => {
    const { chromium } = require("playwright");
    const { publish } = require("../docs/catch-pages.js");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(path).href);
      const upload = (data) =>
        page.setInputFiles("#ledgerFile", {
          name: "SECRET.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(data),
        });
      const done = () => page.locator("#csvResults").waitFor();
      const fail = async (data, match) => {
        await upload(data);
        await page.locator("#csvStatus.error").waitFor();
        assert.match(await page.textContent("#csvStatus"), match);
        assert.ok(await page.isHidden("#csvResults"));
        assert.equal(await page.textContent("#plain"), "");
        assert.equal(await page.textContent("#gzip"), "");
      };
      const costs = async (selector, a, b, fee) => {
        const [base, withHeaders] = await page
          .locator(selector + " p")
          .allTextContents();
        const fmt = (n) => n.toLocaleString("ko-KR");
        assert.equal(
          base,
          "전체 발행 " + fmt(a) + " B · 변경분 방식 " + fmt(b) + " B",
        );
        assert.equal(
          withHeaders,
          "헤더 포함 " + fmt(a + fee) + " B → " + fmt(b + fee) + " B",
        );
        assert.match(
          await page.textContent(selector + " strong"),
          10 * (b + fee) <= a + fee ? /달성$/ : /미달$/,
        );
      };
      const sample = async () => {
        await page.click("#sampleCSV");
        await done();
        assert.match(await page.textContent("#csvStatus"), /24장/);
      };
      await sample();
      await costs("#plain", 457440, 21084, 24576);
      await page.fill("#fee", "1100");
      await costs("#plain", 457440, 21084, 26400);
      await page.fill("#fee", "0");
      await costs("#plain", 457440, 21084, 0);
      for (const fee of ["", "-1", "0123", "65536", "1e3"]) {
        await page.fill("#fee", fee);
        assert.ok(await page.isHidden("#csvResults"));
        assert.equal(await page.textContent("#plain"), "");
        assert.equal(await page.getAttribute("#fee", "aria-invalid"), "true");
      }
      await page.fill("#fee", "65535");
      await costs("#plain", 457440, 21084, 65535 * 24);
      await page.fill("#fee", "50");
      const header = "hour,sku,total\n",
        valid =
          header + "0,SECRET,7896543\n1,,\n3,SECRET,1\n2,SECRET,999999999999\n";
      const boards = [
        { SECRET: 7896543 },
        {},
        { SECRET: 999999999999 },
        { SECRET: 1 },
      ].map((items, h) => [1700000000 + h * 3600, items]);
      const full = boards.map((row) =>
        publish({ series: "Store", tables: [row] }),
      );
      const delta = boards.map((row, i) =>
        i === 0
          ? full[0]
          : publish({ series: "Store", tables: [boards[i - 1], row] }),
      );
      const packed = await page.evaluate(
        async (bodies) =>
          Promise.all(
            bodies.map(async (raw) => {
              const stream = new CompressionStream("gzip");
              const writer = stream.writable.getWriter();
              const result = new Response(stream.readable).arrayBuffer();
              await writer.write(new TextEncoder().encode(raw));
              await writer.close();
              return (await result).byteLength;
            }),
          ),
        full.concat(delta),
      );
      const sum = (values) => values.reduce((a, b) => a + b, 0);
      for (const sep of ["\n", "\r\n", "\r"]) {
        await upload("\ufeff" + valid.replaceAll("\n", sep));
        await done();
        await costs(
          "#plain",
          Buffer.byteLength(full.join("")),
          Buffer.byteLength(delta.join("")),
          200,
        );
        await costs(
          "#gzip",
          sum(packed.slice(0, 4)),
          sum(packed.slice(4)),
          200,
        );
        assert.equal(await page.inputValue("#ledgerFile"), "");
        assert.doesNotMatch(
          await page.locator("body").innerText(),
          /SECRET|7896543/,
        );
      }
      await fail(Buffer.from([0xff]), /UTF-8/);
      await fail("", /8 MiB/);
      await fail(Buffer.alloc(8388609), /8 MiB/);
      await fail("hour,sku,totalx\n0,,", /첫 줄/);
      for (const row of [
        "0,lower,1",
        "0,_CODE,1",
        "168,,",
        "00,,",
        "0,S,0",
        "0,S,01",
        "0,S,1000000000000",
        "0,S,1,2",
        '0,"CODE",1',
        "0," + "A".repeat(51) + ",1",
        "0,S,",
        "0,S, 1",
        "0,,1",
        "0,S,1\n\n",
      ])
        await fail(header + row, /행/);
      for (const row of ["1,,", "0,SECRET,1", "1,S,1", "3,,"])
        await fail(valid + row, /중복/);
      for (const body of [
        "0,,\n1,,\n2,,\n3,,",
        "0,,\n1,S,1\n2,,",
        "0,,\n1,S,1\n2,,\n4,,",
      ])
        await fail(header + body, /연속/);
      const limit = Array.from(
        { length: 2001 },
        (_, i) => "0,A" + i + ",1",
      ).join("\n");
      await fail(header + limit, /2,000/);
      await upload(
        header +
          limit.split("\n").slice(0, 2000).join("\n") +
          "\n" +
          Array.from({ length: 167 }, (_, i) => i + 1 + ",,").join("\n"),
      );
      await done();
      assert.match(await page.textContent("#csvStatus"), /168장/);
      await page.evaluate(() => {
        const original = File.prototype.arrayBuffer;
        File.prototype.arrayBuffer = function () {
          File.prototype.arrayBuffer = original;
          return new Promise(
            (resolve) => (window.release = () => resolve(original.call(this))),
          );
        };
      });
      await upload(valid);
      await sample();
      await page.evaluate(() => window.release());
      await page.waitForTimeout(120);
      await costs("#plain", 457440, 21084, 1200);
      await page.evaluate(() => {
        window.CompressionStream = undefined;
        document.getElementById("sampleCSV").click();
        const input = document.getElementById("fee");
        input.value = "1100";
        input.dispatchEvent(new Event("input"));
      });
      await done();
      await costs("#plain", 457440, 21084, 26400);
      assert.match(await page.textContent("#gzip"), /측정할 수 없/);
      for (const width of [320, 375, 900, 1280]) {
        await page.setViewportSize({ width, height: 820 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "ledger at " + width,
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
