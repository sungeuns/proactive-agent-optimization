"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

async function receipt(page, expected) {
  const actual = await page.evaluate(() => {
    const read = (id) => document.getElementById(id).textContent;
    return {
      quick: read("quick-result"),
      expectedQuick: read("decision") + " · " + read("total"),
      state: document.querySelector("#verdict").dataset.state,
      past: read("past"),
      total: read("total"),
      location: read("location"),
      shipping: read("shipping"),
      applied: read("applied"),
      why: read("why"),
      bounded:
        document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll("body *:not(input,select,option)")].every(
          (node) =>
            !node.clientWidth || node.scrollWidth <= node.clientWidth + 1,
        ),
    };
  });
  assert.ok(actual.bounded, JSON.stringify(actual));
  assert.equal(actual.quick, actual.expectedQuick);
  for (const [key, value] of Object.entries(expected)) {
    if (value instanceof RegExp) assert.match(actual[key], value);
    else assert.equal(actual[key], value, key);
  }
}

async function exercise(page, width) {
  await page.setViewportSize({ width, height: 900 });
  const slider = page.getByRole("slider");
  const number = page.getByRole("spinbutton");
  const coupon = page.getByRole("combobox");
  const consent = page.getByRole("checkbox");
  const reset = page.getByRole("button", { name: "처음으로" });
  await reset.press("Enter");
  assert.equal(await page.locator(".quick").isVisible(), width <= 900);
  await receipt(page, {
    state: "over",
    past: "94,200원",
    total: "109,200원",
    location: "일본",
    shipping: "15,000원",
    why: /9,200원 초과/,
  });
  const summary = page.locator("#results summary");
  await summary.press("Enter");
  assert.match(await page.locator("#results").innerText(), /200개에서 2개/);
  await receipt(page, { state: "over" });
  await summary.press("Enter");
  await reset.focus();
  if (process.env.LANTERN_SHOTS)
    await page.screenshot({
      path: path.join(process.env.LANTERN_SHOTS, "cart-" + width + ".png"),
      fullPage: true,
    });
  await reset.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.value), "JP");
  await page.keyboard.press("ArrowLeft");
  await receipt(page, {
    state: "show",
    past: "94,200원",
    total: "94,200원",
    location: "한국",
    shipping: "무료",
    why: /5,800원 낮/,
  });
  for (const [zone, boundary] of [
    ["한국", 94200],
    ["일본", 109200],
  ]) {
    await page.getByRole("radio", { name: zone }).check();
    for (const mode of ["valid", "restored"]) {
      await coupon.selectOption(mode);
      await number.fill(String(boundary));
      await receipt(page, {
        state: "show",
        why: /정확히 같/,
        past: mode === "valid" ? "94,200원" : "104,200원",
        total: boundary.toLocaleString("ko-KR") + "원",
        applied: "−10,000원",
      });
      assert.equal(await slider.inputValue(), String(boundary));
      await slider.press("ArrowLeft");
      await receipt(page, { state: "over", why: / 1원 초과/ });
      assert.equal(await number.inputValue(), String(boundary - 1));
      await number.press("ArrowUp");
      await receipt(page, { state: "show" });
    }
    await slider.press("End");
    assert.equal(await number.inputValue(), "125000");
    for (const mode of ["held", "refused", "valid", "restored"]) {
      await coupon.selectOption(mode);
      if (mode === "held" || mode === "refused")
        await receipt(page, {
          state: mode,
          total: "할인 불가",
          applied: mode === "held" ? "임시 점유" : "거절",
        });
      else await receipt(page, { state: "show" });
      await consent.press("Space");
      await receipt(page, {
        state: "off",
        total: "조회 안 함",
        applied: "—",
        location: "—",
        shipping: "—",
      });
      await consent.press("Space");
    }
  }
  for (const value of ["", "79999", "125001", "94200.1"]) {
    await number.fill(value);
    assert.equal(await number.getAttribute("aria-invalid"), "true");
    await receipt(page, { state: "invalid", total: "조회 안 함" });
  }
  await slider.press("Home");
  assert.equal(await number.inputValue(), "80000");
  assert.equal(await number.getAttribute("aria-invalid"), "false");
  await receipt(page, { state: "over" });
  await consent.press("Space");
  await reset.press("Space");
  await receipt(page, { state: "over", past: "94,200원", total: "109,200원" });
}

async function main() {
  const url = pathToFileURL(
    path.resolve(__dirname, "../docs/cart.ko.html"),
  ).href;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => {
      if (request.url() !== url) errors.push(request.url().slice(0, 80));
    });
    await page.goto(url);
    for (const width of [320, 491, 591, 901, 1366]) await exercise(page, width);
    assert.deepEqual(errors, []);
    console.log(
      "Offline cart comparison passed across five widths, both destinations, four coupon states, consent, exact thresholds and keyboard controls",
    );
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
