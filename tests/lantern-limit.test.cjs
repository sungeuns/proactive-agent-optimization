"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const {
  receipt,
  wordingError,
  draft,
  compare,
} = require("../docs/lantern-limit.js");

const local = (file) => path.join(__dirname, "../docs/lantern-limit." + file);
const two = { limit: 2, mode: "default" };
const all = { limit: 0, mode: "default" };
const capped =
  '<p data-ow-limit="2">이번 주문에서 할인은 두 개까지만 적용됩니다.</p>';
const unlimited =
  '<p data-ow-limit="0">이번 주문에서 대상 상품은 수량 제한 없이 모두 할인됩니다.</p>';
const custom = {
  limit: 2,
  mode: "custom",
  text: "주문당 두 개까지만 할인돼요.",
};

test("the three-item basket is exactly on budget only with the unlimited coupon", () => {
  assert.deepEqual(receipt(2), {
    subtotal: 312700,
    units: 2,
    discount: 10000,
    total: 302700,
    over: 5000,
  });
  assert.deepEqual(receipt(0), {
    subtotal: 312700,
    units: 3,
    discount: 15000,
    total: 297700,
    over: 0,
  });
  for (const limit of [undefined, null, false, "0", "2", 1, 3, -2, NaN]) {
    assert.throws(() => receipt(limit), RangeError);
    assert.throws(() => draft({ ...two, limit }), RangeError);
  }
  assert.throws(() => draft({ ...two, mode: "other" }), RangeError);
});

test("generated attributes, visible text and the optional unmarked Korean convention move together", () => {
  for (const [input, tagged, plain] of [
    [two, capped, "<p>할인 적용은 최대 2개</p>"],
    [all, unlimited, "<p>대상 전부 할인</p>"],
  ]) {
    const alt = { ...input, mode: "standard" };
    assert.equal(draft(input).line, tagged);
    assert.equal(draft(alt).line, plain);
    assert.equal(compare(tagged, input), "same");
    assert.equal(compare(plain, alt), "same");
    assert.equal(compare(tagged, alt), "extra");
    assert.equal(compare(plain, input), "missing");
    assert.equal(compare(plain, { ...alt, limit: 2 - input.limit }), "body");
    assert.equal(compare(tagged, { ...input, limit: 2 - input.limit }), "both");
  }
});

test("a saved paragraph is compared to today's source, even when both stale parts agree", () => {
  assert.equal(compare("", two), "empty");
  assert.equal(compare(capped.replace('"2"', '"0"'), two), "attribute");
  assert.equal(compare(capped.replace('"2"', '"0"'), all), "body");
  assert.equal(
    compare(capped.replace(' data-ow-limit="2"', ""), two),
    "missing",
  );
  assert.equal(compare(unlimited, two), "both");
  assert.equal(
    compare(unlimited.replace("대상 상품", "대상  상품"), all),
    "body",
  );
});

test("custom meaning requires explicit human confirmation, even for familiar wording", () => {
  const line = '<p data-ow-limit="2">' + custom.text + "</p>";
  for (const confirmed of [undefined, null, "true", 1, false]) {
    assert.equal(draft({ ...custom, confirmed }).line, "");
    assert.equal(compare(line, { ...custom, confirmed }), "pending");
  }
  const checked = { ...custom, confirmed: true };
  assert.equal(draft(checked).line, line);
  assert.equal(compare(line, checked), "same");
  assert.equal(compare(capped, checked), "body");
  for (const text of ["차", "차".repeat(160), "🍵".repeat(160)]) {
    assert.equal(wordingError(text), "");
    const options = { ...checked, text };
    assert.equal(compare(draft(options).line, options), "same");
  }
});

test("reject disallowed text on both the draft and comparison paths without trimming or truncating", () => {
  for (const text of [
    "",
    " ",
    " 차",
    "차\u00a0",
    "차\u00a0할인",
    "차\ue000할인",
    "차".repeat(161),
    "🍵".repeat(161),
    ...[..."<>&'\"\0\t\n\r\x1f\x7f\x85\x9f\u200b\u2028\u2029\u202e\ud800"].map(
      (c) => "차" + c + "차",
    ),
  ]) {
    assert.ok(wordingError(text));
    assert.equal(draft({ ...custom, text, confirmed: true }).line, "");
    assert.equal(
      compare('<p data-ow-limit="2">' + text + "</p>", two),
      "invalid",
    );
  }
});

