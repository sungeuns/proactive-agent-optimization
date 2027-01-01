"use strict";

// Only synthetic inputs, two local files and an in-memory clipboard double.
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const local = (file) => pathToFileURL(path.resolve(__dirname, "..", file)).href;
const pageUrl = local("docs/lantern-board.ko.html");
const scriptUrl = local("docs/lantern-board.js");
const expected = {
  code: "PINE1234",
  end: Date.parse("2028-02-29T16:45:00+09:00") / 1000,
  items: [
    [2, "TEA-1"],
    [123, "BEAM-17"],
    [999999999, "AB1-023"],
  ],
  marked: true,
};
const html = [
  "<h3>공개 쿠폰</h3>",
  "<p>할인 코드 <strong data-ow-code>PINE1234</strong></p>",
  "<p>사용 기한 2028-02-29 16:45:00 KST</p>",
  "<p>대상 상품 3개</p>",
  "<ul>",
  "<li>2 TEA-1</li>",
  "<li>123 BEAM-17</li>",
  "<li>999999999 AB1-023</li>",
  "</ul>",
].join("\n");
const plain = html.replace(" data-ow-code", "");
const payload =
  '<img src="https://example.invalid/x" onerror="window.injected=true"><script>window.injected=true</script>';
const valid = {
  approved: true,
  coupon: expected.code,
  time: "2028-02-29 16:45:00",
  products: "999999999,AB1-023\n123\tBEAM-17\n2 TEA-1\n",
  marked: true,
};
const rows = (n) =>
  Array.from({ length: n }, (_, i) => String(i + 1) + " TEA-" + (i + 1));
const oversized =
  html.split("<ul>")[0].replace("3개", "443개") +
  "<ul>" +
  rows(443)
    .map((s) => "<li>" + s + "</li>")
    .join("") +
  "</ul>";
const invalid = [
  null,
  false,
  {},
  [],
  123,
  "",
  html.repeat(2),
  payload + html,
  html + payload,
  html + "\f",
  ...[
    ["공개 쿠폰", "공개"],
    ["<h3>", "<h3 hidden>"],
    ["<li>123", "<li style='display:none'>123"],
    ["<strong", "<strong onclick='bad()'"],
    ["data-ow-code", "data-ow-code='x'"],
    ["data-ow-code", 'data-ow-code="" data-ow-code'],
    ["PINE1234", "PINE1234\n"],
    ["PINE1234", "Pine1234"],
    ["PINE1234", "PINE12345"],
    ["PINE1234", "<s>PINE1234</s>"],
    ["PINE1234", "&#x50;INE1234"],
    ["2028", "2027"],
    ["2028-02-29", "2001-03-01"],
    ["2028-02-29", "2100-03-01"],
    ["16:45:00", "24:00:00"],
    ["16:45:00", "16:60:00"],
    ["16:45:00", "16:45:60"],
    ["KST", "UTC"],
    ["KST", "KST "],
    ["3개", "2개"],
    ["3개", "4개"],
    ["3개", "03개"],
    ["3개", "0개"],
    ["123 BEAM-17", "00123 BEAM-17"],
    ["2 TEA-1", "200 TEA-1"],
    ["2 TEA-1", "123 TEA-1"],
    ["2 TEA-1", "0 TEA-1"],
    ["2 TEA-1", "2  TEA-1"],
    ["2 TEA-1", "2 TEA-1\n"],
    ["2 TEA-1", "2 TEA-1 "],
    ["AB1-023", "BEAM-17"],
    ["AB1-023", "B-1"],
    ["AB1-023", "A1-123456789"],
    ["AB1-023", "TEA-1"],
    ["AB1-023", "A012345678901234-1"],
    ["999999999", "1000000000"],
    ["</ul>", ""],
    ["\n", "\u00a0"],
    ["\n", "\x00"],
    ["\n", "<!-- -->"],
  ].map(([a, b]) => html.replace(a, b)),
  oversized,
  html.padEnd(32769),
];
const denied = [
  ...[false, 0, 1, "true", null, undefined].map((approved) => ({ approved })),
  ...["", "PINE1234\n", payload, "PINE12345", "PINE1234 ", "Pine1234"].map(
    (coupon) => ({ coupon }),
  ),
  ...["", "2000-01-01 00:01:02", "2027-02-29 00:00:00", "2028-05-20 12:30"].map(
    (time) => ({ time }),
  ),
  ...[
    "",
    payload,
    "2 TEA-1\n2 BEAM-2",
    "123 BEAM-2\n2 BEAM-2",
    "2 TEA-1\n\n3 BEAM-2",
    "2,TEA-1,extra",
    rows(443).join("\n"),
  ].map((products) => ({ products })),
  { marked: 1 },
  { marked: null },
  { marked: "true" },
];

async function parser(page) {
  const body = await page.evaluate(
    ({ html, plain, invalid, denied, valid }) => {
      const { parse, build } = LanternBoard;
      return {
        generated: build(valid),
        basic: build({ ...valid, marked: false }),
        parsed: [
          html,
          "\r\n\t " + html.replaceAll("\n", "") + "\r\n",
          html
            .replaceAll(">\n<", "> \t\r\n<")
            .replace("</strong></p>", "</strong>\n</p>"),
          html.replace("data-ow-code", 'data-ow-code=""'),
          html.padEnd(32768),
          plain,
        ].map(parse),
        accepted: invalid.flatMap((s, i) => (parse(s) === null ? [] : [i])),
        generatedInvalid: denied.flatMap((changes, i) => {
          try {
            build({ ...valid, ...changes });
            return [i];
          } catch {
            return [];
          }
        }),
      };
    },
    { html, plain, invalid, denied, valid },
  );
  assert.equal(body.generated, html);
  assert.equal(body.basic, plain);
  for (const decoded of body.parsed.slice(0, -1))
    assert.deepEqual(decoded, expected);
  assert.deepEqual(body.parsed.at(-1), { ...expected, marked: false });
  assert.deepEqual(body.accepted, []);
  assert.deepEqual(body.generatedInvalid, []);
}

