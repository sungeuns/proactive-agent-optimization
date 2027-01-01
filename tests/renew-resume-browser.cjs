"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-resume.ko.html");
const copy = process.env.OW_RESUME_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, run, example, csv, peaks } = runInNewContext(
  model + "\n;({parse,run,example,csv,peaks})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));

const goals = {
  restock: [true, false, true, false, null],
  returning: [true, false, true, true, 4],
  fee: [true, true, true, true, 5],
  empty: [false, false, false, false, null],
};
const keys = ["now", "previous", "skip", "continuous", "witness"];
const text = csv(example());
for (const [id, answers] of Object.entries(goals)) {
  const rows = example(id),
    before = clean(rows);
  assert.deepEqual(clean(parse(csv(rows))), before);
  assert.deepEqual(
    clean(run(rows, 1, 100000)),
    Object.fromEntries(keys.map((k, i) => [k, answers[i]])),
  );
  assert.deepEqual(clean(rows), before);
}
assert.deepEqual(clean(peaks(example())), [5]);
assert.deepEqual(clean(peaks(example("returning"))), [5, 4]);
assert.equal(
  csv(parse("\uFEFF" + text.trimEnd().replaceAll("\n", "\r\n"))),
  text,
);
assert.equal(csv(parse(text.replaceAll("\n", "\r"))), text);
const first = text.split("\n")[1],
  two = text.split("\n").slice(0, 3).join("\n");
assert.equal(parse(two).length, 2);
const wide = Array.from({ length: 64 }, (_, i) => ({
  ...example()[0],
  shop: "x".repeat(64),
  sku: "Y".repeat(64),
  revision: "r" + (i + 1),
  unit: 999999999 - i,
  shipping: 0,
  stock: 999999,
  held: 999998,
}));
assert.equal(peaks(parse(csv(wide))).length, 63);
assert.equal(run(wide, 1, 999999998).witness, 1);
assert.equal(run(wide, 2, 999999998).witness, null);
const rejected = [
  text.replace("shop", "name"),
  text.replace("demo", "shop"),
  text.replace("04524", "01234"),
  text.replace("OW-A", "OW-B"),
  text.replace("r2", "r1"),
  text.replace("r3", "r4"),
  text.replace("r1", "r0"),
  text.replace("r6", "r06"),
  text.replace("r2", "R2"),
  text + " \n",
  text + "\n",
  text.split("\n").slice(0, 2).join("\n"),
  csv(wide) + first.replace(",r1,", ",r65,") + "\n",
  "\ufeff\ufeff" + text,
  text.replace(first, first + ","),
  ...[
    "=1",
    "-1",
    "@",
    "+2",
    " a",
    "foo ",
    "'abc'",
    "한글",
    "x".repeat(65),
    "<img src=a>",
    "a\0b",
    '"demo"',
  ].map((x) => text.replaceAll("demo", x)),
  ...["１2345", "1234", "123456", "-1111"].map((x) =>
    text.replaceAll("04524", x),
  ),
  ...[
    "-1",
    "+1",
    "0",
    "00",
    "1e3",
    " 1",
    "0.2",
    "999999999",
    "1000000000",
    "NaN",
    "null",
    "1 ",
    "1\u2028",
  ].map((x) => text.replace("95000", x)),
  ...["1000000,0", "1,2", "0,1", "1,-1", "1,.5", "1,01", "1,1,"].map((x) =>
    text.replace("1,0\n", x + "\n"),
  ),
  " ".repeat(65537),
];
for (const raw of rejected) assert.throws(() => parse(raw));
for (const cap of [0, -1, 1.1, 1e9, "1", null, false, NaN])
  assert.throws(() => run(example(), 1, cap));
for (const join of [0, -1, 3, 6, 7, 1.1, "1", null, false, NaN])
  assert.throws(() => run(example(), join, 100000));
assert.throws(() => example("unknown"));

// Walk forward with a pending over-budget observation that expires whenever
// an item becomes unavailable. This oracle does not prune or scan in reverse.
let tests = 0;
for (let mask = 0; mask < 4096; mask++) {
  const sequence = Array.from({ length: 6 }, (_, i) => (mask >> (2 * i)) & 3);
  const rows = example().map((r, i) => ({
    ...r,
    unit: 10,
    shipping: 1,
    fee: sequence[i] || 8,
    stock: 3,
    held: sequence[i] === 0 ? 3 : 2,
  }));
  for (let start = 0; start < 5; start++) {
    if (!sequence[start]) continue;
    for (const cap of [12, 13, 14]) {
      let witness = null,
        ever = false,
        prev = false;
      for (let i = start; i < 5; i++) {
        prev = sequence[i] !== 0 && 11 + sequence[i] > cap;
        if (prev) {
          ever = true;
          witness = i + 1;
        }
        if (sequence[i] === 0) witness = null;
      }
      const now = sequence[5] !== 0 && 11 + sequence[5] <= cap;
      if (!now) witness = null;
      const expected = {
        now,
        previous: now && prev,
        skip: now && ever,
        continuous: witness !== null,
        witness,
      };
      assert.deepEqual(clean(run(rows, start + 1, cap)), expected);
      tests++;
    }
  }
}
assert.equal(tests, 46080);
console.log(
  "46,080 resume decisions over 4,096 six-step histories match a forward replay",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 410, 411, 645, 646, 920, 921, 1024, 1280]) {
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
              "resume-" + type + "-" + width + ".png",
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

      const result = async (name) => content("result-" + name);
      assert.match(await content("headline"), /재입고만/);
      assert.equal(await result("continuous"), "제외");
      assert.equal(await result("skip"), "후보 · 오탐");
      assert.equal(await at("join").inputValue(), "1");
      assert.equal(await page.locator("#join option").count(), 4);
      assert.equal(await at("revision").inputValue(), "r3");
      await preview("start");
      await at("held").fill("0");
      assert.equal(await result("continuous"), "후보");
      assert.match(await content("why"), /r3/);
      await click("undo");
      assert.match(await content("headline"), /재입고만/);
      await click("returning");
      assert.match(await content("why"), /r4/);
      assert.equal(await result("previous"), "제외 · 놓침");
      await preview("returning");
      await at("join").selectOption("5");
      assert.equal(await result("continuous"), "제외");
      assert.equal(await result("skip"), "제외");
      await at("cap").fill("99999");
      assert.match(await content("why"), /r5/);
      await at("cap").fill("009");
      assert.equal(await at("cap").getAttribute("aria-invalid"), "true");
      assert.equal(await at("chart").isHidden(), true);
      await click("fee");
      assert.equal(await result("previous"), "후보");
      await at("feeValue").fill("0");
      assert.equal(await result("continuous"), "제외");
      await click("empty");
      assert.match(await content("headline"), /조건 미달/);
      await at("held").fill("2");
      assert.equal(await at("held").getAttribute("aria-invalid"), "true");
      assert.equal(await at("save").isDisabled(), true);
      assert.equal(await at("revision").isDisabled(), true);
      await fit();
      await at("held").fill("0");
      await click("r1");
      assert.equal(await at("revision").inputValue(), "r1");
      await at("stock").fill("0");
      assert.equal(await at("join").inputValue(), "");
      assert.match(await content("headline"), /보류/);
      await at("join").selectOption("2");
      await at("unit").fill("999999999");
      assert.equal(await at("save").isDisabled(), true);
      await at("unit").fill("1");
      const edited = example("empty");
      edited[5].held = 0;
      edited[0].stock = 0;
      edited[0].unit = 1;
      assert.equal((await save("sample", "example.csv")).toString(), text);
      assert.equal(
        (await save("save", "offerwatch-resume.csv")).toString(),
        csv(edited),
      );
      await upload(csv(wide));
      assert.equal(await content("notice"), "");
      assert.equal(await at("join").inputValue(), "1");
      assert.equal(await at("revision").inputValue(), "r64");
      await at("cap").fill("999999998");
      assert.match(await content("why"), /r1/);
      assert.equal(await content("page"), "61~64 / 64판");
      await fit();
      await click("prev");
      assert.equal(await at("revision").inputValue(), "r55");
      await click("next");
      assert.equal(await at("revision").inputValue(), "r61");
      await at("revision").selectOption("r1");
      await fit();
      for (const bad of [
        rejected[5],
        Buffer.from([0xfe, 0xff]),
        "X".repeat(65537),
      ]) {
        await upload(bad);
        assert.match(await content("notice"), /이전 조건/);
        assert.equal(await at("revision").inputValue(), "r1");
      }
      assert.equal(
        (await save("save", "offerwatch-resume.csv")).toString(),
        csv(wide),
      );
      const allHeld = example().map((r) => ({ ...r, held: 1 }));
      await upload(csv(allHeld));
      assert.equal(await at("join").isDisabled(), true);
      assert.match(await content("headline"), /보류/);
      await at("revision").selectOption("r1");
      await at("held").fill("0");
      await at("join").selectOption("1");
      assert.match(await content("headline"), /조건 미달/);
      await upload("\ufeff" + text);
      assert.match(await content("headline"), /재입고만/);
      await page.locator("summary").click();
      await fit();
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-ResumeTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px resume comparisons, CSV roundtrip and rejection checks passed",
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
