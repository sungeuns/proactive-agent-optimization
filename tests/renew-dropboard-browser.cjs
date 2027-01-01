"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const src = [
  "../docs/renew-dropboard.ko.html",
  "renew-dropboard.ko.html",
  "index.html",
]
  .map((f) => path.join(__dirname, f))
  .find((f) => fs.existsSync(f));
const html = fs.readFileSync(src, "utf8");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|indexedDB|fetch|XMLHttpRequest|WebSocket|innerHTML|sendBeacon)\b/,
);
const context = { window: {} };
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  context,
);
const { parse, render, windows, interval, evaluate, price, maxWatch } =
  context.window.dropBoard;
const sample = html.match(/<textarea id="csv"[^>]*>([\s\S]*?)<\/textarea>/)[1];
const doc = parse(sample);
const header = "day,shop,sku,price_minor\n";
assert.equal(maxWatch, 1000);
assert.equal(doc.day, "2026-12-31");
assert.equal(doc.today.size, 6);
assert.equal(doc.paired, 4);
assert.equal(
  render(doc),
  [
    '{"amount":279400,"day":"2026-12-31","previous":289000,"shop":"Lab","sku":"OW-A"}',
    '{"amount":269000,"day":"2026-12-31","previous":275000,"shop":"Lab","sku":"OW-B"}',
    '{"amount":285000,"day":"2026-12-31","previous":298000,"shop":"Lab","sku":"OW-C"}',
    "",
  ].join("\n"),
);
assert.equal(doc.records.length, 5);
assert.equal(interval(doc, "OW-B", 280000).entry, "2026-12-29");
assert.equal(interval(doc, "OW-B", 275000).entry, "2026-12-30");
assert.equal(interval(doc, "OW-B", 274999).entry, "2026-12-31");
assert.equal(interval(doc, "OW-B", 295000), null);
assert.equal(interval(doc, "OW-D", 280000), null);
assert.equal(interval(doc, "OW-G", 280000), null);
assert.deepEqual(
  Array.from(
    "ABCDEFG",
    (suffix) => evaluate(doc, "OW-" + suffix, 280000).state,
  ),
  ["hit", "inside", "over", "gap", "over", "absent", "gap"],
);
assert.equal(evaluate(doc, "OW-A", 289000).candidate, false);
assert.equal(evaluate(doc, "OW-A", 279400).candidate, true);
assert.equal(evaluate(doc, "OW-A", 279399).candidate, false);
assert.throws(() => evaluate(doc, "OW-A", "279400"));
assert.equal(price("1000000000"), 1000000000);
const shuffle =
  header + sample.trimEnd().split("\n").slice(1).reverse().join("\n");
for (const other of [
  sample.trimEnd(),
  shuffle,
  shuffle.replaceAll("\n", "\r\n"),
]) {
  assert.equal(render(parse(other)), render(doc));
  assert.equal(windows(parse(other)), windows(doc));
}
const weird =
  header +
  ["constructor", "toString", "a", "A", "0", "Z-z_1"]
    .map(
      (k) =>
        "2024-03-01,constructor," +
        k +
        ",1\n2024-02-29,constructor," +
        k +
        ",1000000000",
    )
    .join("\n");
assert.deepEqual(
  Array.from(parse(weird).drops, (d) => d.sku),
  ["0", "A", "Z-z_1", "a", "constructor", "toString"],
);
const single = header + "2000-01-01,Lab,A,1";
assert.equal(render(parse(single)), "");
assert.equal(windows(parse(single)), "");
const large =
  header +
  Array.from({ length: 10000 }, (_, i) => "2099-12-31,Lab," + i + ",1\n").join(
    "",
  );
assert.equal(parse(large).today.size, 10000);
for (const bad of [
  "",
  header,
  sample + "\n",
  "\uFEFF" + sample,
  sample.replace("\n", "\r"),
  sample.replace("Lab", "Other"),
  sample + sample.split("\n")[1],
  large + "2099-12-31,Lab,Z,1",
  "x".repeat(1048577),
  ...[
    "1999-12-31",
    "2100-01-01",
    "2026-02-29",
    "2026-2-02",
    "2026-04-31",
    "2026-13-01",
  ].map((day) => single.replace("2000-01-01", day)),
  ...["0", "01", "-1", "+1", "1.0", "1e3", " 1", '"1"', "1000000001"].map(
    (v) => single.slice(0, -1) + v,
  ),
  ...["", "A".repeat(33), "=A", "@A", "<", "한", "_A"].map((k) =>
    single.replace(",A,", "," + k + ","),
  ),
])
  assert.throws(() => parse(bad));
