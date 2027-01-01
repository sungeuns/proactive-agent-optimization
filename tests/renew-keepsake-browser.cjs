"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-keepsake.ko.html");
const copy = process.env.OW_KEEPSAKE_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, run, example, csv, keep, restore } = runInNewContext(
  model + "\n;({parse,run,example,csv,keep, restore})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));

const text = csv(example());
assert.equal(
  text,
  fs.readFileSync(
    path.resolve(__dirname, "../examples/renew-keepsake/example.csv"),
    "utf8",
  ),
);
assert.deepEqual(clean(run(example(), 1, 100000)), {
  full: 7,
  wall: 0,
  bytes: 40,
  fixed: true,
  saved: 7,
  points: [
    [2, 104000],
    [5, 103000],
    [7, 100001],
    [8, 99000],
  ],
});
assert.equal(run(example(), 1, 100001).saved, 5);
assert.equal(run(example(), 1, 103000).saved, 2);
assert.equal(run(example(), 3, 103000).saved, null);
assert.throws(() => run(example("restock"), 7, 100000));
assert.equal(run(example("restock"), 1, 100000).saved, null);
assert.equal(keep(example("stair")).length, 8);
assert.deepEqual(clean(keep(example("flat"))), [[64, 100000]]);
for (const mode of ["evidence", "restock", "flat", "stair"]) {
  const rows = example(mode),
    before = clean(rows);
  assert.deepEqual(clean(parse(csv(rows))), before);
  run(rows, 1, 100000);
  assert.deepEqual(clean(rows), before);
}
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
assert.equal(keep(parse(csv(wide))).length, 64);
assert.equal(run(wide, 1, 999999998).saved, 1);
assert.equal(run(wide, 2, 999999998).saved, null);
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
for (const join of [0, -1, 8, 9, 1.1, "1", null, false, NaN])
  assert.throws(() => run(example(), join, 100000));
assert.throws(() => example("unknown"));

// Every retained past price must be the latest proof for some valid request.
// Enumerate these requests independently with a forward replay that never
// inspects the retained points or reads rows in reverse.
let comparisons = 0,
  necessary = 0;
for (let mask = 0; mask < 16384; mask++) {
  const series = Array.from({ length: 7 }, (_, i) => (mask >> (2 * i)) & 3);
  const rows = example()
    .slice(0, 7)
    .map((r, i) => ({
      ...r,
      unit: 10,
      shipping: 1,
      fee: series[i] || 8,
      stock: 3,
      held: series[i] === 0 ? 3 : 2,
    }));
  const expected = new Set();
  for (let start = 0; start < 6; start++) {
    if (!series[start]) continue;
    for (const cap of [12, 13, 14]) {
      let witness = null;
      for (let i = start; i < 6; i++) {
        if (!series[i]) witness = null;
        else if (11 + series[i] > cap) witness = i + 1;
      }
      if (!series[6] || 11 + series[6] > cap) witness = null;
      if (witness) expected.add(witness);
      const actual = run(rows, start + 1, cap);
      const fixed =
        start === 0 && cap === 11 + series[0] ? witness !== null : "unknown";
      if (
        actual.full !== witness ||
        actual.saved !== witness ||
        actual.fixed !== fixed
      )
        assert.fail(
          JSON.stringify({ series, start, cap, witness, fixed, actual }),
        );
      comparisons++;
    }
  }
  if (series[6]) expected.add(7);
  const retained = clean(keep(rows));
  assert.deepEqual(
    retained,
    [...expected].sort((a, b) => a - b).map((i) => [i, 11 + series[i - 1]]),
  );
  for (const [join, price] of retained.slice(0, -1)) {
    assert.equal(restore(retained, join, price - 1), join);
    assert.equal(
      restore(
        retained.filter(([k]) => k !== join),
        join,
        price - 1,
      ),
      null,
    );
    necessary++;
  }
}
assert.equal(comparisons, 221184);
console.log(
  comparisons +
    " decisions and " +
    necessary +
    " necessary past records across 16,384 seven-step histories verified",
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
              "keepsake-" + type + "-" + width + ".png",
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

      const equal = async (proof, fixed = proof) => {
        const summary = (p) =>
          p === "unknown" ? "판정 불가" : p === null ? "제외" : "후보 · r" + p;
        assert.equal(await content("result-full"), summary(proof));
        assert.equal(await content("result-saved"), summary(proof));
        assert.equal(
          await content("result-fixed"),
          typeof fixed === "number" ? "후보" : summary(fixed),
        );
      };
      await equal(7);
      assert.equal(await content("count"), "8판 중 4판");
      assert.match(await content("bytes"), /40바이트.*없음/);
      assert.match(await content("why"), /1원 높/);
      await preview("start");
      await at("probe5").press("Enter");
      await equal(5, "unknown");
      assert.equal(await at("cap").inputValue(), "102999");
      assert.equal(await at("revision").inputValue(), "r5");
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "probe5",
      );
      await at("cap").fill("103000");
      await equal(2, "unknown");
      await at("join").selectOption("3");
      await equal(null, "unknown");
      await click("probe2");
      await equal(2, "unknown");
      assert.equal(await at("join").inputValue(), "2");
      await click("toFixed");
      await equal(7);
      await at("cap").fill("0100");
      assert.ok(await at("save").isDisabled());
      await fit();
      await at("cap").fill("100000");
      await at("r4").press("Enter");
      assert.match(await content("step"), /r5/);
      await click("r7");
      await at("feeValue").fill("0");
      await equal(5);
      await at("held").fill("1");
      await equal(null);
      assert.match(await content("explain"), /r7.*선점/);
      assert.match(await content("bytes"), /16바이트.*r7/);
      await click("undo");
      await equal(7);
      await click("flat");
      await equal(null);
      assert.equal(await content("count"), "64판 중 1판");
      await fit();
      await click("stair");
      await equal(7, "unknown");
      await click("toFixed");
      await equal(null);
      await click("restock");
      await equal(null);
      assert.equal(await at("join").locator('option[value="7"]').count(), 0);
      await preview("restock");
      await at("held").fill("2");
      assert.equal(await at("held").getAttribute("aria-invalid"), "true");
      assert.ok(await at("save").isDisabled());
      assert.ok(await at("revision").isDisabled());
      await fit();
      await at("held").fill("0");
      await click("r1");
      await at("stock").fill("0");
      assert.equal(await at("join").inputValue(), "");
      assert.match(await content("headline"), /판정 불가/);
      assert.ok(await at("toFixed").isDisabled());
      await at("join").selectOption("2");
      await at("unit").fill("999999999");
      assert.ok(await at("save").isDisabled());
      await at("unit").fill("1");
      const edited = example("restock");
      edited[6].held = 0;
      edited[0].stock = 0;
      edited[0].unit = 1;
      assert.equal((await save("sample", "example.csv")).toString(), text);
      assert.equal(
        (await save("save", "offerwatch-keepsake.csv")).toString(),
        csv(edited),
      );
      await upload(csv(wide));
      assert.equal(await content("notice"), "");
      assert.equal(await at("join").inputValue(), "1");
      assert.equal(await at("revision").inputValue(), "r64");
      await at("cap").fill("999999998");
      await equal(1, "unknown");
      assert.equal(await content("page"), "57~64 / 64판");
      await fit();
      await click("prev");
      assert.equal(await at("revision").inputValue(), "r49");
      await click("next");
      assert.equal(await at("revision").inputValue(), "r57");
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
        (await save("save", "offerwatch-keepsake.csv")).toString(),
        csv(wide),
      );
      const allHeld = example().map((r) => ({ ...r, held: 1 }));
      await upload(csv(allHeld));
      assert.ok(await at("join").isDisabled());
      assert.match(await content("headline"), /판정 불가/);
      assert.match(await content("kept"), /현재 구매 불가/);
      await at("revision").selectOption("r1");
      await at("held").fill("0");
      await at("join").selectOption("1");
      await equal(null);
      await upload("\ufeff" + text);
      await equal(7);
      for (const summary of await page.locator("summary").all())
        await summary.click();
      await fit();

      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-KeepsakeTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px keepsake comparisons, CSV roundtrip and rejection checks passed",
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
