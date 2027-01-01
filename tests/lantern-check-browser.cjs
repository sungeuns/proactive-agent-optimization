"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const modes = ["prior", "update", "expanded", "warm", "reset", "cold"];
const events = [
  "steady",
  "same",
  "release",
  "lapse",
  "converted",
  "increment",
  "decrement",
  "hold",
  "corrected",
  "spent",
  "exclude",
  "price",
  "other",
  "cancel",
  "late",
];
const signalNames = {
  update: "쿠폰 변경",
  up: "사용 증가",
  down: "사용 감소",
  meta: "쿠폰 상세 정보 변경",
};

function expected(group) {
  return modes.map((mode) => {
    let reads = 0,
      hits = 0,
      wrong = 0;
    for (const trial of group) {
      if (trial.reads.includes(mode)) reads++;
      if (trial.shown.includes(mode)) {
        if (trial.eligible) hits++;
        else wrong++;
      }
    }
    return [mode, reads, hits, wrong].map(String);
  });
}

async function verify(page, group, all) {
  const values = await page.evaluate(() => ({
    scope: document.querySelector("#check [aria-pressed=true]").id,
    caption: document.querySelector("#check-count").textContent,
    rows: [...document.querySelectorAll("#check-scores tr")].map((row) => [
      row.dataset.check,
      ...[...row.querySelectorAll("td")].map((cell) => cell.textContent),
    ]),
    bounded:
      document.documentElement.scrollWidth <= innerWidth &&
      [...document.querySelectorAll("#check *")].every(
        (e) => e.clientWidth === 0 || e.scrollWidth <= e.clientWidth + 1,
      ),
  }));
  assert.equal(values.scope, all ? "check-all" : "check-part");
  assert.ok(
    values.caption.endsWith(
      group.length +
        "건 중 조기 표시 기회 " +
        group.filter((t) => t.eligible).length +
        "건",
    ),
  );
  assert.deepEqual(values.rows, expected(group));
  assert.ok(values.bounded, values.caption);
}

async function main() {
  const url = pathToFileURL(
    path.resolve(__dirname, "../docs/refresh.ko.html"),
  ).href;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => {
      if (request.url() !== url) errors.push(request.url().slice(0, 80));
    });
    page.setDefaultTimeout(5000);
    await page.goto(url);
    const { trials } = JSON.parse(
      await page.locator("#data").textContent(),
    ).check;
    assert.equal(trials.length, events.length * 2);
    assert.deepEqual(
      await page
        .locator("#check-event option")
        .evaluateAll((nodes) => nodes.map((n) => n.value).sort()),
      [...events].sort(),
    );
    assert.equal(await page.inputValue("#check-event"), "increment");
    for (const width of [320, 850, 851, 1366]) {
      await page.setViewportSize({ width, height: 1100 });
      for (const event of events) {
        await page.selectOption("#check-event", event);
        const part = trials.filter((t) => t.event === event);
        assert.deepEqual(part.map((t) => t.shop).sort(), [1, 2]);
        for (const trial of part) {
          const hooks =
            trial.hooks.map((key) => signalNames[key]).join(", ") || "없음";
          assert.equal(
            await page.innerText(
              '#check-hooks [data-shop="' + trial.shop + '"]',
            ),
            "매장 " + trial.shop + " · " + hooks,
          );
          if (event === "cancel") {
            assert.deepEqual(trial.reads, []);
            assert.deepEqual(trial.shown, []);
          }
        }
        assert.equal(
          await page.innerText("#check-status"),
          "조기 표시 가능 · " + part.filter((t) => t.eligible).length + "/2건",
        );
        await verify(page, part, false);
        await page.locator("#check-all").press("Enter");
        await verify(page, trials, true);
      }
      await page.locator("#check-part").press("Space");
      await verify(
        page,
        trials.filter((t) => t.event === "late"),
        false,
      );
      const focus = JSON.parse(await page.locator("#data").textContent()).focus;
      assert.equal(focus.length, 18);
      for (const x of focus) {
        await page.selectOption("#focus-event", x.event);
        const rows = await page
          .locator("#focus-outcomes tr")
          .evaluateAll((group) =>
            group.map((tr) => [
              tr.dataset.focus,
              ...Array.from(tr.querySelectorAll("td"), (td) => td.textContent),
            ]),
          );
        assert.equal(rows.length, 7);
        for (const [mode, read, shown, result] of rows) {
          assert.equal(read, x.reads.includes(mode) ? "1회" : "없음");
          assert.equal(shown, x.shown.includes(mode) ? "표시" : "없음");
          assert.equal(
            result,
            x.eligible
              ? shown === "표시"
                ? "성공"
                : "놓침"
              : shown === "표시"
                ? "오표시"
                : "보류",
          );
        }
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      await page.selectOption("#focus-event", "other");
      assert.equal(
        await page.locator('[data-focus="focus"] td').last().innerText(),
        "성공",
      );
      assert.equal(
        await page.locator('[data-focus="always"] td').last().innerText(),
        "놓침",
      );
      if (process.env.LANTERN_SHOTS) {
        await page.locator("#focus").screenshot({
          path: path.join(process.env.LANTERN_SHOTS, "focus-" + width + ".png"),
        });
        await page.selectOption("#check-event", "increment");
        await page.locator("#check").screenshot({
          path: path.join(process.env.LANTERN_SHOTS, "check-" + width + ".png"),
        });
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      "Coupon recheck replay passed 4 widths × 15 conditions × 6 policies, both scopes + 18 × 7 focused trials offline",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
