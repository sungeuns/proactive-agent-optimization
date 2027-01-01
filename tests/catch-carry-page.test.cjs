"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const path = join(__dirname, "..", "docs", "catch-carry.ko.html");
const html = readFileSync(path, "utf8");
const panels = JSON.parse(
  readFileSync(
    join(__dirname, "..", "results", "measured", "catch-bundle.json"),
    "utf8",
  ),
).months;
test("offline catalogue uses the measured four-snapshot panels", () => {
  const inline = html.split("const catalogues = ")[1].split(";")[0];
  assert.deepEqual(
    JSON.parse(inline.replace(/,\s*([\]}])/g, "$1")),
    Object.fromEntries(
      Object.entries(panels).map(([month, groups]) => [
        month,
        Object.entries(groups).map(([n, v]) => [
          Number(n),
          v.fixed,
          v.fixed_bytes,
          v.two,
          v.two_bytes,
          v.two_four,
          v.entries,
        ]),
      ]),
    ),
  );
});
test("tenfold size thresholds use unrounded totals and a competing fixed schedule", () => {
  const limits = { "2024-03": [610, 1681], "2024-09": [599, 1539] };
  for (const [month, groups] of Object.entries(panels)) {
    const large = groups[1000];
    for (const [n, row] of Object.entries(groups)) {
      const margin = large.two_bytes - 10 * row.two_bytes;
      const penalty = 10 * row.two - large.two;
      assert.ok(penalty > 0);
      if (+n <= 10) {
        const limit = limits[month][n === "1" ? 0 : 1];
        assert.ok(margin - penalty * limit >= 0);
        assert.ok(margin - penalty * (limit + 1) < 0);
      } else assert.ok(margin < 0);
      // One fixed option already beats 10x the candidate in both terms,
      // so the cheapest fixed option must too, at every nonnegative fee.
      const other = groups[+n <= 10 ? 10 : 100];
      assert.ok(
        other.fixed_bytes < 10 * row.two_bytes && other.fixed < 10 * row.two,
      );
    }
  }
});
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
    ["catch-seller.js", "catch-reader.js", "catch-carry.js"],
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
  "two inboxes after simulated restart, take and receipt replay",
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
      const status = async (a, b) =>
        assert.deepEqual(
          await page.locator("article strong").allTextContents(),
          [a, b],
        );
      const lastRow = async (a, b) =>
        assert.deepEqual(
          (
            await page.locator("#events tr:last-child td").allTextContents()
          ).slice(-2),
          [a, b],
        );
      const choose = (mode) => page.selectOption("#scenario", mode);
      const action = () => page.click("#next");
      const body = () => page.textContent("#body");
      const none = "후보 없음",
        held = "98,000원",
        ended = "동의 철회";
      await status(none, held);
      const original = await body();
      assert.deepEqual(JSON.parse(original), [
        "OfferWatch-Run-1",
        "Store",
        [33600, 34800],
        [["BOOK", [99000, 98000]]],
      ]);
      assert.deepEqual(
        await page.locator("#events tr:nth-child(2) td").allTextContents(),
        ["99,000원", "대기 99,000원", "대기 99,000원"],
      );
      await lastRow("없음", "대기 98,000원");
      await page.focus("#next");
      await page.keyboard.press("Enter");
      await lastRow("없음", "처리 98,000원");
      await page.keyboard.press("Space");
      await status(none, none);
      await lastRow("없음", "없음");
      await action();
      await status(none, held);
      await choose("missing");
      await status(none, none);
      assert.deepEqual(JSON.parse(await body())[3], [["BOOK", [98000]]]);
      await choose("disjoint");
      await status(none, none);
      assert.deepEqual(JSON.parse(await body())[2], [34800]);
      await choose("high");
      await status(none, none);
      assert.equal(await page.isDisabled("#last"), true);
      assert.equal(await page.inputValue("#last"), "100001");
      await choose("again");
      await status(held, held);
      assert.match(await page.textContent("article.active p"), /09:30/);
      await action();
      await lastRow("처리 98,000원", "처리 98,000원");
      await action();
      await status(none, none);
      await choose("taken");
      await status(none, none);
      assert.equal(await body(), original);
      await choose("withdrawn");
      await status(ended, ended);
      await action();
      await action();
      await status(ended, ended);
      await choose("limit");
      await status(none, held);
      await action();
      await lastRow("없음", "처리 98,000원");
      await choose("late");
      await status(none, held);
      await action();
      await lastRow("없음", "없음");
      await status(none, none);
      assert.match(await page.textContent("#reason"), /3시간/);
      await choose("continued");
      await page.fill("#cap", "98000");
      await status(held, held);
      assert.equal(await body(), original);
      await page.fill("#cap", "120000");
      await status(none, none);
      await page.fill("#first", "125000");
      await status(none, held);
      await page.fill("#last", "120000");
      await status(none, "120,000원");
      await page.fill("#drop", "120001");
      await status("120,000원", "120,000원");
      for (const amount of [
        "-1",
        "0",
        "99,000",
        "001",
        "1e3",
        "1000000000000",
        "<img>",
        "",
      ]) {
        await page.fill("#cap", amount);
        await status("—", "—");
        assert.equal(await body(), "");
        assert.equal(await page.locator("#events tr").count(), 0);
        assert.ok(await page.isDisabled("#next"));
        assert.ok(await page.textContent("#problem"));
      }
      await page.fill("#cap", "999999999999");
      await choose("high");
      assert.ok(await page.isDisabled("#next"));
      await page.click("#reset");
      await status(none, held);
      assert.equal(await body(), original);
      const schedule = () => page.locator("#checks time").allTextContents();
      const mode = (value) => page.selectOption("#spacingMode", value);
      const at = (value) => page.fill("#dropAt", value);
      const list = async (expected) => {
        assert.deepEqual(await schedule(), expected);
        assert.match(
          await page.textContent("#count"),
          new RegExp("확인 " + expected.length + "회"),
        );
      };
      const morning = [
        "09:21",
        "09:40",
        "11:40",
        "13:40",
        "15:40",
        "17:40",
        "19:40",
        "21:40",
        "23:40",
      ];
      await list(morning);
      await page.fill("#cap", "80000");
      await list(morning);
      await status(none, none);
      await mode("three");
      await list(["09:21", "09:25", ...morning.slice(1)]);
      await mode("one");
      await list([
        "09:21",
        "11:21",
        "13:21",
        "15:21",
        "17:21",
        "19:21",
        "21:21",
        "23:21",
      ]);
      await mode("steady");
      await list([
        "11:20",
        "13:20",
        "15:20",
        "17:20",
        "19:20",
        "21:20",
        "23:20",
      ]);
      await at("22:00");
      await list([]);
      await at("21:59");
      await list(["23:59"]);
      await mode("two");
      await at("23:39");
      await list(["23:40", "23:59"]);
      await at("23:40");
      await list(["23:41"]);
      await at("23:59");
      await list([]);
      for (const invalid of [
        "",
        "9:00",
        "24:00",
        "10:60",
        "10:00:00",
        "<img>",
      ]) {
        await at(invalid);
        assert.deepEqual(await schedule(), []);
        assert.equal(
          await page.getAttribute("#dropAt", "aria-invalid"),
          "true",
        );
        assert.match(await page.textContent("#count"), /00:00/);
      }
      await at("00:00");
      await list([
        "00:01",
        "00:20",
        "02:20",
        "04:20",
        "06:20",
        "08:20",
        "10:20",
        "12:20",
        "14:20",
        "16:20",
        "18:20",
        "20:20",
        "22:20",
      ]);
      await status(none, none);
      assert.equal(await body(), original);
      await page.click("#reset");
      await status(none, held);
      assert.equal(await page.inputValue("#dropAt"), "00:00");
      for (const [month, groups] of Object.entries(panels)) {
        await page.selectOption("#sampleMonth", month);
        for (const fee of [
          0, 83, 84, 99, 100, 512, 599, 600, 610, 611, 1024, 1539, 1540, 1681,
          1682, 6246, 6247, 6727, 6728, 65535,
        ]) {
          await page.fill("#overhead", String(fee));
          const rows = Object.values(groups);
          const totals = rows.map((r) => r.two_bytes + fee * r.two);
          const fixed = Math.min(
            ...rows.map((r) => r.fixed_bytes + fee * r.fixed),
          );
          const expected = rows.map((r, i) => [
            (10 ** i).toLocaleString("ko-KR") + "개",
            ...[totals[3], fixed].map((d) => {
              const ratio = (100 * totals[i]) / d;
              return ratio > 10 && ratio < 10.005
                ? ">10%"
                : ratio.toFixed(2) + "%";
            }),
            r.two_four > 0 && r.two_four * 20000 < r.entries
              ? "<0.01%"
              : ((100 * r.two_four) / r.entries).toFixed(2) + "%",
          ]);
          const view = await page.evaluate(() => ({
            rows: [...document.querySelectorAll("#bundleRows tr")].map((tr) =>
              [...tr.cells].map((c) => c.textContent),
            ),
            hits: [...document.querySelectorAll("#bundleRows td.hit")].map(
              (c) => c.parentElement.rowIndex,
            ),
            status: document.getElementById("bundleStatus").textContent,
            basis: document.getElementById("bundleBasis").textContent,
          }));
          assert.deepEqual(view.rows, expected);
          assert.deepEqual(
            view.hits,
            totals.flatMap((v, i) => (v <= totals[3] / 10 ? [i + 1] : [])),
          );
          assert.ok(
            view.status.includes(
              (Math.min(...totals) / 1e9).toFixed(2) + " GB",
            ),
          );
          assert.ok(view.basis.includes((fixed / 1e9).toFixed(2) + " GB"));
        }
      }
      for (const invalid of ["", "-1", "0.1", "1,024", "65536", "1e3", "<q>"]) {
        await page.fill("#overhead", invalid);
        assert.equal(
          await page.getAttribute("#overhead", "aria-invalid"),
          "true",
        );
        assert.equal(await page.textContent("#bundleRows"), "");
        assert.equal(await page.textContent("#bundleBasis"), "");
      }
      await page.fill("#overhead", "65535");
      assert.equal(
        await page.getAttribute("#overhead", "aria-invalid"),
        "false",
      );
      assert.equal(await page.locator("#bundleRows tr").count(), 4);
      await page.click("summary");
      await page.fill("#last", "999999999999");
      for (const width of [320, 375, 440, 640, 850, 900, 1280]) {
        await page.setViewportSize({ width, height: 850 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "page at " + width,
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