test("only a single literal paragraph is accepted, without markup, entities, or extra attributes", () => {
  for (const line of [
    null,
    false,
    2,
    [],
    {},
    capped + "\n",
    capped + capped,
    " " + capped,
    capped + " ",
    "<p></p>",
    "<p>차 &amp; 차</p>",
    "<p>차<br>차</p>",
    "<p hidden>차</p>",
    '<p data-ow-limit="02">차</p>',
    '<p data-ow-limit="1">차</p>',
    '<p data-ow-limit="2" data-ow-limit="2">차</p>',
    "<p data-ow-limit='2'>차</p>",
    '<p data-ow-limit="2" onclick="alert(1)">차</p>',
    "<script>alert(1)</script>",
    "<p><img src=x></p>",
    "차".repeat(100000),
  ])
    assert.equal(compare(line, two), "invalid");
});

test("the lab only links local material and has no storage, networking or HTML sinks", () => {
  const html = fs.readFileSync(local("ko.html"), "utf8");
  const script = fs.readFileSync(local("js"), "utf8");
  assert.match(html, /<details class="note">/);
  assert.match(html, /default-src 'none'/);
  assert.match(html, /connect-src 'none'/);
  assert.match(html, /form-action 'none'/);
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-limit.js", "lantern-blend.ko.html"],
  );
  assert.doesNotMatch(
    script,
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|outerHTML|DOMParser|insertAdjacentHTML|WebSocket|sendBeacon|eval)\b/,
  );
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const [, id] of script.matchAll(/byId\("([^"]+)"\)/g))
    assert.ok(ids.includes(id), id);
});

// Optional. Keep the normal Node verification free of browser dependencies.
if (process.env.LANTERN_LIMIT_BROWSER === "1") {
  test("offline Chromium exercises both limits, changed text, pasted strings and narrow screens", async (t) => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const requests = [],
      errors = [];
    const files = ["ko.html", "js"].map(
      (ext) => pathToFileURL(local(ext)).href,
    );
    page.on("request", (req) => requests.push(req.url()));
    page.on("pageerror", (err) => errors.push(err.message));
    await page.route("**/*", (route) =>
      files.includes(route.request().url()) ? route.continue() : route.abort(),
    );
    await page.goto(files[0]);
    const state = () => page.getAttribute("#result", "data-state");
    const example = async (name, expected) => {
      await page.click('[data-example="' + name + '"]');
      assert.equal(await state(), expected);
    };
    for (const width of [320, 768, 1024, 1400]) {
      await page.setViewportSize({ width, height: 800 });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
        "width " + width,
      );
    }
    assert.equal(await page.inputValue("#line"), capped);
    assert.equal(await page.textContent("#total"), "302,700원");
    await example("current", "same");
    await page.focus("#two");
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.inputValue("#line"), unlimited);
    assert.equal(await page.inputValue("#saved"), capped);
    assert.equal(await page.textContent("#total"), "297,700원");
    assert.equal(await state(), "both");
    await page.click("#select");
    assert.equal(
      await page.$eval("#line", (e) =>
        e.value.slice(e.selectionStart, e.selectionEnd),
      ),
      unlimited,
    );
    for (const [name, expected] of [
      ["previous", "both"],
      ["missing", "missing"],
      ["attribute", "attribute"],
      ["invalid", "invalid"],
    ]) {
      await example(name, expected);
    }
    await page.check("#standard");
    assert.equal(await page.inputValue("#line"), "<p>대상 전부 할인</p>");
    assert.ok(await page.isHidden("#marked-examples"));
    await example("current", "same");
    await page.setViewportSize({ width: 320, height: 800 });
    await page.check("#free");
    assert.ok(await page.isDisabled("#confirm"));
    const attack =
      '<img src="x" onerror="window.injected=true"><script>window.injected=true</script>';
    await page.fill("#custom", attack);
    await page.fill("#saved", attack);
    assert.ok(await page.isDisabled("#confirm"));
    assert.equal(await state(), "invalid");
    assert.equal(await page.locator("img,script:not([src])").count(), 0);
    assert.equal(await page.evaluate(() => window.injected), undefined);
    await page.check("#two");
    await page.fill("#custom", custom.text);
    await page.check("#confirm");
    await example("current", "same");
    await page.fill("#custom", custom.text + "!");
    assert.equal(await state(), "pending");
    assert.equal(await page.inputValue("#line"), "");
    assert.ok(!(await page.isChecked("#confirm")));
    await page.check("#confirm");
    assert.equal(await state(), "body");
    await page.check("#all");
    assert.ok(!(await page.isChecked("#confirm")));
    assert.ok(await page.isDisabled("#select"));
    await page.fill("#custom", "차".repeat(160));
    await page.check("#confirm");
    await example("current", "same");
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    await page.check("#default");
    await page.check("#free");
    assert.ok(!(await page.isChecked("#confirm")));
    await page.click("#reset");
    assert.equal(await page.inputValue("#line"), capped);
    assert.equal(await page.inputValue("#custom"), "");
    assert.equal(await state(), "empty");
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, files);
  });
}
