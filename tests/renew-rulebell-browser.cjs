"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-rulebell.ko.html"),
  copy = process.env.OW_RULEBELL_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html.replace(/const observed =[\s\S]*?;\s*const LIMIT/, ""),
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const {
  SAMPLE,
  observed,
  DEFAULTS,
  parse,
  choose,
  variants,
  ALLOWED,
  makeDemo,
  field,
  alternatives,
  quantities,
  pairId,
  contrast,
  audit,
  MAX_CAP,
  MAX_PRICE,
  LIMIT,
  fromLimits,
} = runInNewContext(
  model +
    ";({SAMPLE,observed,DEFAULTS,parse,choose,variants,ALLOWED,makeDemo,field,alternatives,quantities,pairId,contrast,audit,MAX_CAP,MAX_PRICE,LIMIT,fromLimits})",
);
const clean = (x) => JSON.parse(JSON.stringify(x)),
  skus = ["OW-Q", "OW-S"],
  defaults = [2, 2, 4000, 388000],
  get = (text, ...request) => choose(text, skus, ...request),
  menu = (changes = {}) =>
    JSON.stringify({ ...JSON.parse(SAMPLE), ...changes }),
  demo = (name) => JSON.stringify(makeDemo(name)),
  unknown = demo("unknown");
assert.deepEqual(clean(DEFAULTS), { qty: [2, 2], shipping: 4000, cap: 388000 });
assert.deepEqual(clean(parse(SAMPLE)), {
  skus,
  units: [96000, 96000],
  allowed: ["11", "12", "21"],
});
assert.equal(field("cap", "150,000,000"), MAX_CAP);
assert.equal(field("shipping", "0"), 0);
for (const v of [
  "-1",
  "01",
  "00",
  "100,00",
  "3.0",
  "1e2",
  " 100",
  "+5",
  true,
  "150000001",
])
  assert.equal(field("cap", v), null);
assert.equal(field("shipping", "30,000,001"), null);
assert.equal(field("cap", "0"), null);
const policies = {
  two: () => true,
  q1: (a) => a === 1,
  s1: (a, b) => b === 1,
  sum3: (a, b) => a + b <= 3,
  one: (a, b) => a + b === 2,
  none: () => false,
};
for (const [name, policy] of Object.entries(policies))
  for (let i = 0; i < 4; i++) {
    const [a, b] = quantities(i);
    assert.equal(pairId(a, b), i);
    const total = 90501 * a + 72603 * b + 4001,
      enough = policy(a, b);
    for (const diff of [-1, 0, 1]) {
      const data = makeDemo(name);
      data.units = [90501, 72603];
      const report = variants(data, 4001, total + diff)[i];
      assert.deepEqual(clean(report), {
        total,
        enough,
        verdict: !enough ? "short" : diff < 0 ? "over" : "possible",
      });
    }
  }
assert.deepEqual(clean(get(unknown, ...defaults)), {
  total: null,
  enough: null,
  verdict: "review",
});
for (const [name, idx, cap, expected] of [
  ["sum3", 3, 388000, [1, 2]],
  ["q1", 3, 388000, [1]],
  ["s1", 1, 388000, [0]],
  ["sum3", 3, 196000, [0]],
  ["sum3", 3, 195999, []],
  ["unknown", 3, MAX_CAP, []],
  ["two", 3, MAX_CAP, []],
])
  assert.deepEqual(
    clean(alternatives(variants(makeDemo(name), 4000, cap), idx)),
    expected,
  );