let cases = 0;
// Independent oracle: walk contiguous affordable days back until the first high.
for (let code = 0; code < 625; code++) {
  const values = Array.from(
    { length: 4 },
    (_, i) => Math.floor(code / 5 ** i) % 5,
  );
  const rows = ["2026-12-31,Lab,Z,1"];
  for (const [i, v] of values.entries())
    if (v) rows.push("2026-12-" + (28 + i) + ",Lab,Q," + v);
  const data = parse(header + rows.join("\n"));
  const records = windows(data)
    .trim()
    .split("\n")
    .filter(Boolean)
    .map(JSON.parse);
  for (let cap = 1; cap <= 5; cap++) {
    let j = 3;
    while (j >= 0 && values[j] && values[j] <= cap) j--;
    const entry =
      j >= 0 && j < 3 && values[j] > cap ? "2026-12-" + (29 + j) : null;
    const selected = records.filter((r) => r.floor <= cap && cap < r.previous);
    assert.equal(selected.length, Number(entry !== null));
    assert.equal(interval(data, "Q", cap)?.entry ?? null, entry);
    assert.equal(evaluate(data, "Q", cap).candidate, entry === "2026-12-31");
    cases++;
  }
}
console.log("DropBoard", cases, "four-day price and cap combinations passed");
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const browser = await require("playwright").chromium.launch({
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
    args: ["--disable-gpu"],
  });
  try {
    const p = await browser.newPage({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (!r.url().startsWith("blob:")) errors.push(r.url());
    });
    p.setDefaultTimeout(5000);
    await p.setContent(html);
    const id = (k) => p.locator("#" + k),
      text = (k) => id(k).textContent(),
      click = (k) => id(k).click();
    async function fit() {
      for (const width of [
        320, 360, 375, 540, 620, 621, 730, 820, 821, 960, 1040, 1280,
      ]) {
        await p.setViewportSize({ width, height: 840 });
        assert.deepEqual(
          await p.evaluate(() => [
            document.documentElement.scrollWidth <= innerWidth,
            Array.from(
              document.querySelectorAll(
                "button,select,h2,.watchline,.pair,.timeline>div",
              ),
            )
              .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
              .map((e) => e.id || e.className),
          ]),
          [true, []],
          "width " + width,
        );
      }
    }
    async function download(k, name, exact) {
      const [file] = await Promise.all([p.waitForEvent("download"), click(k)]);
      assert.equal(file.suggestedFilename(), name);
      assert.equal(fs.readFileSync(await file.path(), "utf8"), exact);
      await file.delete();
    }
    async function input(name, value) {
      await id("sku").fill(name);
      await id("cap").fill(value);
      await id("cap").press("Enter");
    }
    async function upload(body) {
      await id("file").setInputFiles({
        name: "input.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(body),
      });
      await p.waitForFunction(
        () =>
          !document
            .getElementById("error")
            .textContent.includes("확인하고 있습니다"),
      );
    }
    assert.equal(await id("csv").inputValue(), sample);
    assert.equal(await text("preview"), render(doc));
    assert.equal(await text("windows"), windows(doc));
    assert.equal(await text("hitCount"), "1");
    assert.equal(await text("returnCount"), "당일 1개 · 복귀 2개");
    assert.match(await text("proof"), /2026-12-29/);
    assert.equal(await p.locator(".timeline .cross").count(), 1);
    for (const d of ["1", "2", "3"]) {
      await id("delay").selectOption(d);
      assert.equal(
        await text("returnCount"),
        d === "3" ? "당일 1개 · 복귀 2개" : "당일 1개 · 복귀 1개",
      );
      assert.equal(await text("windows"), windows(doc));
    }
    await id("csv").fill(sample.replace("279400", "281000"));
    assert.equal(await text("hitCount"), "0");
    assert.equal(await p.locator(".watchline").count(), 4);
    await click("example");
    await p.locator("#raw summary").click();
    await fit();
    await id("compare").selectOption("OW-D");
    assert.match(await text("rich"), /보류/);
    assert.equal(await p.locator(".timeline .cross").count(), 0);
    await input("OW-B", "274992");
    assert.equal(await text("hitCount"), "2");
    assert.match(await text("proof"), /2026-12-31/);
    await input("Private-SKU-37", "123456789");
    assert.equal(await text("preview"), render(doc));
    await download("saveCsv", "example.csv", sample);
    await download("export", "drops.jsonl", render(doc));
    await download("saveWindows", "windows.jsonl", windows(doc));
    const hidden = p.getByRole("button", { name: "Private-SKU-37 해제" });
    await hidden.press("Enter");
    assert.equal(await hidden.count(), 0);
    await p.getByRole("button", { name: "OW-B 수정" }).press("Space");
    assert.equal(await id("cap").inputValue(), "274992");
    assert.equal(await p.evaluate(() => document.activeElement.id), "cap");
    await id("cap").fill("001");
    await id("cap").press("Enter");
    assert.equal(await id("feedback").getAttribute("data-error"), "true");
    assert.equal(await text("hitCount"), "2");
    await id("csv").fill(sample + "\n");
    for (const k of ["saveCsv", "saveWindows", "export", "add"])
      assert.equal(await id(k).isDisabled(), true);
    for (const k of ["preview", "windows", "proof", "returnCount"])
      assert.equal(await text(k), "");
    assert.equal(await p.locator(".watchline").count(), 0);
    await upload(weird);
    assert.equal(await text("preview"), render(parse(weird)));
    assert.equal(await p.locator(".watchline").count(), 0);
    await input("constructor", "1");
    assert.equal(await text("hitCount"), "1");
    await id("csv").fill(weird.replaceAll("constructor", "Other"));
    assert.equal(await text("hitCount"), "0");
    await upload("\uFEFF" + sample);
    assert.equal(await id("export").isDisabled(), true);
    await upload(single);
    await download("export", "drops.jsonl", "");
    await download("saveWindows", "windows.jsonl", "");
    const full = "Z".repeat(32);
    await upload(
      header +
        "2026-12-30," +
        full +
        "," +
        full +
        ",1000000000\n2026-12-31," +
        full +
        "," +
        full +
        ",999999999",
    );
    await input(full, "999999999");
    await fit();
    await click("clear");
    assert.equal(await text("hitCount"), "0");
    await click("example");
    assert.equal(await text("hitCount"), "1");
    assert.deepEqual(errors, []);
    console.log(
      "DropBoard offline UI 320–1280, keyboard, files and isolated exports passed",
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
