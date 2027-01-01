"use strict";

const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const { resolve } = require("node:path");
const { chromium } = require("playwright");
const digest = require("../docs/lantern-board-digest.js");
const files = [
  "docs/lantern-board-digest.ko.html",
  "docs/lantern-board.js",
  "docs/lantern-board-digest.js",
].map((file) => pathToFileURL(resolve(__dirname, "..", file)).href);
const end = Date.parse("2028-02-29T12:00:00+09:00");
const now = end - 60000;
const watch = {
  merchant: "local",
  item: 123,
  sku: "BEAM-17",
  country: "KR",
  region: "",
  postcode: "00000",
  ceiling: 94200,
  start: now,
  until: end + 100,
};
const options = { marked: true, permitted: true };
const expected = { code: "BEAM3172", end: end / 1000 };
const teal = "2 TEA-1",
  wanted = "123 BEAM-17";
const payload =
  '<img src="https://example.invalid/x"><script>window.injected=true</script>';
function single(code, items) {
  return [
    "<h3>공개 쿠폰</h3>",
    "<p>할인 코드 <strong data-ow-code>" + code + "</strong></p>",
    "<p>사용 기한 2028-02-29 12:00:00 KST</p>",
    "<p>대상 상품 " + items.length + "개</p>",
    "<ul>",
    ...items.map((item) => "<li>" + item + "</li>"),
    "</ul>",
  ].join("\n");
}
function page(rows) {
  const body = rows.join("\n");
  const count = body.split("<li>").length - 1;
  return (
    "<h2>공개 쿠폰 " +
    rows.length +
    "건 · 상품 연결 " +
    count +
    "개</h2>\n" +
    body
  );
}
const old = single(expected.code, [teal]);
const sale = single(expected.code, [teal, wanted]);
const other = single("PINE4488", [teal]);
const past = page([old]);
const current = page([sale, other]);
const tsv = [
  "BEAM3172\t2028-02-29 12:00:00\t123\tBEAM-17",
  "PINE4488\t2028-02-29 12:00:00\t2\tTEA-1",
  "BEAM3172\t2028-02-29 12:00:00\t2\tTEA-1",
].join("\n");
function grid(n, codes, long = false) {
  return Array.from({ length: n }, (_, i) =>
    [
      "MINT" + String(i % codes).padStart(4, "0"),
      "2028-02-29 12:00:00",
      (long ? 900000000 : 1) + i,
      long ? "ABCDEFGHIJKLMNO-" + (10000000 + i) : "CX-" + i,
    ].join("\t"),
  ).join("\n");
}
const badSheets = [
  "",
  null,
  [],
  tsv + "\n\n",
  tsv + "\n" + tsv.split("\n")[0],
  tsv.replace("BEAM-17", payload),
  tsv.replace("BEAM-17", ""),
  tsv.replace("BEAM-17", "TEA-1"),
  tsv.replace("123", "2"),
  tsv.replace("12:00:00", "12:00:01"),
  tsv.replace("BEAM-17", "BEAM-17\t"),
  tsv.replace("BEAM-17", "123 BEAM-17"),
  tsv.replaceAll("\t", ","),
  tsv.replace("\t", "\n"),
  tsv.replaceAll("2028", "2027"),
  tsv.replace("12:00:00", "12:00"),
  tsv.replace("12:00:00", "12:00:00 KST"),
  tsv.replace("BEAM3172", "beam3172"),
  tsv.replace("123", "0123"),
  tsv.replace("BEAM-17", "=1+1"),
  tsv + "\n\n" + tsv,
  tsv.padEnd(32769),
  grid(451, 151),
  grid(443, 1),
  grid(152, 152),
  grid(450, 151, true),
];
const plain = (text) => text.replaceAll(" data-ow-code", "");
const rest = Array.from({ length: 150 }, (_, i) =>
  single("MINT" + String(i).padStart(4, "0"), [teal]),
);
const invalid = [
  "",
  null,
  false,
  0,
  {},
  sale,
  current.slice(0, -1),
  current + payload,
  payload + current,
  current.replace("2건", "3건"),
  current.replace("2건", "02건"),
  current.replace("연결 3개", "연결 2개"),
  current.replace("연결 3개", "연결 03개"),
  current.replace("data-ow-code", ""),
  current.replace("data-ow-code", 'data-ow-code="yes"'),
  current.replace("PINE4488", expected.code),
  current.replace("2028", "2027"),
  current.replace("\n", "\u00a0"),
  current.padEnd(32769),
  page([sale, other.replace("2 TEA-1", "4 TEA-1")]),
  page([sale, other.replace("2 TEA-1", "2 TEA-2")]),
  page([sale, other, ...rest]),
  page([
    single(
      "ABCD1234",
      Array.from({ length: 301 }, (_, i) => i + 10 + " CX-" + i),
    ),
    ...rest,
  ]),
];
const cases = [];
function test(result, args = {}) {
  const { before = past, after = current, w = {}, o = {}, t = now } = args;
  cases.push([
    [{ ...watch, ...w }, before, after, t, { ...options, ...o }],
    result,
  ]);
}
test(expected);
test(expected, { t: end - 600 });
test(expected, { w: { until: now + 600 } });
test(expected, { w: { country: "JP", region: "JP47", postcode: "0000000" } });
test(expected, { after: current.padEnd(32768) });
test(expected, {
  after: " \n" + current.replaceAll("data-ow-code>", 'data-ow-code="">') + "\t",
});
test(expected, {
  after: plain(current),
  before: plain(past),
  o: { marked: false },
});
test(expected, { o: { policy: "code" }, before: page([other]) });
test(null, { o: { policy: "code" } });
test(null, {
  after: page([sale, other.replace(teal, wanted)]),
  o: { limit: 1 },
});
test(null, {
  before: page([sale]),
  after: page([sale.replace("12:00", "13:00")]),
});
test(null, { before: page([other.replace(teal, "123 CX-1")]) });
test(null, { before: page([other.replace(teal, "4 BEAM-17")]) });
test(null, { before: plain(past) });
test(null, { after: plain(current) });
test(null, { after: page([other]) });
for (const bad of invalid) {
  test(null, { before: bad });
  test(null, { after: bad, o: { limit: 1 } });
}
for (const w of [
  { merchant: "http://x" },
  { item: 0 },
  { item: "123" },
  { item: true },
  { sku: "TEA-1" },
  { country: "US" },
  { region: "JP48", country: "JP", postcode: "1234567" },
  { postcode: 0 },
  { ceiling: -1 },
  { ceiling: true },
  { start: now + 1 },
  { until: now + 599 },
])
  test(null, { w });
