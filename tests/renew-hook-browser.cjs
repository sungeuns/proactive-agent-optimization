"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-hook.ko.html");
const html = fs.readFileSync(file, "utf8");
const raw = fs.readFileSync(
  path.resolve(__dirname, "../results/measured/catch-renew-hook.json"),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "de35e4857dcbf97e7b8dba6fab7f74fcdd3d2d524ace051f9fea5f154277e2f9",
);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link|img)\s|<script[^>]*\ssrc=|\bfetch\(|localStorage|serviceWorker|Notification/i,
);
const records = JSON.parse(
  html.match(/<script id="records"[^>]*>([^]*?)<\/script>/)[1],
);
const data = JSON.parse(raw).followup;
let count = 0;
for (const [k, stores] of Object.entries(data)) {
  for (const [q, { summary: s, steps }] of Object.entries(stores)) {
    const all = steps.flatMap((t) => t.packets);
    const a = all.filter((p) => p[0] === "native"),
      b = all.filter((p) => p[0] === "proof");
    const bytes = (ps) => ps.reduce((n, p) => n + p[2], 0);
    assert.deepEqual(records[k][q], [
      a.length,
      a.filter((p) => !p[8]).length,
      bytes(a),
      bytes(b),
      a.filter((p) => p[13][0] > 0).length,
      ...["native", "metadata", "proof"].map((x) =>
        s[x].rounds.map((r) => r.hit),
      ),
    ]);
    count += 1;
  }
}
assert.equal(count, 4);
console.log("PASS 4 paired webhook scenarios");
async function run() {
  if (process.argv.includes("--data-only")) return;
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch (err) {
    if (err.code !== "MODULE_NOT_FOUND") throw err;
    chromium = require("playwright-core").chromium;
  }
  const browser = await chromium.launch({
    executablePath: process.env.OW_CHROMIUM || undefined,
  });
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" }),
      url = pathToFileURL(file).href;
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    page.setDefaultTimeout(5000);
    assert.equal(
      await page.evaluate(() => document.querySelectorAll("select").length),
      2,
      await page.title(),
    );
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 915 });
      for (const k of ["options", "metadata"]) {
        await page.locator("#history").selectOption(k);
        for (const q of ["drained", "batched"]) {
          await page.locator("#queue").selectOption(q);
          const [n, m, base, plus, seen, ...scores] = records[k][q];
          const get = (id) => page.locator("#" + id).textContent();
          assert.equal(await get("requests"), n + "건");
          assert.equal(await get("normal"), m + "건");
          assert.equal(
            await get("label"),
            q === "drained" || k === "metadata"
              ? "기존 웹훅으로 구별 가능"
              : "추가 이력 필요",
          );
          assert.ok((await get("note")).includes(seen + "건에"));
          for (const bytes of [base, plus, plus - base])
            assert.ok(
              (await get("cost")).includes(
                bytes.toLocaleString("ko-KR") + " B",
              ),
            );
          assert.deepEqual(
            await page.locator(".row strong").allTextContents(),
            scores.map((a) => a[0] + a[1] + " / 10"),
          );
          assert.deepEqual(
            await page.locator(".ticks").evaluateAll((bars) =>
              bars.map((el) =>
                [0, 5].map(
                  (i) =>
                    Array.from(el.children)
                      .slice(i, i + 5)
                      .filter((x) => x.classList.contains("hit")).length,
                ),
              ),
            ),
            scores,
          );
          assert.ok(
            await page.evaluate(() => {
              document.querySelector("details").open = true;
              return (
                document.documentElement.scrollWidth <= innerWidth &&
                Array.from(document.querySelectorAll("select")).every(
                  (s) => s.scrollWidth <= s.clientWidth,
                )
              );
            }),
            width,
          );
        }
      }
    }
    assert.deepEqual(requests, [url]);
    assert.deepEqual(errors, []);
    console.log("PASS Chromium", browser.version(), "4 scenarios × 5 widths");
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
