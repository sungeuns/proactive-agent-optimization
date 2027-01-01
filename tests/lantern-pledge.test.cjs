"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { compare } = require("../docs/lantern-pledge.js");
const file = (ext) => path.join(__dirname, "../docs/lantern-pledge." + ext);

test("the displayed offer and what the same cart can still get are independent", () => {
  const change = compare(800, 400, "same", false);
  assert.deepEqual(change.normal, {
    units: 2,
    price: 302700,
    alert: 297700,
    state: "wrong",
    until: 400,
  });
  assert.deepEqual(change.kept, {
    units: 3,
    price: 297700,
    alert: 297700,
    state: "correct",
    until: 5000,
  });
  for (const when of [801, 4999, 5000, 5001, 6000, null]) {
    const result = compare(800, when, "same", false);
    assert.equal(result.normal.state, "correct");
    assert.equal(result.kept.state, "correct");
    assert.equal(result.normal.alert, change.normal.alert);
    assert.equal(result.kept.alert, change.kept.alert);
    assert.equal(result.normal.price, result.kept.price);
  }
  assert.equal(compare(800, 800, "same", false).normal.state, "wrong");
});

test("the minimum display margin and the cart exception expire separately", () => {
  for (const [time, price, state] of [
    [4400, 297700, "correct"],
    [4401, 297700, "short"],
    [4999, 297700, "short"],
    [5000, 302700, "expired"],
    [6000, 302700, "expired"],
  ]) {
    const { kept, normal } = compare(time, 1, "same", false);
    assert.equal(kept.price, price);
    assert.equal(kept.state, state);
    assert.equal(kept.alert, time === 4400 ? 297700 : null);
    assert.equal(normal.price, 302700);
    assert.equal(normal.state, "wrong");
  }
  for (const when of [5001, 6000, null]) {
    const { kept, normal } = compare(5000, when, "same", false);
    assert.equal(kept.price, 297700);
    assert.equal(normal.price, 297700);
    assert.equal(kept.alert, null);
    assert.equal(kept.state, "expired");
    assert.equal(normal.state, "correct");
  }
});

test("independent simulation checks every delay at fixed and moving change points", () => {
  for (let time = 0; time <= 6000; time++) {
    for (const at of [
      1,
      400,
      4400,
      4401,
      4999,
      5000,
      6000,
      null,
      Math.max(1, time - 1),
      Math.max(1, time),
      Math.min(6000, time + 1),
    ]) {
      const { normal, kept } = compare(time, at, "same", false);
      const restored = at !== null && at <= time;
      const fresh = restored ? 302700 : 297700;
      assert.equal(normal.price, fresh);
      assert.equal(normal.alert, 297700);
      assert.equal(normal.state, restored ? "wrong" : "correct");
      assert.equal(kept.price, time < 5000 ? 297700 : fresh);
      assert.equal(kept.alert, time + 600 <= 5000 ? 297700 : null);
      assert.equal(
        kept.state,
        time + 600 <= 5000 ? "correct" : time < 5000 ? "short" : "expired",
      );
    }
  }
});

test("another cart, changed quantities or a change in destination require new checks", () => {
  for (const when of [1, 400, 5000, 6000, null]) {
    for (const time of [0, 900, 4400, 4401, 4999, 5000, 6000]) {
      for (const scope of ["other", "quantity", "shipping"]) {
        const { normal, kept } = compare(time, when, scope, false);
        assert.deepEqual(kept, normal);
        assert.equal(kept.state, "recheck");
        assert.equal(kept.alert, null);
        if (scope === "other")
          assert.equal(
            kept.price,
            when !== null && when <= time ? 302700 : 297700,
          );
        else assert.equal(kept.price, null);
      }
    }
  }
});

test("withdrawal takes precedence even at expiry and after another change", () => {
  const silent = {
    price: null,
    alert: null,
    units: null,
    state: "revoked",
    until: null,
  };
  for (const scope of ["same", "other", "quantity", "shipping"])
    for (const time of [0, 1, 799, 4400, 4401, 5000, 6000]) {
      const result = compare(time, 400, scope, true);
      assert.deepEqual(result.normal, silent);
      assert.deepEqual(result.kept, silent);
    }
});

test("invalid inputs are rejected without coercion", () => {
  for (const v of [
    false,
    undefined,
    -1,
    "1",
    Infinity,
    NaN,
    0.5,
    6001,
    [400],
  ]) {
    assert.throws(() => compare(v, 400, "same", false), RangeError);
    assert.throws(() => compare(0, v, "same", false), RangeError);
  }
  assert.throws(() => compare(0, 0, "same", false), RangeError);
  assert.throws(() => compare(null, 400, "same", false), RangeError);
  for (const scope of ["__proto__", ["same"], undefined, 1, "foo"])
    assert.throws(() => compare(800, 400, scope, false), RangeError);
  for (const revoked of [1, 0, "false", "true", null, undefined])
    assert.throws(() => compare(800, 400, "same", revoked), RangeError);
});