for (const t of [now - 1, now + 0.1, end - 599, end, false]) test(null, { t });
for (const o of [
  { policy: "other" },
  { marked: "true" },
  { marked: false },
  { permitted: false },
  { permitted: 1 },
  { limit: true },
  { limit: 0 },
  { limit: 152 },
  { limit: 1.3 },
])
  test(null, { o });

function nodeChecks() {
  for (const approved of [false, 0, 1, "true", undefined])
    assert.throws(() => digest.fromTSV({ approved, tsv }));
  for (const sheet of badSheets)
    assert.throws(() => digest.fromTSV({ approved: true, tsv: sheet }));
  for (const sheet of [
    tsv,
    tsv + "\n",
    tsv.replaceAll("\n", "\r\n") + "\r\n",
  ]) {
    assert.equal(digest.fromTSV({ approved: true, tsv: sheet }), current);
  }
  for (const [n, codes] of [
    [1, 1],
    [442, 1],
    [450, 151],
  ]) {
    const output = digest.fromTSV({ approved: true, tsv: grid(n, codes) });
    const parsed = digest.parse(output);
    assert.equal(parsed.links, n);
    assert.equal(parsed.offers.length, codes);
    assert.ok(parsed.offers.every((o) => o.marked));
  }
  for (const [args, answer] of cases)
    assert.deepEqual(digest.change(...args), answer);
  for (const input of invalid) assert.equal(digest.parse(input), null);
  const html = sale + "\n" + other;
  for (const approved of [false, 0, 1, "true", undefined])
    assert.throws(() => digest.build({ html, approved }));
  assert.equal(digest.build({ html, approved: true }), current);
  assert.equal(
    digest.build({ html: plain(html), approved: true }),
    plain(current),
  );
  for (const s of [html + payload, sale + sale, current, plain(sale) + other])
    assert.throws(() => digest.build({ approved: true, html: s }));
  let n = 0;
  for (const rank of [1, 10, 11, 100, 101, 151]) {
    const notices = rest.slice();
    notices.splice(rank - 1, 0, sale);
    const after = page(notices);
    assert.equal(digest.parse(after).offers.length, 151);
    for (const limit of [1, 10, 100, 151])
      for (const policy of ["code", "pair"])
        for (const known of [false, true]) {
          const before = known ? past : page([other]);
          const answer =
            rank <= limit && (policy === "pair" || !known) ? expected : null;
          assert.deepEqual(
            digest.change(watch, before, after, now, {
              ...options,
              policy,
              limit,
            }),
            answer,
          );
          n++;
        }
  }
  return n;
}

