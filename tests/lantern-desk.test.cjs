"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { compare } = require("../docs/lantern-desk.js");
const file = (ext) => path.join(__dirname, "../docs/lantern-desk." + ext);

// Checkout-only total, recalculated total, eligible amounts for each policy,
// quantities in the resulting cart, and visible outcomes.
const examples = [
  [
    "base",
    297700,
    297700,
    null,
    297700,
    3,
    "배송비 재확인 필요",
    "조회 당시 예산 이내",
  ],
  [
    "limit",
    297700,
    302700,
    null,
    null,
    3,
    "참고 · 이전 합계",
    "보류 · 예산 초과",
  ],
  [
    "one",
    198500,
    198500,
    null,
    null,
    2,
    "참고 · 수량 부족",
    "보류 · 수량 부족",
  ],
  [
    "none",
    297700,
    297700,
    null,
    null,
    null,
    "보류 · 품절 오류",
    "보류 · 품절 오류",
  ],
  [
    "rise",
    297700,
    297702,
    null,
    null,
    3,
    "참고 · 이전 합계",
    "보류 · 예산 초과",
  ],
  [
    "fall",
    297700,
    297698,
    null,
    297698,
    3,
    "참고 · 이전 합계",
    "조회 당시 2원 하락",
  ],
  [
    "race",
    297700,
    297700,
    null,
    null,
    3,
    "참고 · 이전 합계",
    "조회 당시 예산 이내",
  ],
];

test("matching totals do not prove shipping was calculated or a later discount remained available", () => {
  const same = compare("base", false, false);
  const changed = compare("race", false, false);
  assert.equal(same.direct.alert, null);
  assert.equal(same.direct.state, "unknown");
  assert.equal(same.verified.price, changed.verified.price);
  assert.equal(changed.direct.price, changed.verified.price);
  assert.equal(changed.verified.alert, null);
  assert.match(changed.reason, /두 숫자만으로는 변화를 알 수 없습니다/);
  assert.match(same.reason, /배송비가 비어 있으면 합계가 같아도 재확인/);
  assert.deepEqual(changed.fresh, { shipping: 0, price: 302700 });
  assert.deepEqual(same.fresh, { shipping: 0, price: 297700 });
});

test("the same requested basket has distinct checkout-only and cart-first outcomes", () => {
  for (const [change, shown, total, first, second, units] of examples) {
    const { direct, verified, receipt } = compare(change, false, false);
    assert.deepEqual([direct.price, verified.price], [shown, total], change);
    assert.deepEqual([direct.alert, verified.alert], [first, second], change);
    assert.equal(direct.units, units);
    assert.equal(verified.units, units);
    if (units === null) {
      assert.equal(receipt, null);
      assert.equal(direct.state, "empty");
      assert.equal(verified.state, "empty");
      continue;
    }
    const ids = {
      base: 104200,
      race: 104200,
      limit: 104200,
      one: 104200,
      rise: 104201,
      fall: 104199,
    };
    const lines =
      units === 3 ? [ids[change], ids[change], 104300] : [104200, 104300];
    const gross = lines.reduce((a, b) => a + b);
    assert.deepEqual(receipt, {
      unit: lines[0],
      count: units - 1,
      gross,
      discount: gross - total,
      price: total,
    });
    assert.equal(
      receipt.discount,
      ["limit", "one"].includes(change) ? 10000 : 15000,
    );
    assert.equal(
      verified.alert !== null,
      total <= 297700 && units === 3 && change !== "race",
    );
  }
});

test("scope and withdrawal stop both reads, including after a price drop", () => {
  for (const [change] of examples) {
    for (const [other, revoked] of [
      [true, false],
      [false, true],
      [true, true],
    ]) {
      const result = compare(change, other, revoked);
      assert.equal(result.receipt, null);
      assert.equal(result.fresh, null);
      assert.equal(result.difference, revoked ? "동의 철회" : "세션 불일치");
      for (const bill of [result.direct, result.verified])
        assert.deepEqual(bill, {
          price: null,
          units: null,
          alert: null,
          state: "stopped",
        });
      assert.doesNotMatch(result.reason, /\d/);
    }
  }
});

test("only named examples and explicit boolean gates are valid", () => {
  for (const v of [
    null,
    undefined,
    "__proto__",
    ["one"],
    {},
    0,
    "false",
    "unknown",
  ]) {
    assert.throws(() => compare(v, false, false), RangeError);
    assert.throws(() => compare("base", v, false), RangeError);
    assert.throws(() => compare("base", false, v), RangeError);
  }
});

test("the offline exercise stores nothing and only references local kit assets", () => {
  const html = fs.readFileSync(file("ko.html"), "utf8");
  assert.match(html, /<code>null<\/code>/);
  assert.match(html, /<code>has_calculated_shipping<\/code>/);
  assert.match(html, /<code>false<\/code>/);
  const js = fs.readFileSync(file("js"), "utf8");
  for (const policy of [
    "default-src 'none'",
    "connect-src 'none'",
    "form-action 'none'",
  ])
    assert.ok(html.includes(policy));
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-desk.js", "lantern-pledge.ko.html"],
  );
  assert.doesNotMatch(
    js,
    /\b(fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|outerHTML|DOMParser|insertAdjacentHTML|WebSocket|sendBeacon|eval)\b/,
  );
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const [, id] of js.matchAll(/el\("([^"]+)"\)/g))
    assert.ok(ids.includes(id), id);
  for (const [, id] of html.matchAll(/(?:for|aria-labelledby)="([^"]+)"/g))
    assert.ok(ids.includes(id), id);
});

