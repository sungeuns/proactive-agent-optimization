"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-tracegap.ko.html");
const copy = process.env.OW_TRACEGAP_COPY || source;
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

const result = (rows, cap = 100000) => clean(run(rows, cap));
const exampleCSV = csv(example());
const sample = parse(exampleCSV);
assert.deepEqual(clean(sample), clean(example()));
assert.deepEqual(
  result(sample).map(({ status, ask }) => [status, ask]),
  [
    ["hold", 3],
    ["hold", 2],
    ["yes", null],
    ["no", null],
    ["hold", 4],
    ["no", null],
    ["hold", 2],
  ],
);
const header = "sku,revision,total,available\n";
const record = "A,r1,1,1\nA,r2,,";
const reversed = "\uFEFF" + header + "A,r2,,\nA,r1,1,1\n";
assert.equal(
  csv(parse(reversed.replaceAll("\n", "\r\n"))),
  header + record + "\n",
);
const repeated = (n, len) =>
  header +
  Array.from({ length: n }, (_, i) =>
    Array.from(
      { length: len },
      (_, j) =>
        String(i).padStart(2, "0") +
        ",r" +
        (j + 1) +
        "," +
        (j === 0 ? "10,1" : ","),
    ).join("\n"),
  ).join("\n");
const full = repeated(64, 64);
assert.equal(parse(full).length, 4096);
// A complete 64 KiB file without a final newline must survive a round trip.
let space = 65536 - full.length;
const exact = full.replaceAll(",,", () => {
  const digits = Math.min(9, space);
  space -= digits;
  return "," + "9".repeat(digits) + ",";
});
assert.equal(exact.length, 65536);
assert.equal(csv(parse(exact)), exact);
const overflow = parse(exact);
overflow.at(-1).available = 1;
assert.throws(() => csv(overflow));
for (const text of [
  "",
  exact + "\n",
  "\uFEFF" + exact,
  header,
  " " + header + record,
  "\uFEFF" + reversed,
  header + record + "\n\n",
  header + record + "\nA,r3,0,1",
  header + record + "\nA,r4,1,1",
  header + record + "\nA,r2,1,1",
  header + record + "\nB,r1,1,1",
  header + record + "\n" + record.toLowerCase(),
  repeated(65, 2),
  repeated(1, 65),
  repeated(1, 1),
  ...["=cmd", "_x", "a ", "a".repeat(65), "<script>", "", '"A"'].map(
    (k) => header + record.replaceAll("A", k),
  ),
  ...[
    "1,0",
    "1,",
    "01,1",
    ",1",
    "1,2",
    "1,true",
    "-1,1",
    "1.1,1",
    "1000000000,1",
    " 1,1",
    "1,1,1",
    "1e1,1",
  ].map((t) => header + record.replace("1,1\n", t + "\n")),
  ...["R2", "r02", "r0", "2", " r2"].map(
    (t) => header + record.replace("r2", t),
  ),
])
  assert.throws(() => parse(text));
for (const cap of [0, 1.5, 1000000000, null, true, "1"])
  assert.throws(() => run(sample, cap));

