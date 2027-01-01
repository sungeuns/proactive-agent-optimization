"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { compare } = require("../docs/lantern-porch.js");
const file = (suffix) =>
  path.join(__dirname, "../docs/lantern-porch." + suffix);
// Independent expectations for the API and the first browser amount. The
// original destination is never implied by seeing the same price in a copy.
const observed = [
  [
    "stable",
    297700,
    297700,
    3,
    "within",
    "address",
    "예산 이내",
    "배송지 재확인",
  ],
  ["cap", 297700, 302700, 3, "over", "address", "예산 초과", "배송지 재확인"],
  ["one", 198500, 198500, 2, "short", "short", "수량 변경", "수량 변경"],
  ["none", 297700, 297700, null, "empty", "empty", "품절 오류", "품절 오류"],
  [
    "address",
    297700,
    297700,
    3,
    "within",
    "address",
    "예산 이내",
    "배송지 재확인",
  ],
  ["withdrawn", null, null, null, null, null, "동의 철회", "동의 철회"],
];
test("same guest and guest copy show the same amounts but differ in shipping evidence", () => {
  for (const [kind, api, total, quantity, left, right] of observed.slice(
    0,
    -1,
  )) {
    const row = compare(kind);
    assert.equal(row.alert, 297700);
    assert.equal(row.api, api);
    assert.deepEqual(row.same, {
      total,
      quantity,
      state: left,
      original: true,
    });
    assert.deepEqual(row.copy, {
      total,
      quantity,
      state: right,
      original: false,
    });
    assert.notEqual(row.copy.state, "within");
    assert.ok(row.reason && row.note);
  }
});
test("only the normal three-item offer fits after checking the original cart", () => {
  for (const [kind, , amount, quantity] of observed) {
    const result = compare(kind);
    if (!quantity) {
      assert.equal(result.details, null);
      continue;
    }
    const lines = quantity === 3 ? [104200, 104200, 104300] : [104200, 104300];
    const gross = lines.reduce((a, b) => a + b);
    const discounted = kind === "cap" ? 2 : quantity;
    assert.deepEqual(result.details, {
      a: quantity - 1,
      gross,
      count: discounted,
      discount: discounted * 5000,
      total: gross - discounted * 5000,
    });
    assert.equal(amount, result.details.total);
    assert.equal(
      result.same.state === "within",
      amount <= 297700 && quantity === 3,
    );
  }
  assert.notEqual(compare("none").same.state, "within");
  assert.deepEqual(compare("address").details, compare("stable").details);
});
test("withdrawal stops both opens and the API check while retaining the earlier alert", () => {
  const after = compare("withdrawn");
  for (const key of ["same", "copy", "details", "api"])
    assert.equal(after[key], null);
  assert.equal(after.alert, 297700);
  assert.doesNotMatch(after.reason, /\d/);
});
test("only named preset conditions work and no result can alter the next", () => {
  for (const value of [
    "",
    null,
    undefined,
    "__proto__",
    1,
    ["stable"],
    {},
    true,
  ])
    assert.throws(() => compare(value), RangeError);
  const row = compare("cap");
  row.same.total = 1;
  assert.equal(row.copy.total, 302700);
  assert.equal(compare("cap").same.total, 302700);
});
test("an educational offline page with no ingestion, storage or submission", () => {
  const html = fs.readFileSync(file("ko.html"), "utf8");
  const js = fs.readFileSync(file("js"), "utf8");
  assert.match(html, /교육용 모형/);
  for (const rule of [
    "default-src 'none'",
    "connect-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
  ])
    assert.ok(html.includes(rule));
  assert.deepEqual(
    [...html.matchAll(/(?:href|src)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-porch.js", "lantern-desk.ko.html"],
  );
  assert.doesNotMatch(
    js,
    /\b(fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|outerHTML|DOMParser|insertAdjacentHTML|WebSocket|sendBeacon|eval)\b/,
  );
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const [, id] of js.matchAll(/by\("([^"]+)"\)/g))
    assert.ok(ids.includes(id), id);
  for (const [, id] of html.matchAll(/aria-labelledby="([^"]+)"/g))
    assert.ok(ids.includes(id), id);
});
if (process.env.LANTERN_PORCH_BROWSER === "1") {
  test("offline Chromium compares both cart paths by touch, keyboard, and changing widths", async (t) => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      offline: true,
      locale: "ko-KR",
      hasTouch: true,
      serviceWorkers: "block",
    });
    const permitted = ["ko.html", "js"].map(
      (ext) => pathToFileURL(file(ext)).href,
    );
    const errors = [],
      requests = [];
    page.on("request", (req) => requests.push(req.url()));
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    await page.route("**/*", (r) =>
      permitted.includes(r.request().url()) ? r.continue() : r.abort(),
    );
    await page.goto(permitted[0]);
    const text = (selector) => page.textContent(selector);
    const money = (n) =>
      n === null ? "조회 안 함" : n.toLocaleString("ko-KR") + "원";
    const fit = async () =>
      assert.deepEqual(
        await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "html, main, fieldset, .set, .choices, .trace, label, button, details, article, .row",
            ),
          ]
            .filter((el) => el.clientWidth + 1 < el.scrollWidth)
            .map((el) => el.tagName + "#" + el.id),
        ),
        [],
      );
    const pick = (kind) => 'input[value="' + kind + '"]';
    assert.equal(await page.getByRole("article").count(), 2);
    assert.equal(await page.getByRole("status").count(), 1);
    assert.equal(await page.getByRole("radio").count(), observed.length);
    assert.equal(
      await page.getByRole("button", { name: "처음으로" }).count(),
      1,
    );
    assert.equal(
      await page
        .getByRole("group", { name: "알림을 받은 뒤의 상황을 선택하세요" })
        .count(),
      1,
    );
    assert.ok(await page.isChecked(pick("cap")));
    for (const width of [320, 390, 435, 436, 650, 651, 920, 921, 1200]) {
      await page.setViewportSize({ width, height: 844 });
      await page.tap("#reset");
      for (const [kind, api, total, q, , , left, right] of observed) {
        await page.tap(pick(kind));
        assert.ok(await page.isChecked(pick(kind)));
        assert.equal(await text("#alert"), "297,700원");
        assert.equal(await text("#api"), money(api));
        assert.equal(await text("#same .tag"), left);
        assert.equal(await text("#copy .tag"), right);
        for (const id of ["#same", "#copy"]) {
          assert.equal(await text(id + " .amount"), money(total));
          assert.equal(
            await text(id + " .address"),
            kind === "withdrawn"
              ? "확인 안 함"
              : id === "#same"
                ? "원래 우편번호 유지"
                : "원래 우편번호 없음",
          );
          assert.equal(
            await text(id + " .qty"),
            q
              ? q + "개 / 요청 3개"
              : kind === "none"
                ? "품절로 보류"
                : "확인 안 함",
          );
          assert.equal(
            await page
              .locator(id + " .amount")
              .evaluate((el) => getComputedStyle(el).textDecorationLine),
            kind === "none" ? "line-through" : "none",
          );
        }
        const [a, b] = await Promise.all(
          ["#same", "#copy"].map((key) => page.locator(key).boundingBox()),
        );
        assert.equal(a.y, b.y);
        assert.ok(a.x + a.width <= b.x);
        assert.ok((await text("#status")).includes(right));
        assert.equal(await page.isVisible("summary"), Boolean(q));
        assert.equal(await page.isVisible("#sum"), false);
        if (q) {
          await page.tap("summary");
          assert.equal(await page.isVisible("#sum"), true);
          assert.equal(await text("#sum"), money(total));
          assert.ok((await text("#tea51")).startsWith(q - 1 + "개"));
        } else {
          for (const id of ["sum", "gross", "discount", "tea51", "tea52"])
            assert.equal(await text("#" + id), "");
          if (kind === "withdrawn")
            assert.doesNotMatch(await text(".set"), /\d/);
        }
        await fit();
      }
      await page.tap("#reset");
      assert.ok(await page.isChecked(pick("cap")));
      await page.focus(pick("cap"));
      await page.keyboard.press("ArrowLeft");
      assert.ok(await page.isChecked(pick("stable")));
      assert.equal(await text("#same .tag"), "예산 이내");
      await page.focus("summary");
      await page.keyboard.press("Enter");
      assert.ok(await page.isVisible("#sum"));
    }
    assert.deepEqual(requests, permitted);
    assert.deepEqual(errors, []);
  });
}
