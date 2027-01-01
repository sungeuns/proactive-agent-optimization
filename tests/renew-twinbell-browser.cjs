"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-twinbell.ko.html"),
  copy = process.env.OW_TWINBELL_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html.replace(/const observed =[\s\S]*?;\s*const SAMPLE/, ""),
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const {
  SAMPLE,
  observed,
  parse,
  compare,
  variants,
  combination,
  canOrder,
  gap,
  pairedCounterexample,
  validLimits,
  singleAmounts,
  makeDemo,
  field,
  checkText,
  LIMIT,
  MAX_CAP,
  MAX_PRICE,
  DEFAULTS,
  trial,
} = runInNewContext(
  model +
    "\n;({SAMPLE,observed,parse,compare,variants,combination,canOrder,gap,pairedCounterexample,validLimits,singleAmounts,makeDemo,field,checkText,LIMIT,MAX_CAP,MAX_PRICE,DEFAULTS,trial})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
assert.deepEqual(clean(DEFAULTS), { qty: [1, 1], shipping: 4000, cap: 196000 });
const defaults = [1, 1, 4000, 196000],
  sample = parse(SAMPLE),
  base = compare(sample, ...defaults);
assert.deepEqual(clean(base), {
  relation: "shared",
  skus: ["OW-Q", "OW-S"],
  qty: [1, 1],
  total: 196000,
  need: [2],
  enough: false,
  independent: true,
  verdict: "short",
});
const json = JSON.stringify;
function pack(relation, a, b, p = 96000, s = 96000) {
  return json({
    relation,
    items: [
      { sku: "OW-Q", unit: p, left: a },
      { sku: "OW-S", unit: s, left: b },
    ],
  });
}
const pair = pack("separate", 1, 1);
const held = pack("shared", 2, 2);
const zero = pack("shared", 0, 0);
const full = pack("shared", 4, 4, MAX_PRICE, MAX_PRICE);
const unknown = pack("unknown", null, null, null, null);
const mixed = pack("separate", 1, 2, 13, 25);
const reversed = pack("separate", 2, 1, 25, 13)
  .replace("OW-S", "ZZ-B")
  .replace("OW-Q", "ZZ-C");
const limit = json({
  relation: "separate",
  items: [
    { sku: "A".repeat(64), unit: 1, left: 0 },
    { sku: "B".repeat(64), unit: MAX_PRICE, left: 4 },
  ],
});
const get = (text, ...args) => compare(parse(text), ...args);
assert.equal(get(pair, ...defaults).verdict, "possible");
assert.equal(get(held, 1, 1, 4000, 195999).verdict, "over");
assert.equal(get(SAMPLE, 1, 1, 4000, 195999).verdict, "short");
assert.equal(get(held, 1, 2, 0, MAX_CAP).verdict, "short");
assert.equal(get(full, 2, 2, MAX_PRICE, MAX_CAP).total, MAX_CAP);
assert.equal(get(full, 2, 2, MAX_PRICE, MAX_CAP).verdict, "possible");
assert.equal(get(mixed, 1, 2, 0, 63).total, 63);
assert.equal(get(mixed, 1, 2, 0, 63).verdict, "possible");
assert.equal(get(mixed, 2, 1, 0, 63).verdict, "short");
assert.deepEqual(clean(get(reversed, 2, 1, 0, 63).skus), ["ZZ-C", "ZZ-B"]);
assert.deepEqual(clean(get(reversed, 2, 1, 0, 63).need), [2, 1]);
assert.deepEqual(clean(get(unknown, ...defaults)), {
  relation: "unknown",
  skus: ["OW-Q", "OW-S"],
  qty: [1, 1],
  total: null,
  need: null,
  enough: null,
  independent: null,
  verdict: "review",
});
assert.equal(gap(parse(unknown), get(unknown, ...defaults)), null);
assert.deepEqual(clean(gap(sample, base)), [1]);
assert.equal(field("shipping", "0"), 0);
assert.equal(field("cap", "0"), null);
assert.equal(field("cap", "150,000,000"), MAX_CAP);
assert.equal(field("shipping", "30,000,000"), MAX_PRICE);
for (const bad of [
  "3,00",
  " 4000",
  "-1",
  "1e3",
  "01",
  "3.0",
  "+3",
  "３",
  "000",
  "0,000",
  "150000001",
  "",
])
  assert.equal(field("cap", bad), null);
assert.equal(field("shipping", "30000001"), null);
assert.equal(canOrder(null, [1, 1]), null);
assert.equal(canOrder([null, 2], [1, 1]), null);
assert.equal(canOrder([1, 1], [1, 2]), false);
const invalid = [
  "",
  "{}",
  "null",
  "[]",
  "[1]",
  "1e4",
  "{" + '"unused":"x",' + SAMPLE.slice(1),
  SAMPLE.replace("OW-Q", "_A"),
  SAMPLE.replace("OW-Q", "B".repeat(65)),
  SAMPLE.replace("OW-Q", "ow-s"),
  SAMPLE.replace("OW-S", "OW-Q"),
  SAMPLE.replace("OW-Q", "Q + S"),
  SAMPLE.replace("OW-Q", "한글"),
  SAMPLE.replace('"relation"', '"relation":"shared","rel\\u0061tion"'),
  SAMPLE.replace('"sku"', '"sku":"OW-Q","sku"'),
  SAMPLE.replace('"left"', '"other":0,"left"'),
  SAMPLE.replace('"sku"', '"title"'),
  SAMPLE.replace('"left":1', '"left":true'),
  SAMPLE.replace('"unit":96000', '"unit":1.0'),
  SAMPLE.replace('"unit":96000', '"unit":1e4'),
  SAMPLE.replace('"unit":96000', '"unit":01'),
  SAMPLE.replace('"unit":96000', '"unit":"12"'),
  SAMPLE.replace('"unit":96000', '"unit":Infinity'),
  SAMPLE.replace('"left":1', '"left":null'),
  SAMPLE.replace('"unit":96000', '"unit":false'),
  pack("shared", 1, 2),
  pack("shared", 5, 5),
  pack("separate", 1, -1),
  pack("unknown", 0, 0),
  pack("shared", 1, 1, 0),
  pack("shared", 1, 1, MAX_PRICE + 1),
  pack("mixed", 2, 2),
  pack("separate", null, 2),
  pack("unknown", null, null, null, 1),
  pack("unknown", null, 0, null, null),
  json({ relation: "shared", items: [sample.items[0]] }),
  json({ relation: "shared", items: [...sample.items, sample.items[0]] }),
  "\uFEFF" + SAMPLE,
  " ".repeat(LIMIT) + SAMPLE,
  "a".repeat(LIMIT + 1),
];
for (const input of invalid) assert.throws(() => parse(input));
assert.equal(checkText("a".repeat(LIMIT)).length, LIMIT);
assert.throws(() => checkText("가".repeat(Math.ceil(LIMIT / 3))));
const exact = " ".repeat(LIMIT - SAMPLE.length) + SAMPLE;
assert.deepEqual(parse(exact), sample);
for (const args of [
  [0, 1, 0, 1],
  [1, 3, 0, 1],
  [2, true, 0, 1],
  [1, "1", 0, 1],
  [1, 1, 0, -1],
  [1, 1, 0, MAX_CAP + 1],
  [2, 2, MAX_PRICE + 1, 1],
  [1.2, 1, 0, 1],
  [1, 1, 0, 0],
])
  assert.throws(() => compare(sample, ...args));
// An independent stock ledger debits each requested unit, then checks the price boundary.
let histories = 0;
for (const relation of ["shared", "separate"]) {
  for (let a = 0; a <= 4; a++)
    for (let b = 0; b <= 4; b++) {
      if (relation === "shared" && a !== b) continue;
      for (const [unitA, unitB] of [
        [1, 1],
        [1, MAX_PRICE],
        [96000, 96000],
        [MAX_PRICE, MAX_PRICE],
      ])
        for (const fee of [0, 4000, MAX_PRICE]) {
          const data = parse(pack(relation, a, b, unitA, unitB));
          for (let q = 1; q <= 2; q++)
            for (let s = 1; s <= 2; s++) {
              const ledger = [a, b];
              let total = fee;
              for (let k = 0; k < q; k++) {
                ledger[0]--;
                total += unitA;
              }
              for (let k = 0; k < s; k++) {
                ledger[relation === "shared" ? 0 : 1]--;
                total += unitB;
              }
              const enough = ledger.every((n) => n >= 0);
              for (const cap of [1, total - 1, total, MAX_CAP]) {
                const r = compare(data, q, s, fee, cap);
                assert.equal(r.total, total);
                assert.equal(r.enough, enough);
                assert.equal(r.independent, q <= a && s <= b);
                assert.equal(
                  r.verdict,
                  !enough ? "short" : total > cap ? "over" : "possible",
                );
                assert.equal(
                  gap(data, r).reduce((v, n) => v + n, 0),
                  ledger.reduce((v, n) => v + Math.max(-n, 0), 0),
                );
                histories++;
              }
            }
        }
    }
}
for (const row of observed) {
  assert.equal(typeof row.label, "string");
  const data = parse(row.seller);
  const results = variants(data, 4000, 196000);
  assert.equal(row.cart.length, 4);
  assert.equal(row.singles.length, 4);
  for (const [j, r] of results.entries()) {
    assert.equal(combination(...r.qty), j);
    assert.equal(row.cart[j], r.enough ? r.total : null);
    const alone = singleAmounts(row, ...r.qty);
    assert.equal(
      alone.every((n) => n !== null),
      r.independent,
    );
  }
}
if (observed.length) {
  assert.deepEqual(observed[0].html, observed[1].html);
  assert.deepEqual(observed[0].api, observed[1].api);
  assert.deepEqual(observed[0].singles, observed[1].singles);
  assert.equal(observed[0].cart[0], null);
  assert.equal(observed[1].cart[0], 196000);
  assert.equal(pairedCounterexample(observed, 0, 0), 1);
  assert.equal(pairedCounterexample(observed, 1, 0), 0);
  assert.equal(pairedCounterexample(observed, 0, 1), -1);
  assert.deepEqual(clean(trial(observed)), {
    total: 24,
    failed: 16,
    incorrect: [16, 8, 4, 0],
    missed: [0, 0, 0, 0],
  });
}
console.log(
  histories +
    " stock and budget checks, " +
    observed.length +
    " observed scenes passed",
);
if (process.argv.includes("--parity")) {
  const dir = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "ow-twinbell-"),
  );
  const file = path.join(dir, "seller.json");
  try {
    let n = 0;
    function cli(text, args = defaults, stdin = false) {
      if (!stdin) fs.writeFileSync(file, text);
      return require("node:child_process").spawnSync(
        "python3",
        [
          "-I",
          "-B",
          "-S",
          path.resolve("tools/offerwatch_renew_twinbell.py"),
          stdin ? "-" : file,
          ...args.map(String),
        ],
        { input: stdin ? text : undefined, encoding: "utf8", timeout: 5000 },
      );
    }
    for (const text of [
      SAMPLE,
      pair,
      held,
      zero,
      full,
      unknown,
      mixed,
      reversed,
      limit,
      exact,
      ...observed.map((x) => x.seller),
    ]) {
      for (const args of [
        defaults,
        [1, 2, 0, MAX_CAP],
        [2, 1, 4000, MAX_CAP],
        [2, 2, MAX_PRICE, MAX_CAP],
        [1, 1, 4000, 195999],
        [2, 2, 0, 1],
      ]) {
        const result = cli(text, args, n % 3 === 2);
        assert.equal(result.status, 0, result.stderr);
        assert.deepEqual(clean(get(text, ...args)), JSON.parse(result.stdout));
        n++;
      }
    }
    for (const text of invalid) {
      const bad = cli(text);
      assert.equal(bad.status, 1);
      assert.match(bad.stderr, /입력을 확인/);
    }
    console.log(
      n + " Python/JS reports and " + invalid.length + " rejections matched",
    );
  } finally {
    fs.rmSync(file, { force: true });
    fs.rmdirSync(dir);
  }
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 370, 371, 390, 430, 520, 521, 690, 691, 875, 876, 1020, 1021,
      1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (k) => page.locator("#" + k),
        content = (k) => at(k).textContent(),
        click = (k) => at(k).click();

      const fit = async () => {
        const issues = await page.evaluate(() => {
          const over = [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,a,form,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
            ),
          ]
            .filter(
              (x) =>
                getComputedStyle(x).display !== "inline" &&
                x.scrollWidth > x.clientWidth + 1,
            )
            .map((x) => [
              x.tagName,
              x.id,
              x.className,
              x.scrollWidth,
              x.clientWidth,
            ]);
          return over;
        });
        assert.deepEqual(
          issues,
          [],
          width + "px overflow " + JSON.stringify(issues),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "twinbell-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const paste = async (text) => {
        const denied = await at("paste").evaluate((node, text) => {
          const clip = new DataTransfer();
          clip.setData("text/plain", text);
          const event = new ClipboardEvent("paste", {
            clipboardData: clip,
            cancelable: true,
            bubbles: true,
          });
          return !node.dispatchEvent(event);
        }, text);
        assert.ok(denied);
        assert.equal(await at("paste").inputValue(), "");
      };
      const upload = async (bytes) => {
        await at("file").setInputFiles({
          name: "private-doc.json",
          mimeType: "application/json",
          buffer: Buffer.from(bytes),
        });
        await page.waitForFunction(
          () =>
            !document.getElementById("order").hidden ||
            document.getElementById("notice").classList.contains("error"),
        );
      };
      const check = async (report) => {
        assert.ok(await at("report").isVisible());
        assert.equal(
          await at("decision").getAttribute("data-verdict"),
          report.verdict,
        );
        assert.equal(
          await content("total"),
          report.total === null
            ? "계산 보류"
            : report.total.toLocaleString("ko-KR") + "원",
        );
        assert.equal(await content("skuA"), report.skus[0]);
        assert.equal(await content("skuB"), report.skus[1]);
        assert.equal(
          await at("A" + report.qty[0]).getAttribute("aria-pressed"),
          "true",
        );
        assert.equal(
          await at("B" + report.qty[1]).getAttribute("aria-pressed"),
          "true",
        );
        assert.equal(
          await page
            .locator("#variants button[aria-pressed=true]")
            .getAttribute("data-index"),
          String(combination(...report.qty)),
        );
      };
      await check(base);
      assert.ok(await at("shelfbell").isHidden());
      await preview("start");
      if (observed.length) {
        assert.match(await content("lead"), /둘 다 성공, 함께 담기는 실패/);
        assert.match(await content("counter"), /따로 담은 금액/);
        assert.match(await content("readings"), /담기 실패/);
        await page.locator("#counter button").click();
        await check(get(pair, ...defaults));
        assert.match(await content("lead"), /함께 담기는 성공/);
        assert.match(await content("readings"), /담기 성공/);
        await page.locator("#counter button").click();
        await check(base);
        await page.locator("#trial summary").click();
        assert.match(await content("findings"), /24회 중 16회/);
        if ([320, 1280].includes(width)) {
          for (const [i, row] of observed.entries()) {
            await at("cases").locator("button").nth(i).click();
            for (const [j, r] of variants(
              parse(row.seller),
              4000,
              196000,
            ).entries()) {
              await page.locator("#variants button").nth(j).click();
              await check(r);
              assert.match(
                await content("readings"),
                row.cart[j] === null ? /담기 실패/ : /담기 성공/,
              );
            }
          }
        }
        await at("cases").locator("button").nth(1).click();
        await click("reset");
        await at("shipping").fill("5,000");
        await at("shipping").press("Enter");
        await check(get(pair, 1, 1, 5000, 196000));
        assert.match(await content("readings"), /196,000원/);
        assert.match(await content("qualification"), /4,000원/);
        await fit();
      }
      await click("demo");
      await check(base);
      assert.ok(await at("trial").isHidden());
      await click("separate");
      await check(get(pair, ...defaults));
      await click("below");
      await check(get(pair, 1, 1, 4000, 195999));
      assert.match(await content("delta"), /1원 초과/);
      await click("equal");
      await check(get(pair, ...defaults));
      await click("A2");
      await check(get(pair, 2, 1, 4000, 196000));
      await click("shared");
      await page.locator('[data-stock="3"]').click();
      await check(compare(makeDemo("shared", 3), 2, 1, 4000, 196000));
      await click("equal");
      await check(compare(makeDemo("shared", 3), 2, 1, 4000, 292000));
      await page.locator('[data-stock="4"]').click();
      await click("B2");
      assert.match(await content("inventory"), /4개 이상/);
      await at("shipping").fill("30000001");
      assert.ok(await at("report").isHidden());
      await click("apply");
      assert.ok(await at("error").isVisible());
      await click("reset");
      await at("cap").fill("0");
      await at("cap").press("Enter");
      assert.ok(await at("report").isHidden());
      await click("reset");
      await click("local");
      assert.ok(await at("report").isHidden());
      assert.doesNotMatch(await content("lead"), /시험 매장/);
      await paste(held);
      await check(get(held, ...defaults));
      assert.match(await content("readings"), /해당 없음/);
      assert.ok(await at("counter").isHidden());
      assert.equal(await content("counter"), "");
      await upload(mixed);
      await check(get(mixed, ...defaults));
      await click("B2");
      await check(get(mixed, 1, 2, 4000, 196000));
      await preview("local");
      assert.equal(await at("file").inputValue(), "");
      assert.ok(!(await page.content()).includes("private-doc.json"));
      await upload(unknown);
      await check(get(unknown, 1, 2, 4000, 196000));
      assert.match(await content("verdict"), /판단을 보류/);
      assert.ok(await at("limits").isHidden());
      await paste(
        SAMPLE.replace("OW-Q", "<img src=https://invalid.invalid/NEVER-ECHO>"),
      );
      assert.ok(await at("report").isHidden());
      assert.equal(await content("skuB"), "");
      assert.equal(await content("inventory"), "");
      assert.ok(!(await page.content()).includes("NEVER-ECHO"));
      assert.match(await content("notice"), /SKU/);
      await paste(pack("shared", 1, 2));
      assert.match(await content("notice"), /두 left 값이 다릅니다/);
      await paste(SAMPLE.replace("OW-S", "ow-q"));
      assert.match(await content("notice"), /SKU가 중복/);
      if ([320, 390, 1280].includes(width)) {
        await upload(Buffer.from([255]));
        assert.ok(await at("report").isHidden());
        await upload(Buffer.alloc(LIMIT + 1));
        assert.match(await content("notice"), /64 KiB/);
        await upload(exact);
        await check(get(SAMPLE, 1, 2, 4000, 196000));
        await paste(limit);
        await at("shipping").fill("30,000,000");
        await at("cap").fill("150,000,000");
        await click("apply");
        await check(get(limit, 1, 2, 30000000, 150000000));
        for (const id of ["guide", "format", "rules"])
          await at(id).locator("summary").click();
        await fit();
      }
      await click("clear");
      assert.ok(await at("order").isHidden());
      assert.equal(await content("skuA"), "");
      await upload(pair);
      await check(get(pair, ...defaults));
      await click("demo");
      await check(base);
      await click("start");
      assert.ok(await at("order").isHidden());
      if (width === 1280) {
        // A previous file must not supersede a newer paste after an async read.
        await page.evaluate(() => {
          const original = File.prototype.arrayBuffer;
          File.prototype.arrayBuffer = function () {
            File.prototype.arrayBuffer = original;
            return new Promise((resolve) => {
              window.finishTestRead = () => resolve(original.call(this));
            });
          };
        });
        await at("file").setInputFiles({
          name: "old.json",
          mimeType: "application/json",
          buffer: Buffer.from(SAMPLE),
        });
        await page.waitForFunction(() => !!window.finishTestRead);
        await paste(pair);
        await page.evaluate(async () => {
          window.finishTestRead();
          delete window.finishTestRead;
          await new Promise((resolve) => setTimeout(resolve, 70));
        });
        await check(get(pair, ...defaults));
      }
      await paste(pair);
      await check(get(pair, ...defaults));
      await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      assert.ok(await at("report").isHidden());
      assert.equal(await content("skuA"), "");
      assert.equal(await content("readings"), "");
      const kit = html.match(/const kit =\s*"([^"]*)"/)[1];
      if (kit) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-TwinBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px twinbell interaction checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
