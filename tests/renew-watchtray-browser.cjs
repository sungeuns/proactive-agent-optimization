"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const src = path.resolve(__dirname, "../docs/renew-watchtray.ko.html");
const html = fs.readFileSync(src, "utf8");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(html, /<(?:script|link|img)[^>]*\s(?:href|src)=/);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const context = { window: {} };
vm.runInNewContext(model, context);
const { next, example, clean, labels } = context.window.watchTrayModel;
const card = {
  status: "card",
  amount: 279400,
  entry: 2,
  rev: 3,
  until: 2000,
  alert: true,
};
assert.equal(JSON.stringify(clean(card, 1999)), JSON.stringify(card));
assert.equal(clean(card, 2000).status, "expired");
for (const status of Object.keys(labels)) {
  const result = clean({ ...card, status }, 1);
  assert.equal(result.status, status);
  assert.deepEqual(Object.keys(result), ["status"]);
}
for (const patch of [
  { status: "other" },
  { amount: 280001 },
  { amount: 0 },
  { rev: 1 },
  { entry: -1 },
  { alert: 1 },
  { until: NaN },
]) {
  assert.equal(clean({ ...card, ...patch }, 1000).status, "hold");
}
let s = example();
for (const [action, entry, rev, amount] of [
  ["drop", 2, 2, 279400],
  ["restart", 2, 2, 279400],
  ["lower", 2, 3, 271720],
  ["dismiss", 2, 3, 271720],
  ["restart", 2, 3, 271720],
  ["repeat", 5, 5, 271720],
  ["end", 0, 6, 0],
  ["drop", 7, 7, 279400],
]) {
  s = next(s, action);
  assert.deepEqual([s.entry, s.rev, s.amount], [entry, rev, amount]);
}
const off = next(s, "retire");
for (const action of ["restart", "repeat", "lower", "drop"])
  assert.deepEqual(next(off, action), off);
assert.deepEqual(next(off, "reset"), example());
if (process.argv.includes("--data-only")) {
  console.log("WatchTray local model passed");
  process.exit(0);
}
async function main() {
  const b = await require("playwright").chromium.launch({
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
    args: ["--disable-gpu"],
  });
  try {
    const p = await b.newPage({
      offline: true,
      viewport: { width: 1040, height: 820 },
    });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (req) => {
      errors.push(req.url());
    });
    p.setDefaultTimeout(3000);
    const click = (id) => p.locator("#" + id).click();
    async function expect(status, price = "", banner = false) {
      const result = await p.evaluate(() => {
        const $ = (id) => document.getElementById(id);
        return [
          $("tray").dataset.status,
          $("total").textContent,
          $("total").checkVisibility(),
          $("banner").textContent,
          $("banner").checkVisibility(),
          $("dismiss").checkVisibility(),
          $("retire").checkVisibility(),
          document.documentElement.scrollWidth <= innerWidth,
        ];
      });
      assert.deepEqual(result, [
        status,
        price,
        !!price,
        banner ? "새 할인 알림" : "",
        banner,
        !!price,
        status !== "retired",
        true,
      ]);
    }
    await p.setContent(html);
    for (const width of [320, 375, 730, 768, 1040, 1280]) {
      await p.setViewportSize({ width, height: 820 });
      await click("reset");
      await expect("high");
      await click("drop");
      await expect("card", "279,400원", true);
      await click("restart");
      await expect("card", "279,400원");
      await click("lower");
      await expect("card", "271,720원");
      await click("dismiss");
      await expect("hidden");
      await click("restart");
      await expect("hidden");
      await click("repeat");
      await expect("card", "271,720원", true);
      await click("expire");
      await expect("expired");
      await click("restart");
      await expect("card", "271,720원");
      await click("end");
      await expect("high");
      await click("retire");
      await expect("retired");
      assert.equal(await p.locator("#drop").isDisabled(), true);
    }
    await p.setViewportSize({ width: 1040, height: 820 });
    await p.setContent(html);
    await p.evaluate(() => {
      window.calls = [];
      window.watchTrayAction = (action) => window.calls.push(action);
    });
    assert.equal(await p.locator("#demo").isVisible(), false);
    const paint = (patch = {}, ms = 60000) =>
      p.evaluate(
        ([view, ms]) =>
          window.watchTray.paint({ ...view, until: Date.now() + ms }),
        [{ ...card, ...patch }, ms],
      );
    await paint();
    await expect("card", "279,400원", true);
    const hit = await p.evaluate(() =>
      ["banner", "total", "retire", "dismiss"].map((id) => {
        const el = document.getElementById(id),
          r = el.getBoundingClientRect();
        return (
          el.childElementCount === 0 &&
          r.left >= 0 &&
          r.top >= 0 &&
          r.bottom <= innerHeight &&
          r.right <= innerWidth &&
          document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) ===
            el
        );
      }),
    );
    assert.deepEqual(hit, [true, true, true, true]);
    await click("dismiss");
    await expect("waiting");
    await paint({ status: "hidden" });
    await expect("hidden");
    await paint({ alert: false });
    await expect("card", "279,400원");
    await click("retire");
    await expect("waiting");
    assert.deepEqual(await p.evaluate(() => window.calls), [
      "dismiss",
      "retire",
    ]);
    for (const status of Object.keys(labels)) {
      await paint();
      await p.evaluate((status) => window.watchTray.paint({ status }), status);
      await expect(status);
    }
    await paint({}, -1);
    await expect("expired");
    await paint({}, 100);
    await paint({ entry: 4, rev: 4, amount: 271720, alert: false });
    await p.waitForTimeout(180);
    await expect("card", "271,720원");
    await paint({}, 100);
    await p.waitForFunction(
      () => document.getElementById("tray").dataset.status === "expired",
    );
    await expect("expired");
    await paint({}, 100);
    await paint({ status: "retired" });
    await p.waitForTimeout(180);
    await expect("retired");
    assert.deepEqual(errors, []);
    console.log("WatchTray Chromium passed (320–1280)");
  } finally {
    await b.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
