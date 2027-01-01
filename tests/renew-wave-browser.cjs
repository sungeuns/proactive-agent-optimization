"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-wave.ko.html");
const copy = process.env.OW_WAVE_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, run, example, csv } = runInNewContext(
  model + "\n;({parse,run,example,csv})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));

const goals = {
  default: [2, 1, 1],
  clean: [4, 0, 0],
  late: [3, 1, 0],
  short: [3, 0, 1],
};
const text = csv(example());
for (const mode in goals) {
  const rows = example(mode),
    original = clean(rows);
  const v = run(rows);
  assert.deepEqual([v.match, v.stockErrors, v.priceErrors], goals[mode]);
  assert.equal(v.blocked, mode !== "clean");
  assert.deepEqual(clean(rows), original);
  assert.deepEqual(clean(parse(csv(rows))), original);
}
assert.deepEqual(clean(run(example()).examples), ["OW-B", "OW-C"]);
assert.equal(
  csv(
    parse(
      "\ufeff" +
        text
          .replace(/\n/g, "\r\n")
          .replace("OW-A", '"OW-A"')
          .replaceAll(",0,\r", ',0,""\r'),
    ),
  ),
  text,
);
assert.equal(csv(parse(text.trimEnd())), text);
const hostile = text.replace("OW-B", '<img src="https://invalid.invalid/">');
const wrong = [
  hostile,
  "",
  text + "\n",
  text + text,
  text.slice(0, text.indexOf("OW-D")),
  text.replace("OW-A", "=1+1"),
  text.replace("OW-B", "ow-a"),
  text.replace("OW-C", "Z".repeat(65)),
  text.replace("OW-B", " "),
  text.replace("unit", "units"),
  text.replace("95000", "0"),
  text.replace("95000", "95000.0"),
  text.replace("95000", "999999999"),
  text.replace("95000", "095000"),
  text.replace("4000", "-1"),
  text.replace("4000", "4e3"),
  text.replace("4000", "4 000"),
  text.replace("4000", ""),
  text.replace("99000", ""),
  text.replace("99000", "00"),
  text.replace("99000", "0"),
  text.replace("99000", "9999999999"),
  text.replace(",1,99000", ",2,99000"),
  text.replace(",1,99000", ",0,99000"),
  text.replace(",1,1,0,", ",1,2,0,"),
  text.replace(",1,1,0,", ",1000000,1,0,"),
  text.replace(",1,1,0,", ",1,1,0,100000"),
  text.replace(",1,1,0,", ",1,1,0"),
  text.replace("95000", '"95000'),
  text.replace("sku", "sku,"),
  "z".repeat(65537),
];
for (const s of wrong)
  assert.throws(() => parse(s), JSON.stringify(s.slice(0, 200)));
const many = Array.from({ length: 128 }, (_, i) => ({
  ...example()[1],
  sku: "Z".repeat(61) + String(100 + i),
  unit: 999999999,
  shipping: 0,
  stock: 999999,
  held: 999998,
  total: 999999998,
}));
const long = csv(many);
assert.equal(csv(parse(long)), long);
assert.deepEqual(
  clean(run(parse(long))).examples,
  many.slice(0, 5).map((r) => r.sku),
);
assert.equal(run(parse(long)).priceErrors, 128);
assert.throws(() => parse(long + "X,1,1,0,1,1,0,\n"));
assert.throws(() => run(many.concat({ ...many[0], sku: "XX" })));
assert.throws(() => run(many.slice(0, 3)));
assert.throws(() => run([{ ...many[0], fee: 0.25 }, ...many.slice(1)]));
const seed = clean(example("clean"));
for (let i = 0; i < 4096; i++) {
  const rows = seed.map((r, j) => {
    const bits = (i >> (j * 3)) & 7;
    const available = bits & 1;
    const held = bits & 2 ? 1 : 0;
    const v = bits & 4 ? 100000 : 99999;
    return {
      ...r,
      unit: 96000,
      fee: 0,
      stock: 1,
      held,
      available,
      total: available ? v : null,
    };
  });
  const stock = rows.filter((r) => r.held === r.available);
  const price = rows.filter(
    (r) => !r.held && r.available && r.total !== 100000,
  );
  const errors = rows
    .filter((r) => stock.includes(r) || price.includes(r))
    .map((r) => r.sku);
  const out = clean(run(parse(csv(rows))));
  assert.deepEqual(out, {
    count: 4,
    match: 4 - errors.length,
    stockErrors: stock.length,
    priceErrors: price.length,
    blocked: errors.length > 0,
    examples: errors,
  });
}
console.log("4,096 scenarios agree with the independent cart checks");
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 460, 461, 590, 591, 920, 921, 1024, 1280]) {
      const url = pathToFileURL(copy).href;
      const page = await browser.newPage({
        viewport: { width, height: 880 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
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
      const at = (id) => page.locator("#" + id),
        click = (id) => at(id).click(),
        content = (id) => at(id).textContent();
      const fit = async () => {
        const over = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,ol,li,div,small,b,span,h1,h2,h3,strong,footer",
            ),
          )
            .filter(
              (x) =>
                x.scrollWidth > x.clientWidth + 1 &&
                getComputedStyle(x).display !== "inline",
            )
            .map((x) => [x.tagName, x.id, x.className]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const preview = async (type) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "wave-" + type + "-" + width + ".png",
            ),
            fullPage: true,
          });
      };
      const save = async (id, filename) => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click(id),
        ]);
        assert.equal(file.suggestedFilename(), filename);
        return fs.readFileSync(await file.path());
      };
      const upload = async (blob) => {
        const [picker] = await Promise.all([
          page.waitForEvent("filechooser"),
          click("open"),
        ]);
        await picker.setFiles({
          name: "PRIVATE.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(blob),
        });
        await page.waitForFunction(
          () => !document.getElementById("open").disabled,
        );
      };

      const scores = () =>
        Promise.all(
          ["match", "stockErrors", "priceErrors"].map(async (k) =>
            parseInt(await content(k), 10),
          ),
        );
      assert.deepEqual(await scores(), goals.default);
      assert.equal(await content("actual"), "99,001원");
      assert.equal(await content("estimate"), "99,000원");
      assert.match(await content("headline"), /개별 검산 유지/);
      assert.equal(await at("sku").inputValue(), "1");
      await preview("start");
      await click("only");
      assert.equal(await page.locator("#lines button").count(), 2);
      await at("fee").fill("1");
      assert.deepEqual(await scores(), goals.late);
      assert.equal(await page.locator("#lines button").count(), 1);
      await page.locator("#lines button").first().click();
      assert.equal(await at("sku").inputValue(), "2");
      assert.equal(await at("total").isDisabled(), true);
      await at("held").fill("1");
      assert.deepEqual(await scores(), goals.clean);
      assert.match(await content("headline"), /병행 시험/);
      assert.match(await content("range"), /불일치 상품이 없습니다/);
      await at("held").fill("2");
      assert.equal(await at("held").getAttribute("aria-invalid"), "true");
      assert.equal(await at("save").isDisabled(), true);
      assert.equal(await at("report").isHidden(), true);
      await at("held").fill("1");
      await at("available").selectOption("1");
      assert.equal(await at("save").isDisabled(), true);
      assert.equal(await at("total").getAttribute("aria-invalid"), "true");
      await at("total").fill("100000");
      assert.deepEqual(await scores(), goals.late);
      await at("available").selectOption("0");
      assert.equal(await at("total").inputValue(), "");
      assert.deepEqual(await scores(), goals.clean);
      await at("sku").selectOption("0");
      await at("unit").fill("999999999");
      assert.equal(await at("save").isDisabled(), true);
      await at("unit").fill("95000");
      assert.equal(await at("save").isDisabled(), false);
      for (const mode of ["short", "late", "clean"]) {
        await click(mode);
        assert.deepEqual(await scores(), goals[mode]);
      }
      await preview("clean");
      await upload(long);
      assert.equal(await content("source"), "내 CSV");
      assert.equal(await at("stock").inputValue(), "999999");
      assert.deepEqual(await scores(), [0, 0, 128]);
      await fit();
      assert.match(await content("range"), /1~5 \/ 128/);
      await click("next");
      assert.match(await content("range"), /6~10 \/ 128/);
      await click("prev");
      await at("sku").selectOption("127");
      assert.match(await content("range"), /126~128 \/ 128/);
      assert.equal(await at("next").isDisabled(), true);
      assert.equal(
        (await save("save", "offerwatch-wave.csv")).toString(),
        long,
      );
      assert.equal((await save("sample", "example.csv")).toString(), text);
      for (const bad of [hostile, Buffer.from([255, 254]), "a".repeat(65537)]) {
        await upload(bad);
        assert.match(await content("notice"), /이전 조건/);
        assert.equal(await at("stock").inputValue(), "999999");
        assert.equal(await page.locator("img").count(), 0);
      }
      await upload(text);
      assert.equal(await content("notice"), "");
      assert.deepEqual(await scores(), goals.default);
      await click("default");
      assert.equal(await at("sku").inputValue(), "1");
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-WaveTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px wave comparisons, CSV roundtrip and rejection checks passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
