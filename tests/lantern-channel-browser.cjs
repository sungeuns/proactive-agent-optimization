"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");
const { chromium } = require("playwright");

const url = pathToFileURL(
  path.resolve(__dirname, "../docs/coupon.ko.html"),
).href;
const base =
  "/wp-json/wc/store/v1/products?per_page=100&orderby=id&order=asc&_fields=id,sku,permalink,type,short_description,is_password_protected";
const dates = ["2028-07-30T06:00:00Z", "2028-07-30T05:59:59Z"];

async function check(page, saved, overlap) {
  const found = saved === 2200 || overlap === 1;
  const panel = page.locator("#channel");
  assert.equal(
    await panel.locator(".poll-result").getAttribute("data-found"),
    String(found),
  );
  assert.match(
    await panel.locator("#poll-verdict").innerText(),
    found ? /들어왔/ : /놓쳤/,
  );
  const reason = await panel.locator("#poll-why").innerText();
  assert.ok(
    reason.includes(saved === 2200 ? "15:00:02입니다" : "15:00:00입니다"),
  );
  assert.ok(reason.includes(overlap ? "14:59:59보다" : "15:00:00보다"));
  const request = await panel.locator("#poll-path").innerText();
  assert.equal(
    request,
    base + "&after=" + dates[overlap] + "&date_column=modified",
  );
  assert.doesNotMatch(request, /BEAM|ABCD|include=/);
  assert.deepEqual(
    await page.evaluate(() =>
      [...document.querySelectorAll("#channel, #channel *")]
        .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
        .map((n) => n.id || n.tagName),
    ),
    [],
  );
}

async function main() {
  const host = spawnSync(
    "python3",
    [
      "-B",
      "-c",
      "from tools.lantern_channel import path; print('/wp-json'+path(" +
        Date.parse("2028-07-30T15:00:00.200+09:00") +
        "))",
    ],
    { cwd: path.resolve(__dirname, ".."), encoding: "utf8" },
  );
  assert.equal(host.status, 0, host.stderr);
  assert.equal(
    host.stdout.trim(),
    base + "&after=" + dates[1] + "&date_column=modified",
  );
  const browser = await chromium.launch();
  try {
    for (const timezoneId of ["Asia/Seoul", "America/New_York"]) {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        timezoneId,
      });
      page.setDefaultTimeout(5000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url().slice(0, 80));
      });
      await page.goto(url);
      await page.locator("#channel summary").press("Enter");
      const original = await page.inputValue("#snippet");
      for (const width of [320, 601, 966, 1366]) {
        await page.setViewportSize({ width, height: 920 });
        await check(page, 800, 0);
        await page.locator('input[name="overlap"]:checked').press("ArrowRight");
        await check(page, 800, 1);
        await page.locator('input[name="saved"][value="2200"]').check();
        await check(page, 2200, 1);
        await page.locator('input[name="overlap"]:checked').press("ArrowLeft");
        await check(page, 2200, 0);
        await page.locator('input[name="saved"][value="800"]').check();
        assert.equal(await page.inputValue("#snippet"), original);
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "Channel passed 32 offline checks for 2 client time zones, 4 widths, 2 save times and 2 overlaps; query matches the Python host.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
