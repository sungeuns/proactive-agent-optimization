"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const src = path.resolve(__dirname, "../docs/renew-offercheck.ko.html"),
  copy = process.env.OW_OFFERCHECK_COPY || src,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(src, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<link\s|<[^>]+ src=/,
);
assert.deepEqual(
  [...html.matchAll(/href="([^"]+)"/g)].map((x) => x[1]),
  ["renew-dailywatch.ko.html"],
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
function extract(text, names) {
  return runInNewContext(
    text.match(/<script id="model">([\s\S]*?)<\/script>/)[1] +
      "\n;({" +
      names +
      "})",
  );
}
const { PRESETS, evaluate, exportCsv } = extract(
  html,
  "PRESETS,evaluate,exportCsv",
);
const { parse, compare } = extract(
  fs.readFileSync(
    path.resolve(__dirname, "../docs/renew-dailywatch.ko.html"),
    "utf8",
  ),
  "parse,compare",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
function test(state, total, ...args) {
  assert.deepEqual(clean(evaluate(...args)), { state, total });
}
const base = PRESETS[0].slice(1);
assert.deepEqual(clean(base), [
  "Buy 2 item(s) for $16.50",
  "$16.5任揀2件",
  "$16.5任拣2件",
]);
for (const [i, expect] of [
  ["review", 1650],
  ["review", 1600],
  ["conflict", null],
  ["hold", null],
].entries())
  test(...expect, 950, ...PRESETS[i].slice(1));
let cases = 0;
for (const en of ["Buy 2 item(s) for $", "Buy 2 at $", "2 for $", "2 For $"])
  for (const t of ["$N任揀2件", "買2件$N", "買2件只需$N"])
    for (const s of ["$N任拣2件", "买2件$N", "买2件只需$N"])
      for (const n of [
        "0",
        "0.0",
        "0.00",
        "0.01",
        "9.5",
        "9.51",
        "16.50",
        "19",
        "19.0",
        "19.01",
        "99999999.99",
        "100000000",
        "1.",
        "01",
        "1.234",
        "-1",
        "1e0",
        " .5",
        "１６",
        "1 ",
        "1\n",
        "1.0\r\n",
        "",
      ]) {
        const valid = ["9.51", "16.50", "19", "19.0"].includes(n);
        const range = ["0.01", "9.5", "19.01", "99999999.99"].includes(n);
        test(
          valid ? "review" : range ? "range" : "hold",
          valid ? Math.round(Number(n) * 100) : null,
          950,
          en + n,
          t.replace("N", n),
          s.replace("N", n),
        );
        cases++;
      }
for (const n of [true, 0, NaN, 1000000001, 1.2, "950", null])
  test("hold", null, n, ...base);
for (let i = 0; i < 3; i++) {
  for (const bad of [
    null,
    undefined,
    [],
    0,
    "",
    base[i] + "\n",
    " " + base[i],
    base[i] + " ",
    "x".repeat(257),
    "會員",
    base[i] + "/1",
  ]) {
    const all = [...base];
    all[i] = bad;
    test("hold", null, 950, ...all);
  }
}
test("conflict", null, 950, "Buy 2 to save $16.50", base[1], base[2]);
test("conflict", null, 950, "Buy 2 at $20", base[1], base[2]);
test("hold", null, 950, "Buy 2 at $20", base[1], "");
for (const [n, expected] of [
  ["0.01", 1899],
  ["9.49", 951],
  ["9.5", null],
  ["20", null],
])
  test(
    expected ? "review" : "range",
    expected,
    950,
    "Buy 2 to save $" + n,
    "買2件慳$" + n,
    "买2件悭$" + n,
  );
test(
  "review",
  2000000000,
  1000000000,
  "2 for $20000000",
  "買2件$20000000",
  "买2件$20000000",
);
const expected = [
  "day,shop,sku,price_minor,two_minor",
  "2026-12-01,Demo,A,950,1900",
  "2026-12-01,Demo,B,2390,",
  "2026-12-02,Demo,A,950,1650",
  "2026-12-02,Demo,B,2390,",
  "",
].join("\n");
assert.equal(exportCsv(950, 2390, 1650), expected);
for (const bad of [null, 950, 1901, "1500", false])
  assert.equal(exportCsv(950, 2390, bad), null);
const trial = compare(parse(expected), 4075, 0, 1);
assert.equal(trial.history, 1);
assert.equal(trial.html, 1);
assert.equal(trial.timeline[1].total, 4040);
console.log(
  "OfferCheck " +
    cases +
    " syntax cases plus translation, boundaries and DailyWatch import passed",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    const sibling = new URL("renew-dailywatch.ko.html", url).href;
    for (const width of [
      320, 355, 356, 375, 390, 420, 421, 590, 740, 741, 820, 920, 921, 1070,
      1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [],
        downloads = [];
      page.setDefaultTimeout(4000);
      page.on("request", (r) => {
        if (
          r.url() !== url &&
          r.url() !== sibling &&
          !r.url().startsWith("blob:")
        )
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("download", (f) => downloads.push(f));
      await page.goto(url);
      const at = (id) => page.locator("#" + id),
        content = (id) => at(id).textContent(),
        choose = (k) => at("presets").locator("button").nth(k).click(),
        state = () => at("receipt").getAttribute("data-state");
      const fit = async (label) => {
        const issue = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,pre,div,small,b,span,h1,h2,h3,strong,footer,details,summary,dl,dd,dt,aside",
            ),
          )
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
            ]),
        );
        assert.deepEqual(
          issue,
          [],
          width + "px overflow " + JSON.stringify(issue),
        );
        if (
          label &&
          process.env.OW_PREVIEW &&
          [320, 390, 1280].includes(width)
        ) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "offercheck-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      assert.equal(await state(), "review");
      assert.equal(await content("csv"), expected);
      assert.equal(await content("total"), "HK$40.40");
      assert.ok(await at("save").isDisabled());
      await fit("start");
      await at("accept").press("Space");
      assert.ok(await at("save").isEnabled());
      await at("cap").fill("4000");
      assert.ok(await at("save").isDisabled());
      assert.match(await content("heading"), /초과/);
      await at("accept").check();
      await at("other").fill("0");
      assert.ok(await at("accept").isDisabled());
      assert.equal(await state(), "hold");
      await choose(1);
      assert.equal(await content("two"), "HK$16.00");
      await choose(2);
      assert.equal(await state(), "conflict");
      assert.ok(await at("accept").isDisabled());
      assert.doesNotMatch(await content("csv"), /Demo/);
      await choose(3);
      assert.equal(await state(), "hold");
      await at("guide").locator("summary").click();
      await fit("hold");
      await choose(0);
      await at("unit").fill("1650");
      assert.equal(await state(), "range");
      await at("en").fill("<img src=x>");
      assert.equal(await page.locator("img").count(), 0);
      await choose(0);
      await at("hant").fill(base[1] + "\n");
      assert.equal(await state(), "hold");
      await choose(0);
      assert.equal(downloads.length, 0);
      if ([320, 390, 1280].includes(width)) {
        await at("accept").check();
        await at("en").evaluate((x) => {
          x.value = "";
        });
        await at("save").click();
        assert.equal(await state(), "hold");
        assert.equal(downloads.length, 0);
        await choose(0);
        await at("accept").check();
        const downloaded = page.waitForEvent("download");
        await at("save").click();
        const file = await downloaded;
        assert.equal(file.suggestedFilename(), "OfferCheck-Demo.csv");
        assert.equal(fs.readFileSync(await file.path(), "utf8"), expected);
        assert.equal(downloads.length, 1);
        const buffer = fs.readFileSync(await file.path());
        await page.getByRole("link", { name: /DailyWatch/ }).click();
        await page.waitForURL(sibling);
        await at("open").click();
        await at("file").setInputFiles({
          name: file.suggestedFilename(),
          mimeType: "text/csv",
          buffer,
        });
        await page.waitForFunction(
          (s) => document.getElementById("csv").value === s,
          expected,
        );
        await at("apply").click();
        await at("cap").fill("4075");
        await at("fee").fill("0");
        await at("periods").locator("button").first().click();
        assert.match(await content("historyValue"), /1건 · 100%/);
        assert.match(await content("focusDay"), /2026-12-02/);
        assert.match(await content("equation"), /4,040/);
        await fit("dailywatch");
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px OfferCheck passed");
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