// Enumerate hidden assignments. At the end, look backwards until the most
// recent stockout in each concrete history. Never impute missing current data.
function oracle(rows, cap) {
  const last = rows.at(-1);
  if (last.available === 0 || last.total > cap) return ["no", null];
  if (last.available === null || last.total === null)
    return ["hold", rows.length];
  const outcomes = new Set();
  function visit(i) {
    if (i < 0) return outcomes.add(false);
    const r = rows[i];
    for (const available of r.available === null ? [0, 1] : [r.available]) {
      for (const price of r.total === null ? [1, 999999999] : [r.total]) {
        if (!available) outcomes.add(false);
        else if (price > cap) outcomes.add(true);
        else visit(i - 1);
      }
    }
  }
  visit(rows.length - 2);
  if (outcomes.size === 1) return [outcomes.has(true) ? "yes" : "no", null];
  const past = rows.slice(0, -1).reverse();
  const cut = past.findIndex((r) => r.available === 0);
  if (cut >= 0) past.length = cut;
  const question =
    past.find((r) => r.available === null) ||
    past.find((r) => r.total === null);
  return ["hold", question.revision];
}
let count = 0;
for (const cap of [100000, 999999999]) {
  for (const first of [100000, 100001]) {
    const rows = [{ sku: "A", revision: 1, total: first, available: 1 }];
    function extend() {
      if (rows.length === 6) {
        const [expected, ask] = oracle(rows, cap);
        const [actual] = run(rows, cap);
        if (actual.status !== expected || actual.ask !== ask)
          assert.fail(JSON.stringify({ rows, cap, expected, ask, actual }));
        count++;
        return;
      }
      for (const available of [0, 1, null])
        for (const total of [100000, 100001, null]) {
          rows.push({ sku: "A", revision: rows.length + 1, available, total });
          extend();
          rows.pop();
        }
    }
    extend();
  }
}
assert.equal(count, 236196);
console.log(count + " exhaustive tracegap comparisons passed");

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 412, 413, 520, 521, 910, 911, 1024, 1280]) {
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
              "tracegap-" + type + "-" + width + ".png",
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

      const badge = async (label) =>
        assert.equal(await content("badge"), label);
      const focus = async (id) =>
        assert.equal(await page.evaluate(() => document.activeElement.id), id);
      await preview("start");
      assert.equal(await content("yes"), "1개");
      assert.equal(await content("no"), "2개");
      assert.equal(await content("hold"), "4개");
      assert.match(await content("headline"), /r3.*구매/);
      await at("question").press("Enter");
      await focus("available");
      await at("available").selectOption("1");
      await badge("확인 후보");
      await at("available").selectOption("0");
      await badge("제외");
      await click("undo");
      await badge("보류");
      await at("pick1").press("Enter");
      await click("question");
      await focus("total");
      await at("total").fill("100001");
      await badge("확인 후보");
      const changed = exampleCSV.replace("OW-B,r2,,1", "OW-B,r2,100001,1");
      assert.equal(
        (await save("save", "offerwatch-tracegap.csv")).toString(),
        changed,
      );
      assert.equal(
        (await save("sample", "example.csv")).toString(),
        exampleCSV,
      );
      await at("total").fill("100000");
      await badge("제외");
      await click("undo");
      await badge("보류");
      await click("pick2");
      await badge("확인 후보");
      assert.ok(await at("question").isDisabled());
      await at("cap").fill("100001");
      await badge("보류");
      assert.match(await content("headline"), /r2/);
      await at("cap").fill("999999999");
      await badge("제외");
      await at("cap").fill("0");
      assert.ok(await at("save").isDisabled());
      await fit();
      await at("cap").fill("100000");
      await click("pick3");
      await badge("제외");
      assert.match(await content("why"), /r3/);
      await click("pick4");
      assert.equal(await at("revision").inputValue(), "4");
      await at("total").fill("100001");
      await badge("제외");
      await at("total").fill("100000");
      await badge("확인 후보");
      await click("pick5");
      await badge("제외");
      await click("pick6");
      await at("available").selectOption("1");
      await badge("보류");
      await at("total").fill("100001");
      await badge("확인 후보");
      await preview("changed");
      await click("r1");
      assert.ok(await at("available").isDisabled());
      await at("total").fill("");
      assert.equal(await at("total").getAttribute("aria-invalid"), "true");
      await at("total").fill("0123");
      for (const id of ["save", "sku", "revision", "r2", "pick0"])
        assert.ok(await at(id).isDisabled());
      await fit();
      await click("undo");
      await upload(changed);
      await at("sku").selectOption("2");
      await badge("확인 후보");
      for (const bad of [
        Buffer.from([0xff]),
        Buffer.alloc(65537),
        header + record + "\nA,r2,,",
        header + "<script>,r1,1,1\nA,r2,,",
      ]) {
        await upload(bad);
        assert.match(await content("notice"), /이전 조건/);
        await badge("확인 후보");
      }
      assert.ok(!(await page.locator("body").innerText()).includes("PRIVATE"));
      assert.equal(
        (await save("save", "offerwatch-tracegap.csv")).toString(),
        changed,
      );
      await upload(repeated(64, 64));
      assert.equal(await content("rowPage"), "61~64 / 64판");
      await click("prev");
      await click("next");
      await click("later");
      await click("earlier");
      await at("sku").selectOption("64");
      assert.equal(await content("skuPage"), "64~64 / 64개");
      await click("pick63");
      await at("revision").selectOption("1");
      await fit();
      await upload(
        "\uFEFF" +
          header +
          record
            .replaceAll("A", "W".repeat(64))
            .replace("1,1\n", "999999999,1\n"),
      );
      await at("total").fill("999999999");
      await at("available").selectOption("1");
      await badge("제외");
      await page.locator("summary").first().click();
      await page.locator("summary").last().click();
      await fit();
      await click("reset");
      assert.equal(
        (await save("save", "offerwatch-tracegap.csv")).toString(),
        exampleCSV,
      );

      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-GapTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px tracegap comparisons, CSV roundtrip and rejection checks passed",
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