test("the offline exercise stores nothing and only references local kit assets", () => {
  const html = fs.readFileSync(file("ko.html"), "utf8");
  const js = fs.readFileSync(file("js"), "utf8");
  for (const policy of [
    "default-src 'none'",
    "connect-src 'none'",
    "form-action 'none'",
  ])
    assert.ok(html.includes(policy));
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-pledge.js", "lantern-wave.ko.html"],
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

if (process.env.LANTERN_PLEDGE_BROWSER === "1") {
  test("offline Chromium exercises thresholds, scope, withdrawal, reset, keyboard and mobile widths", async (t) => {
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
            "html, main, section, .grid, .comparison, .presets, .bill, .diagram, #axis, .row, #mobile, #marker",
          ),
        ]
          .filter((el) => el.scrollWidth > el.clientWidth + 1)
          .map((el) => el.tagName + "#" + el.id),
      );
      assert.deepEqual(errors, []);
    }
    async function state(normal, kept) {
      assert.equal(await text("normal-status"), normal);
      assert.equal(await text("kept-status"), kept);
      assert.ok((await text("mobile")).includes(normal));
      assert.ok((await text("mobile")).includes(kept));
      assert.ok(await text("reason"));
      await fit();
    }
    for (const width of [320, 390, 768, 900, 901, 1200]) {
      await page.setViewportSize({ width, height: 844 });
      await page.tap("#reset");
      await state("잘못된 알림", "정확한 알림");
      assert.equal(await text("normal-price"), "302,700원");
      assert.equal(await text("kept-price"), "297,700원");
      assert.equal(await text("difference"), "5,000원 차이");
      assert.ok(await page.isVisible("#plot"));
      assert.ok(await page.isHidden("#review"));
      assert.equal(await page.isVisible("#mobile"), width <= 900);
      await page.tap('button[value="4400"]');
      await state("잘못된 알림", "정확한 알림");
      assert.equal(
        await page.getAttribute("#wait", "aria-valuetext"),
        "4,400ms",
      );
      await page.focus("#wait");
      await page.keyboard.press("ArrowRight");
      await state("잘못된 알림", "보류 · 시간 부족");
      assert.equal(
        await page.getAttribute('button[value="4401"]', "aria-pressed"),
        "true",
      );
      await page.tap('button[value="5000"]');
      await state("잘못된 알림", "보류 · 유지 종료");
      assert.equal(await text("kept-price"), "302,700원");
      await page.keyboard.press("Tab");
      await page.focus("#wait");
      await page.keyboard.press("End");
      await state("잘못된 알림", "보류 · 유지 종료");
      await page.keyboard.press("Home");
      await state("정확한 알림", "정확한 알림");
      await page.tap('button[value="800"]');
      await page.focus("#restore");
      await page.keyboard.press("End");
      await state("정확한 알림", "정확한 알림");
      await page.keyboard.press("Home");
      await state("잘못된 알림", "정확한 알림");
      await page.tap("#unchanged");
      assert.ok(await page.isDisabled("#restore"));
      await state("정확한 알림", "정확한 알림");
      await page.tap("#unchanged");
      for (const value of ["other", "quantity", "shipping"]) {
        await page.selectOption("#scope", value);
        await state("재확인 필요", "재확인 필요");
        assert.equal(
          await text("kept-price"),
          value === "other" ? "302,700원" : "—",
        );
        assert.equal(await page.isVisible("#plot"), value === "other");
        assert.equal(await page.isHidden("#review"), value === "other");
        if (value !== "other") {
          assert.equal(await text("consent-check"), "동의함");
          assert.equal(
            await text("cart-check"),
            value === "quantity" ? "담은 수량 변경" : "배송 조건 변경",
          );
          assert.equal(await text("time-check"), "재확인 필요");
        }
      }
      await page.tap("#revoked");
      await state("보류 · 동의 철회", "보류 · 동의 철회");
      await page.selectOption("#scope", "same");
      await state("보류 · 동의 철회", "보류 · 동의 철회");
      assert.ok(await page.isHidden("#plot"));
      assert.ok(await page.isVisible("#review"));
      assert.equal(await text("consent-check"), "철회됨");
      assert.equal(await text("cart-check"), "확인 중단");
      assert.equal(await text("time-check"), "확인 중단");
      await page.tap("#reset");
      await state("잘못된 알림", "정확한 알림");
      assert.equal(await page.inputValue("#scope"), "same");
      assert.equal(await page.inputValue("#restore"), "400");
      assert.equal(await page.inputValue("#wait"), "800");
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(received, files);
  });
}
