"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-shelfbell.ko.html"),
  copy = process.env.OW_SHELFBELL_COPY || source,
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
  prepare,
  compare,
  assess,
  strictJSON,
  checkText,
  LIMIT,
  SOURCES,
} = runInNewContext(
  model +
    "\n;({SAMPLE,observed,prepare,compare,assess,strictJSON,checkText,LIMIT,SOURCES})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const { html: form, api, seller } = SAMPLE;
const report = (row, qty = 2) =>
  compare("OW-Q", qty, row.html, row.api, row.seller);
const sourceArgs = (qty = 2) => ["OW-Q", qty, form, api, seller];
const offline = compare(...sourceArgs());
assert.deepEqual(clean(offline), {
  html: { id: 71, unit: 96000, max: 3, state: "possible" },
  api: { id: 71, unit: 96000, max: 3, state: "possible" },
  seller: { id: null, unit: 96000, max: 1, state: "short" },
  verdict: "conflict",
});
assert.equal(compare(...sourceArgs(1)).verdict, "possible");
const product = JSON.parse(form.split('"')[1].replaceAll("&quot;", '"'))[0];
const service = JSON.parse(api);
const evidence = JSON.parse(seller);
const json = JSON.stringify;
const markup = (rows) =>
  "<form id='order' data-product_variations='" +
  json(rows).replaceAll("&", "&amp;").replaceAll("'", "&#039;") +
  "'></form>";
const item = (patch) => markup([{ ...product, ...patch }]);
const store = (patch) => json({ ...service, ...patch });
const stock = (patch) => json({ ...evidence, ...patch });
const unknown = json({ sku: "OW-Q", left: null, kind: "unknown", unit: null });
const none = stock({ left: 0, kind: "none" }),
  pair = stock({ left: 2, kind: "pair" });
const exploit =
  '<img src="https://invalid.invalid/hide" onerror="globalThis.unwanted=true"><script>globalThis.unwanted=true</script>';
const trap =
  exploit + item({ name: "NEVER-ECHO " + exploit, sku: "OW-Q" }) + exploit;
const inputs = [
  ...[SAMPLE, ...observed].map((row) => [row.html, row.api, row.seller]),
  [form, null, null],
  [null, api, null],
  [null, null, seller],
  [form, api, null],
  [null, api, seller],
  [form, null, seller],
  [trap, api, seller],
  [item({ max_qty: "" }), api, seller],
  [form, store({ id: 72 }), seller],
  [form, store({ sold_individually: true }), none],
  [form, api, unknown],
  [form, api, stock({ unit: 97000 })],
  [item({ is_in_stock: false }), store({ is_in_stock: false }), none],
  [item({ min_qty: 2 }), null, null],
  [
    null,
    store({ add_to_cart: { minimum: 1, multiple_of: 1, maximum: 2 } }),
    pair,
  ],
  [item({ max_qty: 1 }), api, none],
  [form, null, pair],
  [item({ max_qty: 0 }), store({ is_on_backorder: true }), seller],
  [
    item({ display_price: 30000000, variation_id: Number.MAX_SAFE_INTEGER }),
    null,
    null,
  ],
  [form, api.replace('"multiple_of":1', '"multiple_of":1.0'), seller],
  [markup([{ ...product, sku: "TWO" }, product]), null, null],
  [
    form.replaceAll("data-product_variations", "DATA-PRODUCT_VARIATIONS"),
    api,
    none,
  ],
];
for (const row of observed) {
  assert.ok(typeof row.label === "string" && row.label.length > 0);
  assert.ok(Array.isArray(row.cart) && row.cart.length === 2);
  for (const [i, cost] of row.cart.entries()) {
    assert.ok(cost === null || (Number.isSafeInteger(cost) && cost > 0));
    const out = report(row, i + 1);
    assert.equal(out.api.id, out.html.id);
    assert.equal(out.api.unit, out.html.unit);
  }
}
for (const [values, result] of [
  [[null, api, null], "possible"],
  [[form, api, none], "conflict"],
  [[form, api, unknown], "review"],
  [[form, api, pair], "possible"],
  [[form, store({ id: 72 }), seller], "review"],
  [[form, api, stock({ unit: 97000 })], "review"],
  [[null, null, seller], "short"],
  [[trap, api, seller], "conflict"],
])
  assert.equal(compare("OW-Q", 2, ...values).verdict, result);
for (const patch of [
  { max_qty: "" },
  { max_qty: "3" },
  { max_qty: true },
  { max_qty: 0 },
  { max_qty: 1000000 },
  { is_sold_individually: false },
  { backorders_allowed: true },
  { min_qty: 2 },
  { variation_is_active: false },
  { variation_is_visible: false },
  { is_purchasable: false },
]) {
  const out = compare("OW-Q", 2, item(patch));
  assert.equal(out.html.state, "unknown");
  assert.equal(out.html.max, null);
  assert.equal(out.verdict, "review");
}
for (const patch of [
  { sold_individually: true },
  { is_on_backorder: true },
  { is_in_stock: null },
  { add_to_cart: {} },
  { add_to_cart: { minimum: 1, multiple_of: 2, maximum: 3 } },
  { is_purchasable: 1 },
])
  assert.equal(compare("OW-Q", 2, null, store(patch)).api.state, "unknown");
assert.equal(
  compare("OW-Q", 2, item({ is_in_stock: false, is_purchasable: false })).html
    .max,
  0,
);
assert.equal(
  compare("OW-Q", 2, null, store({ is_in_stock: false })).api.state,
  "short",
);
assert.equal(
  compare("OW-Q", 2, null, api.replace('"multiple_of":1', '"multiple_of":1.0'))
    .verdict,
  "review",
);
const malformed = [
  [form + form, null, null],
  [form.replace("form", "div"), null, null],
  ["<!--" + form + "-->", null, null],
  ["<script>" + form + "</script>", null, null],
  [form.replaceAll("&quot;", "&amp;quot;"), null, null],
  [markup([product, product]), null, null],
  [markup([null, product]), null, null],
  ["<form data-product_variations='false'>", null, null],
  [item({ sku: "ow-q" }), null, null],
  [item({ display_price: "96000" }), null, null],
  [item({ variation_id: Number.MAX_SAFE_INTEGER + 1 }), null, null],
  [null, api.replace('"id":71', '"id":71.0'), null],
  [null, api.replace('"id":71', '"id":71,"\\u0069d":71'), null],
  [null, json([service]), null],
  [null, api.replace("KRW", "USD"), null],
  [null, api.replace('"96000"', "96000"), null],
  [null, api.replace('"96000"', '"096000"'), null],
  [null, api.replace("96000", "30000001"), null],
  [null, store({ sku: "OTHER" }), null],
  [null, null, stock({ left: 2 })],
  [null, null, stock({ unit: null })],
  [null, null, stock({ other: true })],
  [null, null, stock({ kind: "unknown" })],
  [null, null, stock({ left: true })],
  [null, null, "{}"],
  [null, null, null],
];
for (const values of malformed)
  assert.throws(() => compare("OW-Q", 2, ...values));
for (const q of [-1, 0, 1.5, 3, "1", true])
  assert.throws(() => compare("OW-Q", q, form));
for (const sku of ["", "-A", "OW Q", "OW/Q", "a".repeat(65)])
  assert.throws(() => compare(sku, 1, form));
for (const text of [
  '{"id":1,"id":1}',
  '{"__proto__":1,"__proto__":1}',
  "[1,]",
  '{"a":false,}',
  "[01]",
  "NaN",
  "[Infinity]",
  "[1.]",
  "[".repeat(70) + "]".repeat(70),
])
  assert.throws(() => strictJSON(text));
assert.equal(Object.getPrototypeOf(strictJSON('{"__proto__":true}')), null);
assert.equal(checkText("a".repeat(LIMIT)).length, LIMIT);
assert.throws(() => checkText("가".repeat(Math.ceil(LIMIT / 3))));
for (let price = 1; price <= 2; price++)
  for (let limit = 1; limit <= 4; limit++)
    for (let alt = 1; alt <= 4; alt++)
      for (let n = 0; n <= 2; n++)
        for (let count = 1; count <= 2; count++) {
          const out = compare(
            "OW-Q",
            count,
            item({ display_price: price, max_qty: limit }),
            store({
              add_to_cart: { minimum: 1, multiple_of: 1, maximum: alt },
              prices: { ...service.prices, price: String(price) },
            }),
            stock({ unit: 1, left: n, kind: ["none", "one", "pair"][n] }),
          );
          const state =
            price === 2
              ? "review"
              : Math.min(limit, alt, n) >= count
                ? "possible"
                : Math.max(limit, alt, n) < count
                  ? "short"
                  : "conflict";
          assert.equal(out.verdict, state);
        }
console.log(
  "ShelfBell 192 combinations, invalid inputs and " +
    observed.length +
    " store scenes passed",
);
if (process.argv.includes("--parity")) {
  const dir = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "ow-shelfbell-"),
  );
  const files = ["sample.html", "api.json", "seller.json"].map((x) =>
    path.join(dir, x),
  );
  try {
    let n = 0;
    function cli(values, qty) {
      const paths = values.map((text, i) => {
        if (text === null) return "-";
        fs.writeFileSync(files[i], text);
        return files[i];
      });
      return require("node:child_process").spawnSync(
        "python3",
        [
          "-I",
          "-B",
          "-S",
          path.resolve("tools/offerwatch_renew_shelfbell_compare.py"),
          "OW-Q",
          String(qty),
          ...paths,
        ],
        { encoding: "utf8", timeout: 5000 },
      );
    }
    for (const values of inputs)
      for (const qty of [1, 2]) {
        const expected = cli(values, qty);
        assert.equal(expected.status, 0, expected.stderr);
        assert.deepEqual(
          clean(compare("OW-Q", qty, ...values)),
          JSON.parse(expected.stdout),
        );
        n++;
      }
    for (const values of malformed) {
      const bad = cli(values, 2);
      assert.equal(bad.status, 1);
      assert.match(bad.stderr, /입력 확인/);
    }
    console.log(
      n + " Python/JS reports and " + malformed.length + " rejections matched",
    );
  } finally {
    for (const f of files) fs.rmSync(f, { force: true });
    fs.rmdirSync(dir);
  }
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 375, 390, 391, 430, 550, 551, 760, 761, 960, 961, 1280,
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
              "shelfbell-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const paste = async (k, value) => {
        const denied = await at(k + "Paste").evaluate((node, text) => {
          const clip = new DataTransfer();
          clip.setData("text/plain", text);
          const event = new ClipboardEvent("paste", {
            clipboardData: clip,
            cancelable: true,
            bubbles: true,
          });
          return !node.dispatchEvent(event);
        }, value);
        assert.ok(denied);
        assert.equal(await at(k + "Paste").inputValue(), "");
      };
      const upload = async (k, bytes) => {
        await at(k + "File").setInputFiles({
          name: "private-doc.txt",
          mimeType: "text/plain",
          buffer: Buffer.from(bytes),
        });
        await page.waitForFunction(
          (id) =>
            ["valid", "invalid"].includes(
              document.getElementById(id + "Slot").dataset.mode,
            ),
          k,
        );
      };
      const apply = async (state) => {
        await at("attest").check();
        await click("apply");
        assert.equal(await at("result").getAttribute("data-verdict"), state);
        assert.ok(await at("report").isVisible());
      };
      assert.equal(await at("result").getAttribute("data-verdict"), "conflict");
      assert.ok(await at("unitbell").isHidden());
      await preview("start");
      if (observed.length) {
        assert.equal(observed.length, 5);
        assert.match(
          await content("mismatches"),
          /HTML 3회, Store API 2회, 판매자 근거 0회/,
        );
        await page.locator("#across summary").click();
        await click("one");
        assert.match(
          await content("mismatches"),
          /HTML 2회, Store API 2회, 판매자 근거 0회/,
        );
        assert.match(await content("cart"), /담기 실패/);
        for (let i = 0; i < observed.length; i++) {
          await at("cases").locator("button").nth(i).click();
          for (const n of [1, 2]) {
            await click(n === 1 ? "one" : "two");
            assert.equal(
              await at("result").getAttribute("data-verdict"),
              report(observed[i], n).verdict,
            );
            const cost = observed[i].cart[n - 1];
            assert.ok(
              (await content("cart")).includes(
                cost === null
                  ? "담기 실패"
                  : cost.toLocaleString("ko-KR") + "원",
              ),
            );
          }
        }
      } else {
        await click("one");
        assert.equal(
          await at("result").getAttribute("data-verdict"),
          "possible",
        );
      }
      await click("local");
      assert.ok(await at("report").isHidden());
      await paste("api", api);
      await click("apply");
      assert.ok(await at("report").isHidden());
      await apply("possible");
      assert.ok(await at("across").isHidden());
      assert.equal(await content("mismatches"), "");
      assert.match(await content("sellerCard"), /미입력/);
      assert.match(await content("cart"), /확인하지 않음/);
      await upload("seller", seller);
      assert.ok(await at("report").isHidden());
      await paste("html", trap);
      await apply("conflict");
      assert.match(await content("htmlCard"), /3개/);
      assert.match(await content("sellerCard"), /1개/);
      assert.equal(await page.evaluate(() => window.unwanted), undefined);
      assert.ok(!(await page.content()).includes("NEVER-ECHO"));
      assert.ok(!(await page.content()).includes("private-doc.txt"));
      await preview("local");
      await click("one");
      assert.equal(await at("result").getAttribute("data-verdict"), "possible");
      await click("two");
      await paste("seller", unknown);
      await apply("review");
      await click("sellerClear");
      await paste("api", store({ id: 1234 }));
      await apply("review");
      assert.match(await content("reason"), /옵션 ID/);
      await at("sku").fill("OTHER");
      await at("attest").check();
      await at("sku").press("Enter");
      assert.ok(await at("report").isHidden());
      assert.match(await content("notice"), /SKU/);
      await click("clear");
      await upload("html", form);
      await apply("possible");
      await paste("html", form + form);
      await click("apply");
      assert.ok(await at("report").isHidden());
      assert.equal(await content("sources"), "");
      if ([320, 390, 1280].includes(width)) {
        await upload("seller", Buffer.from([255]));
        assert.equal(
          await at("sellerSlot").getAttribute("data-mode"),
          "invalid",
        );
        await upload("api", Buffer.alloc(LIMIT + 1));
        assert.equal(await at("apiSlot").getAttribute("data-mode"), "invalid");
        await click("clear");
        await upload("seller", none);
        await apply("short");
        await paste("seller", stock({ unit: 30000000, left: 2, kind: "pair" }));
        await paste(
          "html",
          item({
            variation_id: Number.MAX_SAFE_INTEGER,
            max_qty: 999999,
            display_price: 30000000,
          }),
        );
        await apply("possible");
        for (const id of ["public", "merchant", "rules"])
          await at(id).locator("summary").click();
        await fit();
      }
      await click("lab");
      assert.ok(await at("workspace").isHidden());
      await click("start");
      assert.ok(await at("report").isHidden());
      for (const k of SOURCES)
        assert.equal(await at(k + "Slot").getAttribute("data-mode"), "empty");
      await paste("api", api);
      await apply("possible");
      await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      assert.ok(await at("report").isHidden());
      assert.equal(await content("sources"), "");
      const kit = html.match(/const kit =\s*"([^"]*)"/)[1];
      if (kit) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-ShelfBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px shelfbell interaction checks passed");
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