async function layout(tab) {
  const errors = await tab.evaluate(() =>
    [
      ...document.querySelectorAll(
        "html,body,section,.cards,article,fieldset,.compare,.line,.editors,details[open],footer",
      ),
    ]
      .filter((el) => el.scrollWidth > el.clientWidth + 1)
      .map((el) => el.id || el.tagName),
  );
  assert.deepEqual(errors, []);
}
async function simulate(tab) {
  const field = (key) => tab.locator("#" + key);
  async function state(code, pair = code) {
    assert.equal(await field("code-verdict").getAttribute("data-state"), code);
    assert.equal(await field("pair-verdict").getAttribute("data-state"), pair);
  }
  const raw = await tab.evaluate(
    (inputs) => inputs.map((args) => LanternBoardDigest.change(...args)),
    cases.map((c) => c[0]),
  );
  assert.deepEqual(
    raw,
    cases.map((c) => c[1]),
  );
  await state("known", "candidate");
  await field("allow").uncheck();
  await state("scope");
  await field("example").selectOption("new");
  await state("scope");
  await field("allow").check();
  await state("candidate");
  for (const [scenario, answer] of [
    ["repeat", "unchanged"],
    ["overlap", "overlap"],
    ["identity", "identity"],
    ["expired", "expired"],
    ["truncated", "broken"],
  ]) {
    await field("example").selectOption(scenario);
    await state(answer);
  }
  await field("example").selectOption("many");
  await state("known", "candidate");
  assert.equal(await field("rank").textContent(), "151번째 공지");
  assert.equal(await tab.locator("#strip i").count(), 151);
  assert.equal(digest.parse(await field("before").inputValue()).links, 449);
  assert.equal(digest.parse(await field("after").inputValue()).links, 450);
  for (const n of [1, 10, 100]) {
    await tab.locator("input[name=limit][value='" + n + "']").check();
    await state("outside");
    assert.equal(await tab.locator("#strip .visible").count(), n);
  }
  await tab.locator("input[name=limit]:checked").press("ArrowRight");
  await state("known", "candidate");
  await field("jump").click();
  assert.equal(await field("before").isVisible(), true);
  await field("before").fill(past);
  await field("after").fill(current);
  await state("known", "candidate");
  await field("after").fill(plain(current));
  await state("format");
  await field("before").fill(plain(past));
  await state("known", "candidate");
  await field("after").fill(payload + current);
  await state("broken");
  await field("empty").click();
  assert.equal(await field("after").inputValue(), "");
  await tab.locator("#seller summary").press("Enter");
  await field("parts").fill(sale + "\n" + other);
  assert.equal(await field("make").isDisabled(), true);
  assert.equal(await field("compiled").inputValue(), "");
  await field("approve").check();
  await field("make").click();
  assert.equal(await field("compiled").inputValue(), current);
  await field("copy").click();
  await field("approve").uncheck();
  assert.equal(await field("compiled").inputValue(), "");
  assert.equal(await field("copy").isDisabled(), true);
  await field("parts").fill(plain(sale));
  await field("approve").check();
  await field("make").click();
  assert.equal(await field("compiled").inputValue(), page([plain(sale)]));
  for (const content of [
    sale + sale,
    sale + payload,
    plain(sale) + other,
    sale.replace("2028-02-29", "2026-02-28"),
  ]) {
    await field("parts").fill(content);
    assert.equal(await field("approve").isChecked(), false);
    assert.equal(await field("compiled").inputValue(), "");
    await field("approve").check();
    await field("make").click();
    assert.equal(await field("compiled").inputValue(), "");
    assert.equal(await field("copy").isDisabled(), true);
    assert.ok(await field("message").textContent());
  }
  await field("parts").fill(sale);
  await field("approve").check();
  await field("make").click();
  await field("use-sheet").check();
  assert.equal(await field("parts").isVisible(), false);
  assert.equal(await field("sheet").isVisible(), true);
  assert.equal(await field("compiled").inputValue(), "");
  assert.equal(await field("copy").isDisabled(), true);
  assert.equal(await field("make").isDisabled(), true);
  assert.equal((await field("sheet").inputValue()).split("\n").length, 3);
  await field("sheet").fill(tsv);
  await field("approve").check();
  await field("make").click();
  assert.equal(await field("compiled").inputValue(), current);
  await field("copy").click();
  await field("many").click();
  assert.equal(await field("approve").isChecked(), false);
  assert.equal(await field("compiled").inputValue(), "");
  assert.equal((await field("sheet").inputValue()).split("\n").length, 450);
  await field("approve").check();
  await field("make").click();
  const generated = digest.parse(await field("compiled").inputValue());
  assert.equal(generated.links, 450);
  assert.equal(generated.offers.length, 151);
  assert.equal(generated.offers.at(-1).code, "BEAM3172");
  await layout(tab);
  await field("few").click();
  assert.equal(await field("compiled").inputValue(), "");
  assert.equal(await field("approve").isChecked(), false);
  await field("approve").check();
  for (const input of [
    tsv + "\n" + tsv.split("\n")[0],
    tsv.replace("12:00:00", "12:00:01"),
    payload,
    tsv.replaceAll("2028-02-29", "2027-02-28"),
  ]) {
    await field("sheet").fill(input);
    assert.equal(await field("approve").isChecked(), false);
    await field("approve").check();
    await field("make").click();
    assert.equal(await field("compiled").inputValue(), "");
    assert.equal(await field("copy").isDisabled(), true);
    assert.ok(await field("message").textContent());
  }
  await field("approve").check();
  await field("use-html").check();
  assert.equal(await field("approve").isChecked(), false);
  assert.equal(await field("parts").inputValue(), sale);
  assert.deepEqual(
    await tab.evaluate(() => [
      Boolean(window.injected),
      document.querySelectorAll("img,script:not([src])").length,
      window.copies,
      localStorage.length,
      sessionStorage.length,
    ]),
    [false, 0, [current, current], 0, 0],
  );
  await layout(tab);
}

