"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-lotbell.ko.html"),
  copy = process.env.OW_LOTBELL_COPY || source,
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
  makeDemo,
  field,
  quantities,
  pairId,
  contrast,
  audit,
  MAX_CAP,
  MAX_PRICE,
  LIMIT,
  fromLimits,
  tradeoffs,
  downward,
  discrepancy,
  priceCheck,
  exportMenu,
  cartCheck,
} = runInNewContext(
  model +
    ";({SAMPLE,observed,DEFAULTS,parse,choose,variants,makeDemo,field,quantities,pairId,contrast,audit,MAX_CAP,MAX_PRICE,LIMIT,fromLimits,tradeoffs,downward,discrepancy,priceCheck,exportMenu,cartCheck})",
);
const clean = (x) => JSON.parse(JSON.stringify(x)),
  skus = ["OW-Q", "OW-S"],
  defaults = [2, 1, 4000, 292000],
  get = (text, ...request) => choose(text, skus, ...request),
  menu = (changes = {}) =>
    JSON.stringify({ ...JSON.parse(SAMPLE), ...changes }),
  demo = (name) => JSON.stringify(makeDemo(name)),
  unknown = demo("other");
assert.deepEqual(clean(DEFAULTS), { qty: [2, 1], shipping: 4000, cap: 292000 });
assert.deepEqual(clean(parse(SAMPLE)), {
  format: "OfferWatch-Lot-1",
  skus,
  units: [96000, 96000],
  allowed: ["11", "22"],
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
  open: () => true,
  cap3: (a, b) => a + b <= 3,
  min3: (a, b) => a + b >= 3,
  even: (a, b) => (a + b) % 2 === 0,
  triple: (a, b) => a + b === 3,
  four: (a, b) => a + b === 4,
  each2: (a, b) => a === 2 && b === 2,
  each1: (a, b) => a === 1 && b === 1,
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

const pattern = variants(makeDemo("even"), 4000, 292000);
assert.deepEqual(clean(tradeoffs(pattern, 2)), [
  { index: 0, kind: "decrease", delta: -96000, fits: true },
  { index: 3, kind: "increase", delta: 96000, fits: false },
]);
assert.deepEqual(
  clean(tradeoffs(variants(makeDemo("other"), 0, MAX_CAP), 2)),
  [],
);
const prior = 295000;
assert.deepEqual(clean(priceCheck(pattern[2], prior)), {
  savings: 3000,
  state: "short",
});
assert.equal(priceCheck(pattern[3], 500000).state, "over");
assert.equal(priceCheck(get(unknown, ...defaults), prior).state, "review");
const exactRequest = get(demo("open"), ...defaults);
for (const [n, state] of [
  [null, "missing"],
  [0, "missing"],
  [292000, "same"],
  [291999, "higher"],
  [292001, "lower"],
])
  assert.equal(priceCheck(exactRequest, n).state, state);
assert.deepEqual(clean(downward(null)), null);
assert.deepEqual(clean(downward(["12", "21"])), ["11", "12", "21"]);
assert.throws(() => exportMenu(parse(unknown), []));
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
  menu({ format: "OfferWatch-Lot-2" }),
  menu({ format: undefined }),
  menu({ format: null }),
  menu({ allowed: ["12", "01"] }),
  menu({ allowed: ["23"] }),
  menu({ allowed: [null] }),
  menu({ allowed: [["11"]] }),
  menu({ allowed: ["11", "12", "22", "21"] }),
  menu({ allowed: ["11", "12", "21", "22", "22"] }),
  menu({ allowed: null, units: [null, 1] }),
];

const pairs = ["11", "12", "21", "22"];
const selections = Array.from({ length: 16 }, (_, mask) =>
  pairs.filter((_, i) => (mask & (1 << i)) !== 0),
);
for (const allowed of selections) {
  const text = menu({ allowed }),
    data = parse(text);
  assert.deepEqual(clean(data.allowed), allowed);
  assert.equal(exportMenu(data, allowed), text);
  const inferred = downward(allowed);
  for (const [i, code] of pairs.entries()) {
    const [a, b] = quantities(i);
    const result = get(text, a, b, 0, MAX_CAP);
    assert.equal(result.enough, allowed.includes(code));
    assert.equal(
      inferred.includes(code),
      allowed.some((other) => a <= Number(other[0]) && b <= Number(other[1])),
    );
  }
  for (const to of selections) {
    const result = discrepancy(to, allowed);
    assert.deepEqual(
      clean(result.extra),
      pairs.filter((c) => to.includes(c) && !allowed.includes(c)),
    );
    assert.deepEqual(
      clean(result.missing),
      pairs.filter((c) => !to.includes(c) && allowed.includes(c)),
    );
    assert.deepEqual(clean(parse(exportMenu(data, to)).allowed), to);
  }
}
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

const paired = [
  {
    api: [2, 2],
    html: [4, 4],
    seller: SAMPLE,
    cart: [196000, null, null, 388000],
  },
  {
    api: [2, 2],
    html: [4, 4],
    seller: demo("open"),
    cart: [196000, 292000, 292000, 388000],
  },
];
assert.equal(contrast(paired, 0, 2), 1);
assert.equal(contrast(paired, 0, 3), -1);
assert.equal(audit(paired).scores.inferred.falsePositive, 2);
assert.equal(audit(paired).scores.seller.hits, 6);
const checks = ["196000", "X", "x", "388,000"];
assert.equal(cartCheck(parse(SAMPLE), 4000, checks).next, "shadow");
assert.equal(cartCheck(parse(unknown), 4000, checks).next, "review");
assert.equal(
  cartCheck(parse(SAMPLE), 4000, ["", "X", "X", "388000"]).next,
  "review",
);
assert.deepEqual(
  clean(
    cartCheck(parse(SAMPLE), 4000, ["4000", "4000", "0", "150000001"]).invalid,
  ),
  [0, 1, 2, 3],
);
assert.deepEqual(
  clean(
    cartCheck(parse(SAMPLE), 4000, ["X", "292000", "X", "388001"]).differences,
  ),
  [
    ["11", "false"],
    ["12", "miss"],
    ["22", "total"],
  ],
);
if (observed.length) {
  assert.equal(observed.length, 9);
  assert.equal(observed[0].rule, "even");
  assert.equal(observed[1].rule, "open");
  assert.deepEqual(
    clean(observed.map((s) => s.rule)).sort(),
    [...Object.keys(policies), "other"].sort(),
  );
  for (const row of observed) {
    const options = variants(parse(row.seller), 4000, MAX_CAP);
    assert.deepEqual(clean(parse(row.seller)), clean(makeDemo(row.rule)));
    assert.equal(row.cart.length, 4);
    for (const [i, v] of options.entries()) {
      const [a, b] = quantities(i);
      const allowed = row.rule === "other" ? a === 1 : policies[row.rule](a, b);
      assert.equal(row.cart[i], allowed ? (a + b) * 96000 + 4000 : null);
      if (v.enough !== null) assert.equal(v.enough, allowed);
    }
  }
  assert.equal(contrast(observed, 0, 2), 1);
  const { total, successes, scores } = audit(observed);
  assert.equal(total, 36);
  assert.equal(successes, 19);
  assert.equal(scores.seller.falsePositive, 0);
  assert.equal(scores.seller.falseNegative, 0);
  assert.equal(scores.seller.withheld, 4);
  assert.equal(scores.seller.withheldSuccess, 2);
  assert.equal(scores.html.falsePositive, 17);
  assert.equal(scores.api.falsePositive, 17);
  for (const score of Object.values(scores)) {
    assert.equal(
      score.hits + score.falseNegative + score.withheldSuccess,
      successes,
    );
    assert.equal(
      score.hits +
        score.falsePositive +
        score.falseNegative +
        score.correctNegative +
        score.withheld,
      total,
    );
  }
  assert.equal(scores.inferred.falsePositive, 10);
}
console.log(
  "LotBell menu validation, all quantity pairs and " +
    observed.length +
    " WooCommerce captures verified",
);
if (process.argv.includes("--parity")) {
  const call = (action, data, params = []) => {
    const output = require("node:child_process").spawnSync(
      "python3",
      [
        "-I",
        "-B",
        "-S",
        path.resolve("tools/offerwatch_renew_lotbell.py"),
        action,
        "-",
        ...skus,
        ...params,
      ],
      { input: JSON.stringify(data), encoding: "utf8", timeout: 5000 },
    );
    assert.equal(output.status, 0, output.stderr);
    return JSON.parse(output.stdout);
  };
  const rules = {
    even: [2, 4, 2],
    open: [1, 4, 1],
    triple: [3, 3, 1],
    cap3: [1, 3, 1],
    min3: [3, 4, 1],
    four: [4, 4, 1],
    each2: [2, 2, 1],
    each1: [1, 1, 1],
    other: [1, 4, 1],
  };
  for (const [
    name,
    [min_quantity, max_quantity, group_of_quantity],
  ] of Object.entries(rules)) {
    const local = {
      product:
        name === "other"
          ? null
          : {
              id: 1,
              type: "variable",
              variations: [2, 3],
              min_quantity,
              max_quantity,
              group_of_quantity,
              combine_variations: name.startsWith("each") ? "no" : "yes",
            },
      variations: skus.map((sku, i) => ({ id: 2 + i, parent_id: 1, sku })),
      stock: {
        relation: "shared",
        items: skus.map((sku) => ({ sku, unit: 96000, left: 4 })),
      },
    };
    const table = call("publish", local);
    assert.deepEqual(table, clean(makeDemo(name)));
    for (const values of [checks, ["X", "292000", "X", "388001"]]) {
      const carts = Object.fromEntries(
        pairs.map((code, i) => [
          code,
          values[i].toUpperCase() === "X" ? null : field("cap", values[i]),
        ]),
      );
      const { next, eligible, differences } = cartCheck(table, 4000, values);
      assert.deepEqual(
        clean({ next, eligible, differences }),
        call("audit", { local, checks: carts }, ["4000"]),
      );
    }
  }
  console.log(
    "9 merchant publications and 18 independent cart comparisons matched",
  );
  const cli = (text, args = defaults, codes = skus) =>
    require("node:child_process").spawnSync(
      "python3",
      [
        "-I",
        "-B",
        "-S",
        path.resolve("tools/offerwatch_renew_lotbell.py"),
        "choose",
        "-",
        ...codes,
        ...args.map(String),
      ],
      { input: text, encoding: "utf8", timeout: 5000 },
    );
  let n = 0;
  for (const text of [
    ...selections.map((allowed) => menu({ allowed })),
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
    assert.match(result.stderr, /조합표/);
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
              "lotbell-" + label + "-" + width + ".png",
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
      const check = async (expected, i = 2) => {
        assert.equal(await verdict(), expected);
        assert.equal(await at("cell" + i).getAttribute("aria-pressed"), "true");
        assert.ok(await at("report").isVisible());
      };
      await check("short");
      assert.equal(await content("total"), "292,000원");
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
        await at("cell2").evaluate((node) => {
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
      assert.ok(await at("rulebell").isHidden());

      const price = () => at("drop").getAttribute("data-state");
      assert.equal(await price(), "short");
      assert.equal(await at("past").inputValue(), "295,000");
      assert.match(await content("change"), /3,000원/);
      await click("flip");
      await check("possible");
      assert.equal(await content("total"), "292,000원");
      assert.equal(await price(), "lower");
      await at("past").fill("292000");
      assert.equal(await price(), "same");
      assert.match(await content("advice"), /주문 제한/);
      await at("past").fill("0");
      assert.equal(await price(), "missing");
      assert.equal(await at("past").getAttribute("aria-invalid"), "true");
      await at("past").fill("292000");
      await click("flip");
      await check("short");
      assert.equal(await at("past").inputValue(), "292000");
      assert.match(await content("transition"), /292,000원 그대로/);
      assert.equal(await content("normalized"), SAMPLE);
      await click("infer");
      assert.equal(await content("normalized"), demo("open"));
      await check("short");
      assert.match(await content("editSummary"), /2건/);
      await at("checks").locator("[data-code='12']").press("Enter");
      assert.deepEqual(JSON.parse(await content("normalized")).allowed, [
        "11",
        "21",
        "22",
      ]);
      await at("exporter").locator("summary").click();
      await preview("draft");
      if (width === 390 || width === 1280) {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          click("export"),
        ]);
        assert.equal(download.suggestedFilename(), "menu-draft.json");
        assert.equal(
          fs.readFileSync(await download.path(), "utf8"),
          (await content("normalized")) + "\n",
        );
      }
      await click("restore");
      assert.equal(await content("normalized"), SAMPLE);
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
        assert.match(await content("basis"), /36건 중 19건 성공/);
        assert.equal(await at("results").locator(".score").count(), 5);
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
        assert.equal(await content("total"), "288,000원");
        assert.match(await content("readings"), /292,000원/);
        await click("reset");
        let retained = pairId(...DEFAULTS.qty);
        for (let i = 0; i < observed.length; i++) {
          const row = observed[i];
          await at("cases").locator("button").nth(i).click();
          await check(
            get(row.seller, ...quantities(retained), 4000, 292000).verdict,
            retained,
          );
          if (width === 390 || width === 1280) {
            const values = variants(parse(row.seller), 4000, 292000);
            for (const [idx, value] of values.entries()) {
              await click("cell" + idx);
              retained = idx;
              await check(value.verdict, idx);
              assert.match(
                await content("readings"),
                row.cart[idx] === null ? /담기 실패/ : /담기 성공/,
              );
            }
          }
        }
        assert.ok(await at("limits").isHidden());
        assert.ok(await at("draft").isHidden());
        assert.equal(await content("normalized"), "");
        await preview("review");
      } else assert.ok(await at("lab").isDisabled());
      await click("demo");
      assert.equal(await content("comparison"), "");
      await check("short");
      assert.ok(await at("study").isHidden());
      await at("options").locator("button[data-target='3']").press("Enter");
      await check("over", 3);
      assert.equal(await content("total"), "388,000원");
      await click("equal");
      await check("possible", 3);
      await click("below");
      await check("over", 3);
      await click("reset");
      await check("short");
      for (const name of [...Object.keys(policies), "other"]) {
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

      assert.equal(await at("past").inputValue(), "");
      assert.ok(await at("bridge").isHidden());
      await click("cell0");
      await check("possible", 0);
      assert.equal(await price(), "missing");
      await at("past").fill("196001");
      assert.equal(await price(), "lower");
      await at("manual").locator("summary").click();
      await at("actual11").fill("196000");
      assert.equal(await price(), "review");
      for (const [i, code] of pairs.entries())
        await at("actual" + code).fill(checks[i]);
      assert.equal(await price(), "lower");
      assert.equal(await at("manual").getAttribute("data-result"), "shadow");
      await at("actual12").fill("292000");
      assert.equal(await price(), "review");
      assert.match(await content("matchNote"), /반영 중단/);
      assert.equal(await content("normalized"), SAMPLE);
      await fit();
      await click("cell2");
      assert.equal(await at("past").inputValue(), "");
      const privateValue = "Z".repeat(63) + "0";
      const huge = menu({
        skus: [privateValue, "S".repeat(64)],
        units: [MAX_PRICE, MAX_PRICE],
        allowed: ["11", "12", "21", "22"],
      });
      await upload(huge);
      await check("over");
      assert.equal(await at("actual11").inputValue(), "");
      await at("shipping").fill("30000000");
      await at("cap").fill("150,000,000");
      await at("apply").press("Enter");
      await check("possible");
      await click("cell3");
      await check("possible", 3);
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
      assert.match(await content("guide"), /lot.py publish/);
      await fit();
      await paste(SAMPLE);
      await check("short");
      await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      assert.ok(await at("report").isHidden());
      assert.equal(await content("skuA"), "");
      assert.equal(await content("readings"), "");
      assert.equal(await content("normalized"), "");
      assert.equal(await at("past").inputValue(), "");
      const kit = html.match(/const kit =\s*"([^"]*)"/)[1];
      if (kit) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-LotBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px lotbell interaction checks passed");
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
