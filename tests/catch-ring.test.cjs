"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const path = join(__dirname, "..", "docs", "catch-ring.ko.html");
const html = readFileSync(path, "utf8");
test("offline one-visit lab binds the exact local scripts and inline hashes", () => {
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
    [
      "catch-reader.js",
      "catch-carry.js",
      "catch-pages.js",
      "catch-follow.js",
      "catch-ring.js",
    ],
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
const ring = require("../docs/catch-ring.js");
function exercise(values, options = {}) {
  const csv =
    "hour,sku,total\n" +
    values
      .map((v, i) => i + "," + (v === null ? "PEN,15" : "BOOK," + v) + "\n")
      .join("");
  const input = ring.prepare(csv);
  const settings = {
    fixed: values.length - 1,
    sku: "BOOK",
    cap: 100,
    delay: 0,
    miss: 0,
    withdraw: 0,
    ...options,
  };
  return ring.compare(input, settings);
}
test("one visit is sufficient only while the price stays under the cap", () => {
  const prices = [120, 110, 108, 99, 109, 120];
  const result = exercise(prices);
  assert.deepEqual(result.amounts, prices);
  assert.equal(result.devices.cross.price, 99);
  assert.equal(result.devices.cross.request, 3);
  assert.equal(result.devices.fall.checked, 1);
  assert.equal(result.devices.fixed.checked, 5);
  assert.equal(result.devices.fixed.signals, 0);
  assert.equal(
    result.devices.cross.signals + result.opening,
    result.devices.fixed.bytes,
  );
  for (const d of [
    exercise(prices, { miss: 3 }),
    exercise(prices, { withdraw: 3 }),
    exercise(prices, { delay: 1 }),
    exercise([120, null, 99, 99]),
  ])
    assert.equal(d.devices.cross.price, undefined);
  assert.equal(exercise(prices, { fixed: 3 }).devices.fixed.price, 99);
  assert.equal(
    exercise([120, 110, 100, 90], { miss: 2 }).devices.cross.price,
    90,
  );
  assert.equal(
    exercise([120, 100, 101, 98], { delay: 1 }).devices.cross.result,
    "empty",
  );
  assert.equal(
    exercise([109, 100, 100, 100, 100]).devices.fixed.result,
    "empty",
  );
  assert.equal(exercise([null, 120, 99, 99]).devices.cross.price, 99);
  assert.equal(exercise([90, 80, 99, 90]).devices.cross.result, "wait");
  assert.equal(
    exercise([120, 120, 120, 99], { delay: 1 }).devices.cross.result,
    "late",
  );
  assert.equal(
    exercise(Array(167).fill(110).concat([100])).devices.cross.checked,
    167,
  );
  for (const opts of [
    { cap: -1 },
    { cap: 10 ** 12 },
    { fixed: 9 },
    { sku: "a" },
    { delay: 2 },
    { miss: -1 },
  ])
    assert.throws(() => exercise(prices, opts));
});
test("independent adjacent quote oracle for 1024 paths", () => {
  for (let k = 0; k < 1024; k++) {
    const prices = Array.from(
      { length: 5 },
      (_, i) => [null, 99, 100, 111][(k >> (2 * i)) & 3],
    );
    const first = prices.findIndex(
      (p, i) => i > 0 && p !== null && p <= 100 && prices[i - 1] > 100,
    );
    const r = exercise(prices);
    assert.equal(r.devices.cross.request, first === -1 ? undefined : first);
    assert.equal(r.devices.cross.price, prices[first]);
  }
});
test(
  "local browser short prices, clock shift, withdrawal, custom ledger and recovery",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 50000 },
  async () => {
    const b = await require("playwright").chromium.launch();
    try {
      const p = await b.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
      });
      const errors = [];
      p.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      p.on("pageerror", (err) => errors.push(err.message));
      p.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await p.goto(pathToFileURL(path).href);
      const answer = async (id, want) =>
        assert.equal(await p.textContent("#" + id + " strong"), want);
      await answer("cross", "99,000원 검토");
      await answer("fall", "조건 미충족");
      await p.selectOption("#fixed", "3");
      await answer("scheduled", "99,000원 검토");
      await p.selectOption("#miss", "3");
      await answer("cross", "조회 보류");
      await p.selectOption("#miss", "0");
      await p.selectOption("#delay", "1");
      await answer("cross", "조건 미충족");
      await p.selectOption("#withdraw", "4");
      await answer("cross", "철회 완료");
      await p.selectOption("#example", "missing");
      await answer("cross", "조회 보류");
      await p.selectOption("#example", "stay");
      await answer("cross", "100,000원 검토");
      await p.selectOption("#example", "back");
      await answer("cross", "99,000원 검토");
      await p.focus("#reset");
      await p.keyboard.press("Enter");
      const [out] = await Promise.all([
        p.waitForEvent("download"),
        p.click("#exampleFile"),
      ]);
      await p.setInputFiles("#csv", {
        name: "secret-name.csv",
        mimeType: "text/csv",
        buffer: readFileSync(await out.path()),
      });
      await p.waitForFunction(
        () => document.getElementById("example").value === "own",
      );
      await answer("cross", "99,000원 검토");
      for (const width of [1440, 980, 800, 390, 320]) {
        await p.setViewportSize({ width, height: 810 });
        assert.ok(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      await p.fill("#sku", "GONE");
      assert.ok(await p.isHidden("#result"));
      await p.fill("#sku", "BOOK");
      await answer("cross", "99,000원 검토");
      await p.setInputFiles("#csv", {
        name: "corrupt.csv",
        mimeType: "text/csv",
        buffer: Buffer.from([0xfe]),
      });
      await p.waitForFunction(() =>
        document.querySelector("#error").textContent.includes("숨겼습니다"),
      );
      assert.ok(await p.isHidden("#result"));
      await p.click("#reset");
      await answer("cross", "99,000원 검토");
      assert.deepEqual(errors, []);
    } finally {
      await b.close();
    }
  },
);