async function main() {
  const positionChecks = nodeChecks();
  const browser = await chromium.launch();
  const widths = [320, 390, 600, 601, 920, 921, 1366];
  try {
    for (const width of widths) {
      const tab = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        viewport: { width, height: 850 },
        timezoneId: width <= 600 ? "Asia/Seoul" : "America/New_York",
      });
      tab.setDefaultTimeout(4000);
      const errors = [];
      tab.on("pageerror", (e) => errors.push(e.message));
      tab.on("request", (r) => {
        if (!files.includes(r.url())) errors.push(r.url());
      });
      await tab.addInitScript((t) => {
        Date.now = () => t;
        window.copies = [];
        Object.defineProperty(navigator, "clipboard", {
          value: {
            async writeText(s) {
              window.copies.push(s);
            },
          },
        });
      }, now);
      await tab.goto(files[0]);
      await layout(tab);
      if (width === 320 || width === 1366) await simulate(tab);
      else {
        await tab.selectOption("#example", "many");
        await tab.locator("#editor summary").click();
        await tab.locator("#seller summary").click();
        await layout(tab);
        await tab.locator("#use-sheet").check();
        await layout(tab);
      }
      assert.deepEqual(errors, []);
      await tab.close();
    }
    console.log(
      JSON.stringify({
        chromium: browser.version(),
        widths,
        timezones: 2,
        workflows: 2,
        decisions: cases.length,
        invalidPages: invalid.length,
        invalidSheets: badSheets.length,
        positionChecks,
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
