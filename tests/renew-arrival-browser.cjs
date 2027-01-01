"use strict";
const assert = require("node:assert/strict");
const { runInNewContext } = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const pageFile = path.resolve(__dirname, "../docs/renew-arrival.ko.html");
const copy = process.env.OW_ARRIVAL_COPY || pageFile;
const html = fs.readFileSync(pageFile, "utf8");
assert.equal(fs.readFileSync(copy, "utf8"), html);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|sessionStorage|indexedDB|XMLHttpRequest|sendBeacon)\b/i,
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { samples, report, parseCSV, toCSV } = runInNewContext(
  model + "\n;({samples,report,parseCSV,toCSV})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const expected = ["candidate", "conflict", "hold", "conflict", "scope", "cart"];
assert.equal(samples.length, expected.length);
const boundaries = ["seller", "archive"];
for (const [i, item] of samples.entries()) {
  assert.equal(report(item).code, expected[i]);
  assert.equal(report({ ...item, consent: false }).code, "revoked");
  for (const from of boundaries) {
    const csv = toCSV(item[from], from);
    for (const data of [
      csv,
      csv.trimEnd(),
      "\ufeff" + csv.replaceAll("\n", "\r\n"),
    ]) {
      assert.deepEqual(clean(parseCSV(data, from)), clean(item[from]));
    }
  }
}
const trial = clean(samples[0]);
const cases = [null, 99000, 104999, 105000, 105001];
let n = 0;
for (let code = 0; code < cases.length ** 7; code++) {
  const history = Array.from(
    { length: 7 },
    (_, i) => cases[Math.floor(code / cases.length ** i) % cases.length],
  );
  trial.archive.values = history;
  const value = report(trial);
  const completes = (fill) =>
    history.map((x) => x ?? fill).sort((a, b) => a - b)[2] >= 105000;
  const answer =
    history[6] === null
      ? "hold"
      : history[6] !== 105000
        ? "conflict"
        : completes(1)
          ? "candidate"
          : completes(999999999)
            ? "hold"
            : "conflict";
  assert.equal(value.code, answer);
  assert.equal(
    value.archiveCount,
    history.filter((x) => x !== null && x >= 105000).length,
  );
  n++;
}
const check = (props) => report({ ...samples[0], ...props }).code;
for (const part of [0, 1, 2]) {
  const archive = clean(samples[0].archive);
  archive.scope[part] = ["demo", "rp-01", "04524"][part];
  const mixed = { archive, cart: 111000, cap: 50000 };
  assert.equal(check(mixed), "scope");
  assert.equal(check({ ...mixed, consent: false }), "revoked");
}
assert.equal(check({ cap: 99999 }), "skip");
assert.equal(check({ cap: 105000 }), "skip");
assert.equal(check({ drop: 5001 }), "skip");
assert.equal(check({ drop: 5000 }), "candidate");
assert.equal(check({ drop: 999999999 }), "skip");
assert.equal(check({ cart: 100001, cap: 99999 }), "cart");
assert.equal(check({ cap: 99999, archive: samples[2].archive }), "skip");
const archive = (values) => ({ scope: trial.archive.scope, values });
assert.equal(
  check({
    archive: archive([null, null, 106000, 107000, 106000, 106000, 105000]),
  }),
  "candidate",
);
assert.equal(
  check({
    archive: archive([106000, 106000, 106000, 106000, 106000, 106000, null]),
  }),
  "hold",
);
assert.equal(
  check({ archive: archive([1, 1, 1, null, null, null, 105000]) }),
  "conflict",
);
assert.equal(
  check({ archive: archive([null, null, null, null, null, null, 105000]) }),
  "hold",
);
for (const key of ["cap", "drop", "cart"]) {
  for (const value of [
    0,
    -1,
    "1",
    null,
    undefined,
    1.1,
    1000000000,
    true,
    NaN,
    Infinity,
  ])
    assert.throws(() => check({ [key]: value }));
}
for (const v of [0, 1, null, "yes", "false", undefined])
  assert.throws(() => check({ consent: v }));
for (const from of boundaries) {
  for (const v of [
    [],
    null,
    { scope: [], values: null },
    { scope: trial.seller.scope, values: Array(from === "seller" ? 8 : 7) },
  ]) {
    assert.throws(() => check({ [from]: v }));
    assert.throws(() => toCSV(v, from));
  }
}
const s = toCSV(samples[0].seller, "seller");
const a = toCSV(samples[0].archive, "archive");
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
const emptyArchive = parseCSV(a.replace(/\d{6}\n/g, "\n"), "archive");
assert.ok(emptyArchive.values.every((x) => x === null));
console.log(
  n +
    " archive histories, " +
    samples.length +
    " examples and " +
    broken.length +
    " malformed seller inputs verified",
);
async function exercise() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 490, 800, 801, 986, 1280]) {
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
      const decision = async (code) =>
        assert.equal(
          await at("decision").getAttribute("data-code"),
          code,
          await at("reason").innerText(),
        );
      const fits = async () => {
        const bad = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "main,header,footer,button,span,section,div,label,p,b,h1,h2,h3,table,td,th,input[inputmode]",
            ),
          ]
            .filter(
              (x) => x.clientWidth > 0 && x.scrollWidth > x.clientWidth + 2,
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
              "arrival-" + tag + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      }
      async function exportFile(key) {
        const label = key === "seller" ? "Seller" : "Archive";
        const [down] = await Promise.all([
          page.waitForEvent("download"),
          at("save" + label).click(),
        ]);
        assert.equal(down.suggestedFilename(), "OfferWatch-" + key + ".csv");
        return fs.readFileSync(await down.path(), "utf8");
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
      for (const [i, item] of samples.entries()) {
        if (i) await preset(i).click();
        await decision(expected[i]);
        assert.equal(await preset(i).getAttribute("aria-pressed"), "true");
        assert.equal(await at("sellerOnly").innerText(), "조건 충족");
        assert.equal(await page.locator("#sellerStrip i.yes").count(), 5);
        assert.equal(
          await page.locator("#archiveStrip i.yes").count(),
          report(item).archiveCount ?? 0,
        );
        assert.equal(await page.locator("#prices tr").count(), 7);
        await fits();
        if ([0, 1, 2, 4].includes(i))
          await screenshot(["start", "changed", "gap", "", "different"][i]);
      }
      await preset(0).focus();
      await page.keyboard.press("Enter");
      await decision("candidate");
      await at("consent").focus();
      await page.keyboard.press("Space");
      await decision("revoked");
      assert.equal(await at("archiveCount").innerText(), "—");
      await page.keyboard.press("Space");
      await decision("candidate");
      for (const key of boundaries)
        assert.equal(await exportFile(key), toCSV(samples[0][key], key));
      await at("cap").fill("99999");
      await decision("skip");
      await at("cap").fill("100000");
      await at("drop").fill("5001");
      await decision("skip");
      await at("drop").fill("5000");
      await decision("candidate");
      await at("archive6").fill("");
      await decision("hold");
      assert.match(await at("reason").textContent(), /어제/);
      await at("archive6").fill("109000");
      await decision("conflict");
      await at("archive6").fill("105000");
      await decision("candidate");
      await at("archive0").fill("");
      await decision("hold");
      await at("archive0").fill("104999");
      await decision("conflict");
      await at("archive0").fill("105000");
      await decision("candidate");
      await at("cart").fill("101000");
      await decision("cart");
      await at("cart").fill("100000");
      await decision("candidate");
      for (const [id, bad] of [
        ["today", "0"],
        ["seller3", ""],
        ["cap", "-1"],
        ["drop", "1e4"],
        ["archive0", "01"],
        ["cart", "100,000"],
      ]) {
        await at(id).fill(bad);
        await decision("invalid");
        assert.equal(await at(id).getAttribute("aria-invalid"), "true");
        assert.equal(await at("sellerOnly").innerText(), "확인 전");
        if (id === "seller3")
          assert.equal(await at("saveSeller").isEnabled(), false);
        if (id === "archive0")
          assert.equal(await at("saveArchive").isEnabled(), false);
        await preset(0).click();
        await decision("candidate");
      }
      for (const [data, name] of [
        [s + ".", "d.csv"],
        [s, "price.txt"],
        ["1".repeat(4097), "x.csv"],
        [Buffer.from([255, 255]), "x.csv"],
        [a, "bad.csv"],
      ]) {
        await upload("Seller", data, name);
        assert.match(await at("feedback").innerText(), /유지/);
        await decision("candidate");
      }
      await upload("Seller", "\ufeff" + s.replaceAll("\n", "\r\n"));
      await decision("pending");
      assert.equal(await at("consent").isEnabled(), false);
      assert.equal(await at("cart").inputValue(), "");
      await upload("Archive", a);
      await decision("revoked");
      assert.equal(await at("consent").isChecked(), false);
      await at("consent").check();
      await decision("invalid");
      await at("cart").fill("100000");
      await decision("candidate");
      await upload("Archive", a.replaceAll("63122", "04524"));
      await at("cart").fill("100000");
      await at("consent").check();
      await decision("scope");
      assert.match(await at("archiveInfo").textContent(), /04524/);
      const long = (x) =>
        x
          .replaceAll("Demo", "S".repeat(48))
          .replaceAll("RP-01", "0".repeat(48))
          .replaceAll("63122", "04524")
          .replaceAll("105000", "999999999")
          .replaceAll("104000", "999999998")
          .replaceAll("100000", "999999990");
      await upload("Archive", long(a));
      await upload("Seller", long(s));
      await at("cart").fill("999999990");
      await at("cap").fill("999999990");
      await at("drop").fill("9");
      await at("consent").check();
      await decision("candidate");
      await fits();
      assert.equal(await exportFile("archive"), long(a));
      await preset(0).click();
      await decision("candidate");
      await upload("Archive", a);
      await decision("pending");
      await preset(2).click();
      await decision("hold");
      if (width <= 800) {
        await at("review").click();
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "result",
        );
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px local comparison, consent, scope, keyboard, errors and two-file roundtrip passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  exercise().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
