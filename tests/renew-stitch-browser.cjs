"use strict";
const assert = require("node:assert/strict");
const { runInNewContext } = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const pageFile = path.resolve(__dirname, "../docs/renew-stitch.ko.html");
const copy = process.env.OW_STITCH_COPY || pageFile;
const html = fs.readFileSync(pageFile, "utf8");
assert.equal(fs.readFileSync(copy, "utf8"), html);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|sessionStorage|indexedDB|XMLHttpRequest|sendBeacon)\b/i,
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const { samples, report, methods, reporters, parseCSV, toCSV } =
  runInNewContext(
    model + "\n;({samples,report,methods,reporters,parseCSV,toCSV})",
  );
const clean = (x) => JSON.parse(JSON.stringify(x));
const expected = [
  ["hold", "candidate", "candidate"],
  ["conflict", "hold", "candidate"],
  ["hold", "candidate", "hold"],
  ["candidate", "hold", "conflict"],
  ["hold", "hold", "hold"],
  ["cart", "cart", "cart"],
];
const keys = ["seller", ...reporters],
  kind = (k) => (k === "seller" ? "seller" : "archive");
const evaluate = (x) => Array.from(methods, (m) => report(x, m).code);
assert.deepEqual(clean(methods), ["single", "union", "vote"]);
assert.deepEqual(clean(reporters), ["A", "B", "C"]);
assert.deepEqual(clean(samples.map(evaluate)), expected);
for (const data of samples) {
  assert.deepEqual(
    evaluate({ ...data, consent: false }),
    Array(3).fill("revoked"),
  );
  for (const key of keys) {
    const csv = toCSV(data[key], kind(key));
    for (const text of [
      csv,
      csv.trimEnd(),
      "\ufeff" + csv.replaceAll("\n", "\r\n"),
    ]) {
      assert.deepEqual(clean(parseCSV(text, kind(key))), clean(data[key]));
    }
  }
}
const input = clean(samples[0]);
const grid = [null, 99000, 104999, 105000, 105001, 999999999];
function check(x, m) {
  const archives = reporters.map((k) =>
    x[k].scope.join(",") === x.seller.scope.join(",")
      ? x[k].values
      : Array(7).fill(null),
  );
  const prices = Array.from({ length: 7 }, (_, i) => {
    const [a, b, c] = archives.map((prices) => prices[i]);
    if (m === "single") return a;
    if (m === "union") return a === null ? b : b === null || a === b ? a : null;
    return a === b || a === c ? a : b === c ? b : null;
  });
  const listed = x.seller.values,
    cash = listed[7];
  const meets = (values, fill) =>
    values
      .slice(0, 7)
      .map((v) => v ?? fill)
      .sort((a, b) => a - b)[2] >=
    cash + x.drop;
  const result = !x.consent
    ? "revoked"
    : cash !== x.cart
      ? "cart"
      : !(cash <= x.cap && x.cap < listed[6] && meets(listed, 0))
        ? "skip"
        : prices[6] === null
          ? "hold"
          : prices[6] !== listed[6]
            ? "conflict"
            : meets(prices, 1)
              ? "candidate"
              : meets(prices, 999999999)
                ? "hold"
                : "conflict";
  const row = report(x, m);
  assert.equal(row.code, result);
  if (x.consent)
    assert.deepEqual(
      Array.from(row.days, (d) => d.value),
      prices,
    );
}
let count = 0;
for (let i = 0; i < 7; i++)
  for (const a of grid)
    for (const b of grid)
      for (const c of grid) {
        const trial = clean(input);
        trial.A.values[i] = a;
        trial.B.values[i] = b;
        trial.C.values[i] = c;
        for (const m of methods) {
          check(trial, m);
          count++;
        }
      }