async function layout(page) {
  const defects = await page.evaluate(() =>
    [
      ...document.querySelectorAll(
        "html,body,main,section,.row,fieldset,.fields,.actions,.ticket,.choice,.result,details,footer",
      ),
    ]
      .filter((el) => el.scrollWidth > el.clientWidth + 1)
      .map((el) => el.id || el.className || el.tagName),
  );
  assert.deepEqual(defects, []);
}

async function workflow(page) {
  const field = (id) => page.locator("#" + id);
  const state = async (kind, code = "") => {
    assert.equal(
      await page.locator(".ticket").getAttribute("data-state"),
      kind,
    );
    assert.equal(await field("value").textContent(), code);
  };
  const consent = async () => {
    assert.equal(await field("approve").isChecked(), false);
    assert.equal(await field("make").isEnabled(), false);
    assert.equal(await field("copy").isEnabled(), false);
    await field("approve").check();
    await field("make").click();
  };
  await page.locator("summary").press("Enter");
  await state("found", "BEAM3172");
  await layout(page);
  await field("large").click();
  assert.equal((await field("source").inputValue()).split("\n").length, 448);
  await field("watch").fill("442 TEA-442");
  await state("found", "BEAM3172");
  assert.match(await field("reason").textContent(), /442번째/);
  await layout(page);
  await field("clear").click();
  for (const id of ["source", "watch", "products", "code", "time"])
    assert.equal(await field(id).inputValue(), "");
  await state("empty");
  await field("code").fill(valid.coupon);
  await field("time").fill("2028-02-29T16:45");
  await field("products").fill(valid.products);
  await field("watch").fill("123 BEAM-17");
  assert.equal(await field("source").inputValue(), "");
  await consent();
  assert.equal(await field("source").inputValue(), html);
  await state("found", expected.code);
  await field("copy").click();
  assert.deepEqual(await page.evaluate(() => window.copies), [html]);
  await field("watch").fill("123 TEA-1");
  await state("hold");
  await field("watch").fill("123 BEAM-17");
  await state("found", expected.code);
  await field("marked").press("ArrowLeft");
  assert.equal(await field("plain").isChecked(), true);
  assert.equal(await field("source").inputValue(), "");
  await consent();
  assert.equal(await field("source").inputValue(), plain);
  await state("found", expected.code);
  await page.evaluate(() => (window.failCopy = true));
  await field("copy").click();
  assert.deepEqual(
    await field("source").evaluate((el) => [
      el.selectionStart,
      el.selectionEnd,
    ]),
    [0, plain.length],
  );
  await field("approve").uncheck();
  await state("empty");
  await field("products").fill("2 TEA-2\n5 TEA-2");
  await consent();
  assert.match(await field("author-note").textContent(), /2행.*중복/);
  await field("products").fill("2 TEA-2");
  await field("code").fill(payload);
  await consent();
  assert.match(await field("author-note").textContent(), /할인 코드/);
  assert.equal(await field("source").inputValue(), "");
  await field("source").fill(payload + html);
  await state("hold");
  assert.equal(await field("approve").isChecked(), false);
  assert.equal(await page.locator("img,script:not([src])").count(), 0);
  assert.equal(await page.evaluate(() => Boolean(window.injected)), false);
  await field("source").fill(html);
  await state("found", expected.code);
  assert.equal(await field("copy").isEnabled(), false);
  await page.evaluate((t) => (window.now = t), expected.end * 1000 - 600);
  await field("watch").fill("2 TEA-1");
  await state("found", expected.code);
  await page.evaluate((t) => (window.now = t), expected.end * 1000 - 599);
  await field("watch").fill("123 BEAM-17");
  await state("hold");
  assert.match(await field("result").textContent(), /기한/);
  await layout(page);
  await field("small").click();
  await state("found", "BEAM3172");
  assert.deepEqual(
    await page.evaluate(() => [
      localStorage.length,
      sessionStorage.length,
      window.copies,
    ]),
    [0, 0, [html]],
  );
}

async function main() {
  const browser = await chromium.launch();
  const widths = [320, 390, 520, 521, 855, 856, 1030, 1031, 1366];
  try {
    for (const width of widths) {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        timezoneId: width > 855 ? "Asia/Seoul" : "America/New_York",
        viewport: { width, height: 840 },
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (![pageUrl, scriptUrl].includes(r.url())) errors.push(r.url());
      });
      page.setDefaultTimeout(4000);
      await page.addInitScript(() => {
        window.now = Date.parse("2027-06-10T05:00:00Z");
        Date.now = () => window.now;
        window.copies = [];
        Object.defineProperty(navigator, "clipboard", {
          value: {
            async writeText(text) {
              if (window.failCopy)
                throw Error("simulated unavailable clipboard");
              window.copies.push(text);
            },
          },
        });
      });
      await page.goto(pageUrl);
      if (width === 320 || width === 1366) {
        await parser(page);
        await workflow(page);
      } else {
        await page.locator("summary").press("Enter");
        await page.locator("#large").click();
        await layout(page);
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      JSON.stringify({
        chromium: browser.version(),
        widths,
        workflows: 2,
        timezones: 2,
        validBodies: 6,
        rejectedBodies: invalid.length,
        rejectedWrites: denied.length,
        externalRequests: 0,
        realClipboardWrites: 0,
      }),
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
