"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");
const { chromium } = require("playwright");

const scenarios = ["single", "expired", "other"];
const tags = ["strong", "b", "span", "td", "em", "dd"];
const formats = ["plain", "marker", "json"];
const defaults = {
  sku: "BEAM-17",
  code: "ABCD1234",
  end: "2028-07-30 23:59:59 KST",
};
const cases = [];
function checkReader() {
  const code = `
import json
import sys
from datetime import datetime
from tools.lantern_bulletin import parse, candidate, KST
now = int(datetime(2028, 7, 30, 12, 0, 0, tzinfo=KST).timestamp())
for case in json.load(sys.stdin):
    sku = case["sku"]
    raw = parse(case["html"], sku)
    assert raw.source == case["format"]
    assert raw.text == parse(case["plain"], sku).text
    for policy, label in zip(("single", "context", "merchant"), ("single", "context", "chosen")):
        html = case["html"] if policy == "merchant" else case["plain"]
        assert candidate(html, sku, now=now, permitted=False, policy=policy) is None
        pick = candidate(html, sku, now=now, permitted=True, policy=policy)
        expected = case[label]
        if expected in ("보류", "표시 없음"):
            assert pick is None, case
        else:
            assert pick == {"code": expected, "end": raw.end}, case
`;
  const result = spawnSync("python3", ["-B", "-c", code], {
    cwd: path.join(__dirname, ".."),
    input: JSON.stringify(cases),
    encoding: "utf8",
  });
  assert.equal(result.status, 0, result.stderr);
}

async function read(page) {
  const data = await page.evaluate(() => {
    const el = (id) => document.getElementById(id);
    return {
      sku: el("sku").value,
      tag: el("tag").value,
      scenario: el("scenario").value,
      format: document.querySelector('input[name="format"]:checked').value,
      plain: el("notice").innerHTML,
      html: el("snippet").value,
      bytes: el("bytes").textContent,
      single: el("single").textContent,
      context: el("context").textContent,
      chosen: el("chosen").textContent,
      bounded: document.documentElement.scrollWidth <= innerWidth,
      overflow: [
        ...document.querySelectorAll("body *:not(input,select,option)"),
      ]
        .filter(
          (node) => node.clientWidth && node.scrollWidth > node.clientWidth + 1,
        )
        .map((node) => [
          node.tagName,
          node.id,
          node.className,
          node.clientWidth,
          node.scrollWidth,
        ]),
    };
  });
  assert.ok(data.bounded, JSON.stringify(data));
  assert.deepEqual(data.overflow, []);
  return data;
}

async function check(page, fields = defaults, expired = false) {
  const result = await read(page);
  assert.equal(result.sku, fields.sku);
  const { tag, scenario, format, plain, html } = result;
  const { code } = fields;
  assert.ok(
    plain.includes(fields.sku) &&
      plain.includes(code) &&
      plain.includes(fields.end),
  );
  assert.doesNotMatch(plain, /data-ow-/);
  let expected = plain;
  if (format === "json")
    expected +=
      '<script type="application/json" data-ow-offer>' +
      JSON.stringify(fields) +
      "</script>";
  if (format === "marker")
    expected = plain.replace(
      "<" + tag + ">" + code,
      "<" + tag + " data-ow-code>" + code,
    );
  assert.equal(html, expected);
  if (format !== "plain") assert.notEqual(html, plain);
  assert.equal(
    result.bytes,
    "원문 " +
      Buffer.byteLength(plain) +
      "바이트 · 추가 " +
      (Buffer.byteLength(html) - Buffer.byteLength(plain)) +
      "바이트",
  );
  assert.equal(
    result.single,
    !expired && scenario === "single" ? code : "보류",
  );
  assert.equal(
    result.context,
    !expired && scenario !== "other" ? code : "보류",
  );
  assert.equal(
    result.chosen,
    expired ? "보류" : format === "plain" ? "표시 없음" : code,
  );
  cases.push(result);
  return result;
}