let seed = 298;
const select = (n) =>
  (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n;
for (let i = 0; i < 4096; i++) {
  const trial = clean(input);
  for (const k of reporters) {
    trial[k].values = Array.from(
      { length: 7 },
      () => grid[select(grid.length)],
    );
    if (select(7) === 0) {
      const j = select(3);
      trial[k].scope[j] = ["demo", "RP-02", "03452"][j];
    }
  }
  trial.consent = i % 31 !== 0;
  if (i % 13 === 0) trial.drop = 5001;
  if (i % 17 === 0) trial.cart++;
  if (i % 19 === 0) trial.cap--;
  for (const m of methods) {
    check(trial, m);
    count++;
  }
}
for (const k of ["drop", "cap", "cart"]) {
  for (const v of [0, NaN, Infinity, 1e9, false, "1", undefined, null, 0.5])
    assert.throws(() => report({ ...input, [k]: v }, "vote"));
}
for (const v of [null, 1, "true", undefined])
  assert.throws(() => report({ ...input, consent: v }, "single"));
for (const m of ["unanimous", 3, "", null])
  assert.throws(() => report(input, m));
for (const k of keys) {
  for (const x of [
    null,
    undefined,
    {},
    [1, 2],
    { scope: input[k].scope, values: new Array(k === "seller" ? 8 : 7) },
  ]) {
    assert.throws(() => report({ ...input, [k]: x }, "union"));
    assert.throws(() => toCSV(x, kind(k)));
  }
}
const s = toCSV(samples[0].seller, "seller"),
  a = toCSV(samples[0].A, "archive");
const broken = [
  s + "\n",
  s + s,
  s.slice(0, -7),
  s.replace("total_krw", "total"),
  s.replace("-3", "-2"),
  s.replace("-4", "-04"),
  s.replace(",0,", ",+0,"),
  s.replace("105000", ""),
  s.replace("100000", ""),
  s.replace("-5,", "-5,3,"),
  s.replace("Demo", "Other"),
  s.replace("RP-01", "RP-02"),
  s.replace("63122", "03501"),
  s.replaceAll("\n", "\r"),
  "\ufeff\ufeff" + s,
  {},
  null,
  ["1"],
  5,
  "",
  "0".repeat(4097),
  ...[
    "=12",
    "-5",
    "10,000",
    " 3",
    "4 ",
    "123.00",
    "0",
    "01",
    "-0",
    "1e5",
    "1\u0000",
    "１",
    "1\r0",
    "1000000000",
  ].map((v) => s.replace("105000", v)),
  ...["", "-aaa", "=CCC", "@here", "a".repeat(49), "a/b", "a,b", "ab해"].map(
    (v) => s.replaceAll("Demo", v),
  ),
  ...["", "AA123", "0", "100000", " 3026", "11111 "].map((v) =>
    s.replaceAll("63122", v),
  ),
];
for (const [i, x] of broken.entries())
  assert.throws(() => parseCSV(x, "seller"), undefined, "case " + i);
assert.throws(() => parseCSV(a, "seller"));
assert.throws(() => parseCSV(s, "archive"));
assert.throws(() => parseCSV(a, "other"));
assert.throws(() => parseCSV(a.replace("105000", "0"), "archive"));

const empty = parseCSV(a.replace(/,\d{6}\n/g, ",\n"), "archive");
assert.ok(empty.values.every((v) => v === null));
assert.deepEqual(
  evaluate({ ...input, A: empty, B: empty, C: empty }),
  Array(3).fill("hold"),
);
console.log(
  count +
    " method checks, " +
    samples.length +
    " examples and " +
    broken.length +
    " malformed seller inputs verified",
);
async function exercise() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 560, 780, 781, 900, 1099, 1100, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
      });
      const url = pathToFileURL(copy).href;
      const errors = [];
      page.setDefaultTimeout(4000);
      page.on("request", (request) => {
        if (request.url() !== url) errors.push(request.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const preset = (i) => page.locator('[data-i="' + i + '"]');

      const decision = async (codes) => {
        const expected =
          typeof codes === "string" ? Array(3).fill(codes) : codes;
        const actual = await page
          .locator("#cards [data-code]")
          .evaluateAll((nodes) => nodes.map((node) => node.dataset.code));
        assert.deepEqual(actual, expected, await at("cards").innerText());
      };
      const fits = async () => {
        const bad = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "main,header,footer,button,article,section,div,label,p,b,h1,h2,h3,table,td,th,input[inputmode]",
            ),
          ]
            .filter(
              (x) =>
                !x.classList.contains("sr") &&
                x.clientWidth > 0 &&
                x.scrollWidth > x.clientWidth + 2,
            )
            .map((x) => [
              x.id || x.tagName,
              x.value || x.textContent.trim().slice(0, 20),
              x.scrollWidth,
              x.clientWidth,
            ]),
        );
        assert.deepEqual(
          bad,
          [],
          "overflow at " + width + "px " + JSON.stringify(bad),
        );
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      };
      async function screenshot(tag) {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "stitch-" + tag + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      }

      async function exportFile(k) {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          at("save" + k).click(),
        ]);
        assert.equal(download.suggestedFilename(), "OfferWatch-" + k + ".csv");
        return fs.readFileSync(await download.path(), "utf8");
      }
      async function upload(source, text, name = "prices.csv") {
        await page.evaluate(() => {
          document.getElementById("feedback").textContent = "";
        });
        await at("load" + source).setInputFiles({
          name,
          mimeType: "text/csv",
          buffer: Buffer.from(text),
        });
        await page.waitForFunction(
          () => document.getElementById("feedback").textContent.length > 0,
        );
      }

      for (let i = 0; i < samples.length; i++) {
        if (i) await preset(i).click();
        await decision(expected[i]);
        assert.equal(await preset(i).getAttribute("aria-pressed"), "true");
        for (const m of methods) {
          await page.locator('[data-method="' + m + '"]').click();
          const r = report(samples[i], m);
          assert.equal(
            await page.locator("#" + m + "Strip .yes").count(),
            r.archiveCount,
          );
          const money = await page
            .locator("#prices td:last-child span")
            .allTextContents();
          assert.deepEqual(
            money,
            Array.from(r.days, (d) =>
              d.value === null ? "—" : d.value.toLocaleString("ko-KR"),
            ),
          );
        }
        await fits();
        if ([0, 1, 4].includes(i))
          await screenshot(["start", "conflict", "", "", "scope"][i]);
      }
      await preset(0).focus();
      await page.keyboard.press("Enter");
      await decision(expected[0]);
      assert.equal(await at("via6").innerText(), "B · C");
      for (const key of keys)
        assert.equal(await exportFile(key), toCSV(input[key], kind(key)));
      await at("consent").focus();
      await page.keyboard.press("Space");
      await decision("revoked");
      assert.equal(await at("adopt6").innerText(), "—");
      await page.keyboard.press("Space");
      await decision(expected[0]);
      await at("A6").fill("105000");
      await decision("candidate");
      await at("A6").fill("109000");
      await decision(expected[1]);
      await at("B6").fill("109000");
      await decision("conflict");
      await at("C6").fill("");
      await decision("conflict");
      await at("B6").fill("");
      await decision(["conflict", "conflict", "hold"]);
      await preset(0).click();
      for (const [key, v, code] of [
        ["cap", "99999", "skip"],
        ["cap", "105000", "skip"],
        ["drop", "5001", "skip"],
        ["cart", "99999", "cart"],
        ["seller0", "104999", "skip"],
      ]) {
        await at(key).fill(v);
        await decision(code);
        await preset(0).click();
      }
      for (const [key, v] of [
        ["cap", "0"],
        ["drop", "-1"],
        ["seller2", ""],
        ["today", "1e5"],
        ["A3", "01"],
        ["B4", "1,000"],
        ["C5", "000"],
      ]) {
        await at(key).fill(v);
        await decision("invalid");
        assert.equal(await at(key).getAttribute("aria-invalid"), "true");
        if (key === "B4") assert.equal(await at("saveB").isEnabled(), false);
        await preset(0).click();
      }
      for (const [data, name] of [
        [s + ".", "a.csv"],
        [s, "bad.txt"],
        ["x".repeat(4097), "over.csv"],
        [Buffer.from([255, 255]), "bad.csv"],
        [a, "bad.csv"],
      ]) {
        await upload("seller", data, name);
        assert.match(await at("feedback").innerText(), /유지/);
        await decision(expected[0]);
      }
      await upload("B", a);
      await decision("pending");
      assert.equal(await at("consent").isEnabled(), false);
      await preset(1).click();
      await decision(expected[1]);
      for (const k of keys) {
        await upload(
          k,
          "\ufeff" + toCSV(input[k], kind(k)).replaceAll("\n", "\r\n"),
        );
        if (k !== "C") await decision("pending");
      }
      await decision("revoked");
      assert.equal(await at("cart").inputValue(), "");
      assert.equal(await at("consent").isChecked(), false);
      await at("consent").check();
      await decision("invalid");
      await at("cart").fill("100000");
      await decision(expected[0]);
      await upload("B", toCSV(input.B, "archive").replaceAll("63122", "04524"));
      await decision("revoked");
      await at("cart").fill("100000");
      await at("consent").check();
      await decision("hold");
      assert.match(await at("scopeWarning").innerText(), /B/);
      assert.match(await at("BInfo").innerText(), /04524/);
      const long = (x) =>
        x
          .replaceAll("Demo", "S".repeat(48))
          .replaceAll("RP-01", "0".repeat(48))
          .replaceAll("63122", "01234")
          .replaceAll("105000", "999999999")
          .replaceAll("104000", "999999998")
          .replaceAll("100000", "999999990");
      for (const key of keys)
        await upload(key, long(toCSV(input[key], kind(key))));
      await at("cart").fill("999999990");
      await at("cap").fill("999999990");
      await at("drop").fill("9");
      await at("consent").check();
      await decision(expected[0]);
      await fits();
      for (const key of keys)
        assert.equal(await exportFile(key), long(toCSV(input[key], kind(key))));
      await at("review").click();
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "result",
      );
      await at("reset").click();
      await decision(expected[0]);
      await fits();
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px local comparison, input, scope, consent, keyboard, four CSV roundtrips passed",
      );
    }
  } finally {
    await browser.close();
  }
}
// Optional replay against the actual CLI library. Default data checks use only Node.
function comparePython() {
  let state = 739763;
  const pick = (n) =>
    (state = (Math.imul(state, 1103515245) + 12345) >>> 0) % n;
  const vary = (x) => {
    const slot = pick(9);
    if (slot < 2) return null;
    if (slot < 6) return x;
    if (slot < 8) return [1, 105000, 104999, 999999999][pick(4)];
    return Math.max(1, x - pick(4000) + pick(4000));
  };
  const lines = [];
  for (let i = 0; i < 8000; i++) {
    const data = clean(samples[pick(samples.length)]);
    if (i % 2 === 0) {
      data.cap = pick(5000000) + 1;
      data.drop = pick(10000) + 1;
      data.seller.values[7] = data.cap;
      for (let j = 0; j < 7; j++)
        data.seller.values[j] = data.cap + data.drop + pick(4000);
      data.cart = data.cap;
    }
    for (const k of reporters) {
      for (let j = 0; j < 7; j++)
        data[k].values[j] = vary(data.seller.values[j]);
      if (pick(8) === 0) data[k].scope[0] = "SHOP";
    }
    if (i % 25 === 0) data.consent = false;
    lines.push(
      JSON.stringify([
        toCSV(data.seller, "seller"),
        reporters.map((k) => toCSV(data[k], "archive")),
        data.cap,
        data.drop,
        data.cart,
        data.consent,
        methods.map((m) => [m, report(data, m).code]),
      ]),
    );
  }
  const compare = `
import json
import sys
from tools.offerwatch_renew_stitch import exercise

count = 0
for i, line in enumerate(sys.stdin):
    seller, files, cap, minimum, cart, consent, answers = json.loads(line)
    for method, expected in answers:
        result = exercise(seller.encode(), [f.encode() for f in files],
                          cap, minimum, cart, consent, method)
        if result != expected:
            raise ValueError((i, method, result, expected))
        count += 1
print(count)
`;
  const proc = require("node:child_process").spawn(
    "python3",
    ["-B", "-E", "-S", "-c", compare],
    {
      cwd: path.resolve(__dirname, ".."),
      stdio: ["pipe", "pipe", "inherit"],
      timeout: 90000,
    },
  );
  let total = "";
  proc.stdout.setEncoding("utf8");
  proc.stdout.on("data", (part) => {
    total += part;
  });
  proc.on("close", (code) => {
    assert.equal(code, 0);
    assert.equal(total.trim(), "24000");
    console.log("24000 seeded CSV comparisons with Python matched");
  });
  proc.stdin.end(lines.join("\n"));
}
if (process.argv.includes("--python")) comparePython();
else if (!process.argv.includes("--data-only"))
  exercise().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