if (process.env.LANTERN_DESK_BROWSER === "1") {
  test("offline Chromium exercises recalculation, quantity, stale totals, withdrawal and session mismatch", async (t) => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
      hasTouch: true,
    });
    const errors = [],
      received = [];
    const files = ["ko.html", "js"].map((ext) => pathToFileURL(file(ext)).href);
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("request", (req) => received.push(req.url()));
    await page.route("**/*", (route) =>
      files.includes(route.request().url()) ? route.continue() : route.abort(),
    );
    await page.goto(files[0]);
    const text = (id) => page.textContent("#" + id);
    async function fit() {
      const errors = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            "html, main, section, .grid, .comparison, .choices, .bill, .receipt, .row, #mobile, .terms, label",
          ),
        ]
          .filter((el) => el.scrollWidth > el.clientWidth + 1)
          .map((el) => el.tagName + "#" + el.id),
      );
      assert.deepEqual(errors, []);
    }
    const won = (amount) => amount.toLocaleString("ko-KR") + "원";
    assert.equal(
      await page.locator('input[name="change"]:checked').inputValue(),
      "limit",
    );
    assert.equal(await page.getByRole("status").count(), 1);
    assert.equal(await page.getByRole("radio").count(), examples.length);
    assert.equal(await page.getByRole("checkbox").count(), 2);
    assert.equal(
      await page.getByRole("button", { name: "처음으로" }).count(),
      1,
    );
    for (const width of [320, 390, 540, 541, 768, 900, 901, 1200]) {
      await page.setViewportSize({ width, height: 844 });
      assert.equal(await page.isVisible("#mobile"), width <= 900);
      for (const [change, shown, total, , , units, first, second] of examples) {
        await page.tap('input[value="' + change + '"]');
        assert.equal(await text("direct-price"), won(shown));
        assert.equal(await text("verified-price"), won(total));
        assert.equal(await text("direct-status"), first);
        assert.equal(await text("verified-status"), second);
        assert.ok((await text("mobile")).includes(first));
        assert.ok((await text("mobile")).includes(second));
        assert.ok(await text("reason"));
        assert.equal(await page.isVisible("#details"), units !== null);
        assert.equal(await page.isVisible("#unavailable"), units === null);
        assert.equal(await text("total"), units === null ? "" : won(total));
        if (units === null) {
          assert.match(await text("unavailable"), /잔량 0개/);
          assert.equal(await text("fresh"), "");
          assert.match(await text("direct-qty"), /사용 불가/);
          assert.doesNotMatch(await text("mobile"), /\d/);
          for (const id of ["direct-price", "verified-price"])
            assert.equal(
              await page
                .locator("#" + id)
                .evaluate((el) => getComputedStyle(el).textDecorationLine),
              "line-through",
            );
        } else {
          assert.ok((await text("mobile")).includes(won(total)));
          const calculated = change === "race" ? 302700 : total;
          assert.ok((await text("mobile")).includes(won(calculated)));
          assert.equal(await text("fresh"), won(calculated) + " · 배송비 0원");
          assert.match(await text("direct-basis"), /참고용/);
          assert.match(await text("verified-basis"), /조회 시점 · 배송비 0원/);
          assert.equal(
            (await text("receipt-title")).includes("두 개로 줄어든"),
            units === 2,
          );
          assert.equal(
            await text("verified-qty"),
            "총 " + units + "개 / 요청 3개",
          );
          assert.ok((await text("tea51")).endsWith(" × " + (units - 1) + "개"));
        }
        await fit();
      }
      await page.tap("#other");
      assert.equal(await text("difference"), "세션 불일치");
      await page.focus("#revoked");
      await page.keyboard.press("Space");
      assert.equal(await text("difference"), "동의 철회");
      await page.tap("#other");
      assert.equal(await text("difference"), "동의 철회");
      assert.equal(await text("direct-price"), "조회 안 함");
      assert.equal(await text("verified-price"), "조회 안 함");
      assert.ok(await page.isHidden("#details"));
      for (const id of [
        "tea51",
        "gross",
        "discount",
        "total",
        "fresh",
        "direct-basis",
        "verified-basis",
      ])
        assert.equal(await text(id), "");
      assert.doesNotMatch(await text("mobile"), /\d/);
      await fit();
      await page.tap("#reset");
      assert.equal(await text("difference"), "5,000원 초과");
      assert.ok(await page.isChecked('input[value="limit"]'));
      assert.equal(
        await page.locator('input[type="checkbox"]:checked').count(),
        0,
      );
      await page.focus('input[value="limit"]');
      await page.keyboard.press("ArrowLeft");
      assert.equal(await text("difference"), "예산과 일치");
      assert.equal(await text("total"), "297,700원");
      await fit();
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(received, files);
  });
}