const exact = SAMPLE.padEnd(LIMIT);
assert.equal(get(exact, ...defaults).verdict, "short");
const invalid = [
  "",
  "{}",
  "[]",
  "null",
  exact + " ",
  "\ufeff" + SAMPLE,
  SAMPLE + SAMPLE,
  SAMPLE.replace("{", '{"sk\\u0075s":[],'),
  SAMPLE.replace("{", '{"__proto__":true,'),
  ...[
    "0",
    "1.0",
    "3e2",
    "true",
    "null",
    "-1",
    "999999999999999999",
    "30000001",
    "010",
    '"96000"',
  ].map((v) => SAMPLE.replace("96000", v)),
  menu({ skus: ["a", "A"] }),
  menu({ skus: ["q", "<s>"] }),
  menu({ skus: ["a", "s".repeat(65)] }),
  menu({ units: [1] }),
  menu({ units: [null, null] }),
  menu({ allowed: null }),
  menu({ allowed: ["12", "11"] }),
  menu({ allowed: ["11", "11"] }),
  menu({ allowed: [11, 12] }),
  menu({ allowed: "11" }),
  menu({ extra: true }),
];
let valid = 0;
for (let mask = 0; mask < 16; mask++) {
  const allowed = ["11", "12", "21", "22"].filter((_, i) => mask & (1 << i));
  const text = menu({ allowed });
  if (
    !allowed.every(
      (pair) =>
        pair === "11" ||
        (allowed.includes("11") &&
          (pair !== "22" ||
            (allowed.includes("12") && allowed.includes("21")))),
    )
  )
    invalid.push(text);
  else {
    assert.deepEqual(clean(parse(text).allowed), allowed);
    valid++;
  }
}
assert.equal(valid, 6);
assert.equal(ALLOWED.length, 6);
for (const bad of invalid) assert.throws(() => parse(bad));
for (const args of [
  [0, 2, 4000, 1],
  [2, 3, 0, 1],
  [1, 2, -1, 100],
  [1, 1, 0, 0],
  [1, 1, 0, MAX_CAP + 1],
  [true, 2, 30, 100],
])
  assert.throws(() => get(SAMPLE, ...args));