async function exercise(page, width) {
  await page.setViewportSize({ width, height: 950 });
  await page.locator("#reset").press("Enter");
  const initial = await check(page);
  assert.equal(initial.scenario, "other");
  assert.equal(initial.format, "marker");
  if (process.env.LANTERN_SHOTS)
    await page.screenshot({
      path: path.join(process.env.LANTERN_SHOTS, "coupon-" + width + ".png"),
      fullPage: true,
    });
  for (const scenario of scenarios) {
    await page.selectOption("#scenario", scenario);
    for (const tag of tags) {
      await page.selectOption("#tag", tag);
      let visible;
      for (const format of formats) {
        await page
          .locator('input[name="format"][value="' + format + '"]')
          .check();
        const result = await check(page);
        if (visible === undefined) visible = result.plain;
        assert.equal(result.plain, visible);
        assert.deepEqual(
          [result.scenario, result.tag, result.format],
          [scenario, tag, format],
        );
      }
    }
  }
  await page.locator('input[value="json"]').press("ArrowLeft");
  assert.equal((await check(page)).format, "marker");
  for (const [field, values] of Object.entries({
    code: ["", "ABCD12345", "abcd1234", "<script>", "ABCD1234 "],
    sku: [
      "sku-000",
      "B-17",
      "BEAM-000000001",
      "<b>AA-20</b>",
      "1C-88",
      "ABCDEFGHIJKLMNOP-9",
    ],
    end: [
      "2028-02-30 00:00:00",
      "2028-07-30 24:00:00",
      "2028-07-30 23:59:60",
      "2028-07-30 23:59",
      "2031-02-29 00:00:00",
    ],
  })) {
    const input = page.locator("#" + field);
    const old = await input.inputValue();
    for (const value of values) {
      await input.fill(value);
      assert.equal(await input.getAttribute("aria-invalid"), "true");
      assert.equal(await page.locator("#copy").isDisabled(), true);
      assert.equal((await read(page)).html, "");
      assert.equal(await page.locator("#chosen").innerText(), "보류");
    }
    await input.fill(old);
    assert.equal(await input.getAttribute("aria-invalid"), "false");
  }
  await page.fill("#code", "MINT5678");
  await page.fill("#sku", "LEAF-28");
  await page.locator('input[value="json"]').check();
  for (const [end, expired] of [
    ["2028-07-30 11:59:59", true],
    ["2028-07-30 12:00:00", true],
    ["2028-07-30 12:00:01", false],
    ["2032-02-29 12:00:00", false],
  ]) {
    await page.fill("#end", end);
    const got = await check(
      page,
      { sku: "LEAF-28", code: "MINT5678", end: end + " KST" },
      expired,
    );
    assert.match(got.plain, /STAR-59/);
    assert.match(got.plain, /LIME6543/);
  }
  await page.locator("#copy").press("Enter");
  assert.equal(
    await page.evaluate(() => window.copied),
    await page.inputValue("#snippet"),
  );
  await page.evaluate(() => {
    window.rejectCopy = true;
  });
  await page.locator("#copy").press("Space");
  assert.deepEqual(
    await page
      .locator("#snippet")
      .evaluate((e) => [
        e === document.activeElement,
        e.selectionStart === 0,
        e.selectionEnd === e.value.length,
      ]),
    [true, true, true],
  );
  await page.evaluate(() => {
    window.rejectCopy = false;
  });
  await page.locator("#reset").press("Space");
  assert.deepEqual(await check(page), initial);
}

async function main() {
  const url = pathToFileURL(
    path.resolve(__dirname, "../docs/coupon.ko.html"),
  ).href;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(5000);
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: {
          async writeText(text) {
            if (window.rejectCopy) throw new Error("copy disabled");
            window.copied = text;
          },
        },
      });
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url().slice(0, 80));
    });
    await page.goto(url);
    assert.deepEqual(
      await page.evaluate(() =>
        [...document.links].map((a) => a.getAttribute("href")),
      ),
      ["cart.ko.html", "cart.ko.html"],
    );
    for (const width of [320, 601, 966, 1366]) await exercise(page, width);
    assert.deepEqual(errors, []);
    checkReader();
    console.log(
      "Coupon bulletin passed " +
        cases.length +
        " offline reader checks, 4 widths, 3 scenarios, 6 tags, 3 formats, input guards, keyboard and clipboard stub",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
