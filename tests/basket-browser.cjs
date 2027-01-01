"use strict";
// Offline, actual DOM against tools.basket_choice.compare and measured Woo carts.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const file = resolve(process.argv[2] || resolve(root, "docs/basket.ko.html"));
const url = pathToFileURL(file).href;
const src = readFileSync(file, "utf8");
const csp = src
  .match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1]
  .split("; ");
for (const tag of ["script", "style"]) {
  const chunks = src.split("<" + tag + ">");
  assert.equal(chunks.length, 2);
  const sum = createHash("sha256")
    .update(chunks[1].split("</" + tag + ">")[0])
    .digest("base64");
  assert.ok(csp.includes(tag + "-src 'sha256-" + sum + "'"));
}
for (const rule of ["default-src", "connect-src", "base-uri", "form-action"])
  assert.ok(csp.includes(rule + " 'none'"));
const research = JSON.parse(
  readFileSync(resolve(root, "results/woo-zone-coupon.json"), "utf8"),
);
const rows = [];
for (const row of research.observations)
  for (const region of ["JP", "KR"]) {
    const carts = row.carts[region];
    for (const name of ["save10", "one"])
      if (carts[name]) {
        for (const choice of ["either", "required", "never"]) {
          for (const stale of [false, true]) {
            const terms = { ...row.public.zones[region] };
            if (stale) terms.before_coupon = !terms.before_coupon;
            const quotes = [];
            if (choice !== "required") quotes.push(carts.none);
            if (choice !== "never") quotes.push(carts[name]);
            rows.push({
              price: row.public.price,
              discount: carts[name].discount,
              sku: "UTC",
              terms,
              choice,
              limit: 100000,
              quotes,
            });
          }
        }
      }
  }
function reference(inputs) {
  return JSON.parse(
    execFileSync(
      "python3",
      [
        "-B",
        "-c",
        [
          "import json,sys",
          "from tools.basket_choice import compare",
          "def run(row):",
          "    try: return compare(row)",
          "    except ValueError: return None",
          "print(json.dumps([run(row) for row in json.load(sys.stdin)]))",
        ].join("\n"),
      ],
      { cwd: root, input: JSON.stringify(inputs), encoding: "utf8" },
    ),
  );
}
const answers = reference(rows);
async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: false,
    });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url) errors.push("External request");
    });
    const read = (id) => page.textContent("#" + id);
    const fit = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    const parse = async () => JSON.parse(await read("out"));
    for (const width of [360, 1280]) {
      await page.setViewportSize({ width, height: 940 });
      await page.goto(url);
      await fit();
      assert.equal((await parse()).coupon_effect_krw, 5000);
      const presetResults = [],
        presetRows = [];
      for (const id of ["default", "one", "stale", "required", "never"]) {
        await page.click("#" + id);
        const result = await parse();
        presetResults.push(result);
        presetRows.push(JSON.parse(await read("request")));
        assert.equal(await page.isVisible("#warn"), id === "stale");
        if (id === "stale") {
          assert.equal(result.estimated_choice, "use");
          assert.equal(result.confirmed_choice, "plain");
          await page.check("#manual");
          await page.fill("#useTotal", "90000");
          assert(await page.isVisible("#error"));
          assert.equal(await read("out"), "");
          await page.click("#sync");
          assert.equal((await parse()).verified.use, 90000);
        }
        if (id === "one") assert.equal(result.coupon_effect_krw, 14999);
        if (id === "required") assert.equal(result.on_target, false);
        if (id === "never")
          assert.deepEqual(Object.keys(result.verified), ["plain"]);
        await page.locator("#raw").evaluate((el) => {
          el.open = true;
        });
        await fit();
      }
      assert.deepEqual(reference(presetRows), presetResults);
      await page.click("#default");
      for (const [k, v] of [
        ["price", "0"],
        ["discount", "100000"],
        ["fee", "-20"],
        ["fee", "999999999"],
        ["minimum", "2.5"],
        ["limit", ""],
        ["limit", "100,000"],
        ["price", "<img src='http://127.0.0.1'>"],
      ]) {
        await page.fill("#" + k, v);
        assert(await page.isVisible("#error"));
        assert(!(await page.isVisible("#result")));
        assert.equal(await read("request"), "");
        await page.click("#default");
      }
      await page.selectOption("#choice", "required");
      await page.selectOption("#before", "before");
      assert.equal((await parse()).verified.use, 90000);
      await page.selectOption("#choice", "either");
      await page.check("#manual");
      await page.fill("#useFee", "10000");
      await page.fill("#useTotal", "100000");
      const tie = await parse();
      assert.equal(tie.confirmed_choice, "plain");
      assert.equal(tie.coupon_effect_krw, 0);
      await page.fill("#price", "999999999");
      await page.uncheck("#manual");
      await fit();
      const observed = await page.evaluate((inputs) => {
        const q = (id) => document.getElementById(id);
        const send = () =>
          q("price").dispatchEvent(new Event("input", { bubbles: true }));
        return inputs.map((row) => {
          const { price, choice, discount, terms, limit } = row;
          for (const [id, v] of Object.entries({
            price,
            discount,
            choice,
            limit,
            minimum: terms.minimum,
            fee: terms.fee,
            before: terms.before_coupon ? "before" : "after",
          }))
            q(id).value = v;
          q("manual").checked = true;
          for (const quote of row.quotes) {
            const key = quote.coupon_applied ? "use" : "plain";
            q(key + "Total").value = quote.total;
            q(key + "Fee").value = quote.shipping;
          }
          send();
          return [
            JSON.parse(q("request").textContent),
            JSON.parse(q("out").textContent),
            !q("warn").hidden,
          ];
        });
      }, rows);
      for (let i = 0; i < rows.length; i++) {
        assert.deepEqual(observed[i][0], rows[i]);
        assert.deepEqual(observed[i][1], answers[i]);
        assert.equal(
          observed[i][2],
          Object.keys(answers[i].verified).some(
            (k) => answers[i].verified[k] !== answers[i].estimate[k],
          ),
        );
      }
      await fit();
      assert.deepEqual(errors, []);
      console.log(
        width +
          " px, 5 presets and " +
          rows.length +
          " comparisons match Python, invalid inputs blocked",
      );
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