assert.throws(() => choose(SAMPLE, [...skus].reverse(), ...defaults));
assert.throws(() => choose(SAMPLE, ["ow-q", "OW-S"], ...defaults));
assert.equal(fromLimits([null, 2], 1, 1), null);
const pair = [
  {
    api: [2, 2],
    html: [3, 3],
    seller: SAMPLE,
    cart: [196000, 292000, 292000, null],
  },
  {
    api: [2, 2],
    html: [3, 3],
    seller: demo("two"),
    cart: [196000, 292000, 292000, 388000],
  },
];
assert.equal(contrast(pair, 0, 3), 1);
assert.equal(contrast(pair, 0, 2), -1);
assert.equal(audit(pair).scores.api.falsePositive, 1);
assert.equal(audit(pair).scores.seller.hits, 7);
if (observed.length) {
  assert.deepEqual(clean(observed.map((s) => s.rule)), [
    "sum3",
    "two",
    "q1",
    "s1",
    "two",
    "two",
    "unknown",
  ]);
  for (const s of observed) {
    const options = variants(parse(s.seller), 4000, MAX_CAP);
    assert.equal(s.cart.length, 4);
    for (const [i, v] of options.entries()) {
      if (v.enough !== null) assert.equal(v.enough, s.cart[i] !== null);
      if (s.cart[i] !== null)
        assert.equal(
          s.cart[i],
          96000 * quantities(i).reduce((a, b) => a + b) + 4000,
        );
    }
  }
  assert.equal(contrast(observed, 0, 3), 1);
  const { scores, total, successes } = audit(observed);
  assert.equal(total, 28);
  assert.equal(successes, 16);
  assert.deepEqual(
    [
      scores.html.falsePositive,
      scores.api.falsePositive,
      scores.seller.falsePositive,
    ],
    [12, 8, 0],
  );
  assert.equal(scores.seller.withheldSuccess, 2);
  assert.equal(scores.seller.withheld, 4);
}
console.log(
  "RuleBell menu validation, all quantity pairs and " +
    observed.length +
    " WooCommerce captures verified",
);
if (process.argv.includes("--parity")) {
  const cli = (text, args = defaults, codes = skus) =>
    require("node:child_process").spawnSync(
      "python3",
      [
        "-I",
        "-B",
        "-S",
        path.resolve("tools/offerwatch_renew_twinbell_choices.py"),
        "choose",
        "-",
        ...codes,
        ...args.map(String),
      ],
      { input: text, encoding: "utf8", timeout: 5000 },
    );
  let n = 0;
  for (const text of [
    ...Object.keys(policies).map(demo),
    unknown,
    menu({ units: [1, MAX_PRICE] }),
    exact,
    ...observed.map((x) => x.seller),
  ]) {
    for (const req of [
      defaults,
      [1, 1, 4000, 195999],
      [1, 2, 0, MAX_CAP],
      [2, 1, 0, 1],
      [2, 2, MAX_PRICE, MAX_CAP],
    ]) {
      const result = cli(text, req);
      assert.equal(result.status, 0, result.stderr);
      assert.deepEqual(JSON.parse(result.stdout), clean(get(text, ...req)));
      n++;
    }
  }
  for (const bad of invalid) {
    const result = cli(bad);
    assert.equal(result.status, 1, bad.slice(0, 110));
    assert.match(result.stderr, /수량 조합/);
  }
  assert.equal(cli(SAMPLE, defaults, [...skus].reverse()).status, 1);
  console.log(
    n +
      " Python/JS values and " +
      (invalid.length + 1) +
      " invalid inputs matched",
  );
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 370, 371, 390, 430, 510, 511, 655, 656, 840, 841, 980, 981,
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
              "rulebell-" + label + "-" + width + ".png",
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

      const verdict = () => at("decision").getAttribute("data-verdict");
      const check = async (expected, i = 3) => {
        assert.equal(await verdict(), expected);
        assert.equal(await at("cell" + i).getAttribute("aria-pressed"), "true");
        assert.ok(await at("report").isVisible());
      };
      await check("short");
      assert.equal(await content("total"), "388,000원");
      await preview("start");
      assert.deepEqual(
        await at("variants").evaluate((container) => {
          const cards = Array.from(container.children);
          return [
            new Set(cards.map((c) => c.offsetTop)).size,
            new Set(cards.map((c) => c.offsetLeft)).size,
          ];
        }),
        [2, 2],
        "Two rows of two quantities",
      );
      assert.ok(
        await at("cell3").evaluate((node) => {
          const ink = getComputedStyle(node.querySelector("strong")).color;
          const description = getComputedStyle(
            node.querySelector("small"),
          ).color;
          const bg = getComputedStyle(node).backgroundColor;
          const lum = (rgb) =>
            rgb
              .match(/\d+/g)
              .map((n) => n / 255)
              .map((c) =>
                c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4),
              )
              .reduce((l, c, i) => l + c * [0.2126, 0.7152, 0.0722][i], 0);
          return [ink, description].every(
            (c) => (lum(bg) + 0.05) / (lum(c) + 0.05) >= 4.5,
          );
        }),
        "Readable selected quantity on light card",
      );
      assert.equal(await at("options").locator("button").count(), 2);
      assert.ok(await at("twinbell").isHidden());
      if (observed.length) {
        assert.match(
          await content("comparison"),
          /API 상한 각각 충족 · 실제 함께 담기 실패/,
        );
        assert.match(
          await content("readings"),
          /각각 충족.*각각 충족.*조합 불가.*담기 실패/s,
        );
        assert.ok(await at("study").isVisible());
        await at("study").locator("summary").click();
        assert.match(await content("basis"), /28건 중 16건 성공/);
        assert.equal(await at("results").locator(".score").count(), 4);
        for (const cells of await at("results")
          .locator(".score")
          .evaluateAll((rows) =>
            rows.slice(1).map((row) =>
              Array.from(row.children)
                .slice(1)
                .map((x) => Number(x.textContent)),
            ),
          )) {
          assert.equal(cells.length, 5);
          assert.equal(
            cells.reduce((a, b) => a + b),
            observed.length * 4,
          );
        }
        await fit();
        await at("counter").locator("button").click();
        await check("possible");
        assert.match(await content("readings"), /담기 성공/);
        await at("shipping").fill("0");
        await click("apply");
        assert.match(await content("qualification"), /배송비 0원/);
        assert.equal(await content("total"), "384,000원");
        assert.match(await content("readings"), /388,000원/);
        await click("reset");
        for (let i = 0; i < observed.length; i++) {
          const row = observed[i];
          await at("cases").locator("button").nth(i).click();
          await check(get(row.seller, ...defaults).verdict);
          if (i === 4) assert.match(await content("reason"), /공유/);
          if (i === 5) assert.match(await content("reason"), /선점/);
          if (width === 390 || width === 1280) {
            const values = variants(parse(row.seller), 4000, 388000);
            for (const [idx, value] of values.entries()) {
              await click("cell" + idx);
              await check(value.verdict, idx);
              assert.match(
                await content("readings"),
                row.cart[idx] === null ? /담기 실패/ : /담기 성공/,
              );
            }
          }
        }
        assert.ok(await at("limits").isHidden());
        await preview("review");
      } else assert.ok(await at("lab").isDisabled());
      await click("demo");
      assert.equal(await content("comparison"), "");
      await check("short");
      assert.ok(await at("study").isHidden());
      await at("options").locator("button[data-target='1']").press("Enter");
      await check("possible", 1);
      assert.equal(await content("total"), "292,000원");
      await click("below");
      await check("over", 1);
      await click("equal");
      await check("possible", 1);
      await click("reset");
      await check("short");
      for (const name of [...Object.keys(policies), "unknown"]) {
        await at("sandbox")
          .locator("button[data-rule='" + name + "']")
          .click();
        await check(get(demo(name), ...defaults).verdict);
        await fit();
      }
      await at("cap").fill("001");
      assert.ok(await at("report").isHidden());
      assert.ok(await at("cell1").isDisabled());
      await at("cap").press("Enter");
      assert.equal(await at("cap").getAttribute("aria-invalid"), "true");
      assert.match(await content("error"), /예산/);
      await click("reset");
      await click("start");
      assert.ok(await at("order").isHidden());
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "open",
      );
      await paste(SAMPLE);
      await check("short");
      assert.match(await content("readings"), /해당 없음.*확인 안 함/s);
      const privateValue = "Z".repeat(63) + "0";
      const huge = menu({
        skus: [privateValue, "S".repeat(64)],
        units: [MAX_PRICE, MAX_PRICE],
        allowed: ["11", "12", "21", "22"],
      });
      await upload(huge);
      await check("over");
      await at("shipping").fill("30000000");
      await at("cap").fill("150,000,000");
      await at("apply").press("Enter");
      await check("possible");
      assert.equal(await content("total"), "150,000,000원");
      await preview("local");
      await click("clear");
      assert.equal(await content("skuA"), "");
      assert.ok(await at("order").isHidden());
      await paste(menu({ skus: ["<img src=x>", "private-test"] }));
      assert.ok(await at("notice").isVisible());
      assert.doesNotMatch(
        await page.locator("body").innerText(),
        /private-test|private-doc/,
      );
      assert.equal(await page.locator("img").count(), 0);
      await upload(Buffer.from([255, 0, 128]));
      assert.ok(await at("order").isHidden());
      await upload(exact + " ");
      assert.ok(await at("order").isHidden());
      await upload(exact);
      await check("short");
      await upload(unknown);
      await check("review");
      await click("demo");
      await click("local");
      assert.ok(await at("order").isHidden());
      for (const key of ["rules", "format", "guide"])
        await at(key).locator("summary").press("Enter");
      assert.equal(await content("shape"), SAMPLE);
      assert.equal(await at("schema").locator("code").count(), 6);
      await fit();
      await paste(SAMPLE);
      await check("short");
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
        assert.equal(file.suggestedFilename(), "OfferWatch-RuleBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px rulebell interaction checks passed");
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
