"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { runInNewContext } = require("node:vm");
const assert = require("node:assert/strict");
const file = path.resolve(__dirname, "../docs/renew-usual.ko.html");
const html = fs.readFileSync(file, "utf8");
const copy = process.env.OW_USUAL_COPY || file;
assert.equal(fs.readFileSync(copy, "utf8"), html);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|sessionStorage|indexedDB|XMLHttpRequest|sendBeacon)\b/i,
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { report, toCSV, parseCSV, samples, amount } = runInNewContext(
  model + "\n;({report,toCSV,parseCSV,samples,amount})",
);
const demo = [
  ["yes", "no", 1, 99000],
  ["yes", "yes", 7, 109000],
  ["no", "yes", 5, 104000],
  ["yes", "wait", 3, null],
  ["yes", "yes", 5, 105000],
];
assert.equal(samples.length, demo.length);
for (const [i, rows] of samples.entries()) {
  const result = report(rows, 100000, 5000);
  assert.deepEqual(
    [result.short, result.state, result.count, result.third],
    demo[i],
  );
  const raw = toCSV(rows);
  assert.equal(raw.trimEnd().split("\n").length, 9);
  for (const text of [
    raw,
    raw.trimEnd(),
    "\ufeff" + raw.replaceAll("\n", "\r\n"),
  ])
    assert.deepEqual([...parseCSV(text)], [...rows]);
}
// Compare with pessimistic and optimistic completions of every missing day.
// Missing yesterday is an explicit hold whenever the current total is in budget.
const choices = [null, 99000, 100000, 101000, 104000];
let checked = 0;
for (let code = 0; code < choices.length ** 7; code++) {
  const history = Array.from(
    { length: 7 },
    (_, i) => choices[Math.floor(code / choices.length ** i) % choices.length],
  );
  const current = 99000,
    limit = 100000,
    drop = 5000;
  const data = report([...history, current], limit, drop);
  const enough = (fill) =>
    history.map((x) => x ?? fill).filter((x) => x - current >= drop).length >=
    5;
  const shared =
    history[6] === null ? "wait" : history[6] <= limit ? "no" : null;
  assert.equal(
    data.short,
    shared || (history[6] - current >= drop ? "yes" : "no"),
  );
  assert.equal(
    data.state,
    shared || (enough(1) ? "yes" : enough(999999999) ? "wait" : "no"),
  );
  const ranked = (fill) =>
    history.map((x) => x ?? fill).sort((a, b) => a - b)[2];
  assert.equal(data.low, ranked(1));
  assert.equal(data.high, ranked(999999999));
  assert.equal(
    data.state,
    shared ||
      (data.low >= data.target
        ? "yes"
        : data.high < data.target
          ? "no"
          : "wait"),
  );
  if (history.includes(null)) assert.equal(data.third, null);
  else {
    assert.equal(data.third, [...history].sort((a, b) => b - a)[4]);
    assert.equal(
      data.state === "yes",
      history[6] > limit && data.third - current >= drop,
    );
  }
  checked++;
}
const sparse = [null, null, null, null, null, null, 999999999, 1];
assert.equal(report(sparse, 1, 999999999).state, "no");
assert.equal(report(sparse, 1, 999999998).state, "wait");
for (const previous of [null, 99999, 100000, 100001, 105000]) {
  const prices = [105000, 105000, 105000, 105000, 105000, 105000, previous];
  const tooHigh = report([...prices, 100001], 100000, 5000);
  assert.equal(tooHigh.state, "no");
  assert.equal(tooHigh.short, "no");
  const atLimit = report([...prices, 100000], 100000, 5000);
  assert.equal(
    atLimit.state,
    previous === null ? "wait" : previous > 100000 ? "yes" : "no",
  );
}
const csv = toCSV(samples[0]);
const broken = [
  "",
  csv + csv,
  csv + "\n",
  csv.slice(0, -7),
  csv.replace(",total_krw", ", total_krw"),
  csv.replace("-5,", "-6,"),
  csv.replace("-7,", "-07,"),
  csv.replace("-7,", "-7,1,"),
  csv.replace("0,99000\n", "0,\n"),
  csv.replace("-7,99000\n", ""),
  csv.replace("-3,", "-3 "),
  csv.replaceAll("\n", "\r"),
  "\ufeff\ufeff" + csv,
  "a".repeat(4097),
  null,
  [],
  1,
  ...[
    "0",
    "01",
    "-1",
    "1.0",
    "1e3",
    " 1",
    "9 ",
    "+123",
    "=1",
    "10,000",
    "1\u0000",
    "１",
    "1000000000",
    "9\r0",
  ].map((v) => csv.replace("99000", v)),
];
for (const [i, input] of broken.entries())
  assert.throws(() => parseCSV(input), undefined, "invalid " + i);
for (const bad of [
  0,
  -1,
  null,
  false,
  true,
  "1",
  1.5,
  NaN,
  Infinity,
  1000000000,
]) {
  assert.throws(() => report(samples[0], bad, 1));
  assert.throws(() => report(samples[0], 1, bad));
  assert.throws(() => report([...samples[0].slice(0, 7), bad], 1, 1));
}
for (const rows of [
  null,
  Array(8),
  Array(8).fill(null),
  [],
  [1],
  samples[0].slice(1),
  [...samples[0], 2],
])
  assert.throws(() => toCSV(rows));
assert.equal(amount("999999999"), 999999999);
assert.equal(
  report(Array(8).fill(999999999), 999999999, 999999999).target,
  1999999998,
);
console.log(
  checked +
    " weekly histories, " +
    demo.length +
    " examples and " +
    broken.length +
    " malformed imports checked",
);
async function browserChecks() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 621, 820, 901, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 920 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
      });
      const errors = [];
      const url = pathToFileURL(copy).href;
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const el = (id) => page.locator("#" + id);
      const chosen = (i) => page.locator('[data-case="' + i + '"]');
      const settle = () =>
        page.evaluate(
          () =>
            new Promise((done) =>
              requestAnimationFrame(() => requestAnimationFrame(() => done())),
            ),
        );
      async function fits() {
        await settle();
        const bad = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "main,section,header,button,.costs,input:not([type=file]),span,strong,div,p,footer,li,label,.rank",
            ),
          ]
            .filter(
              (x) => x.clientWidth > 0 && x.scrollWidth > x.clientWidth + 2,
            )
            .map((x) => [
              x.id || x.tagName,
              x.textContent.trim().slice(0, 25),
              x.clientWidth,
              x.scrollWidth,
            ]),
        );
        assert.deepEqual(
          bad,
          [],
          "overflow at " + width + ": " + JSON.stringify(bad),
        );
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
        const clipped = await el("graph").evaluate((g) =>
          [...g.querySelectorAll("text")]
            .filter((t) => {
              const b = t.getBBox();
              return (
                b.x < -1 ||
                b.y < -1 ||
                b.x + b.width > g.clientWidth + 1 ||
                b.y + b.height > g.clientHeight + 1
              );
            })
            .map((t) => t.textContent),
        );
        assert.deepEqual(
          clipped,
          [],
          "chart clipping at " + width + ": " + JSON.stringify(clipped),
        );
      }
      async function screenshot(state) {
        if (process.env.OW_PREVIEW && [1280, 320, 390].includes(width)) {
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "usual-" + state + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      }
      const upload = (text, name = "week.csv") =>
        el("upload").setInputFiles({
          name,
          mimeType: "text/csv",
          buffer: Buffer.isBuffer(text) ? text : Buffer.from(text),
        });
      async function download() {
        const [d] = await Promise.all([
          page.waitForEvent("download"),
          el("save").click(),
        ]);
        assert.equal(d.suggestedFilename(), "OfferWatch-week.csv");
        return fs.readFileSync(await d.path(), "utf8");
      }
      const verdict = async (state) =>
        assert.equal(await el("verdict").getAttribute("data-state"), state);
      for (const [i, [daily, week, count, third]] of demo.entries()) {
        if (i) await chosen(i).click();
        await verdict(week);
        assert.equal(await chosen(i).getAttribute("aria-pressed"), "true");
        assert.equal(
          await el("short").innerText(),
          daily === "yes" ? "알림 후보" : "알림 제외",
        );
        assert.equal(await page.locator("#week .hit").count(), count);
        assert.equal(await page.locator("#graph path").count(), count);
        assert.equal(
          await page.locator("#rank li").count(),
          third === null ? 0 : 7,
        );
        if (third !== null)
          assert.match(
            await page.locator("#rank .choice").textContent(),
            new RegExp(third.toLocaleString("ko-KR")),
          );
        assert.equal(await download(), toCSV(samples[i]));
        await fits();
        if ([0, 2, 3].includes(i))
          await screenshot(["start", "", "gradual", "gaps"][i]);
      }
      await chosen(4).focus();
      await page.keyboard.press("Enter");
      await el("cap").fill("99999");
      await verdict("no");
      assert.match(await el("reason").innerText(), /넘습니다/);
      await el("cap").fill("100000");
      await el("drop").fill("5001");
      await verdict("no");
      await el("drop").fill("5000");
      await verdict("yes");
      await el("p6").fill("");
      await verdict("wait");
      assert.match(await el("reason").innerText(), /어제/);
      await el("p6").fill("100000");
      await verdict("no");
      assert.match(await el("reason").innerText(), /이미/);
      await el("p6").fill("105000");
      await verdict("yes");
      for (const [id, value] of [
        ["cap", "0"],
        ["drop", "1e2"],
        ["p0", "-1"],
        ["p7", ""],
      ]) {
        const prior = await el(id).inputValue();
        await el(id).fill(value);
        await verdict("error");
        assert.equal(await el("figure").isVisible(), false);
        assert.equal(await el("publisher").isVisible(), false);
        assert.equal(await el(id).getAttribute("aria-invalid"), "true");
        assert.equal(await el("save").isDisabled(), true);
        if (width <= 900) {
          await el("jump").click();
          assert.equal(
            await page.evaluate(() => document.activeElement.id),
            id,
          );
        }
        await el(id).fill(prior);
        await verdict("yes");
      }
      await el("drop").fill("3000");
      await upload("\ufeff" + toCSV(samples[2]).replaceAll("\n", "\r\n"));
      await el("message").filter({ hasText: "열었습니다" }).waitFor();
      assert.equal(await el("source").innerText(), "내 CSV");
      assert.equal(await el("drop").inputValue(), "3000");
      await el("review").click();
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "watch",
      );
      await verdict("yes");
      for (const [input, name] of [
        [csv, "wrong.txt"],
        [Buffer.from([255])],
        ["x".repeat(4097)],
        [csv + csv],
        [csv.replace("99000", "=2")],
      ]) {
        await upload(input, name);
        await el("message").filter({ hasText: "유지했습니다." }).waitFor();
        assert.match(await el("message").innerText(), /기존 입력/);
        assert.equal(await el("p6").inputValue(), "101000");
      }
      assert.equal(await download(), toCSV(samples[2]));
      await upload(toCSV([null, null, null, null, null, null, null, 1]));
      await el("message").filter({ hasText: "열었습니다" }).waitFor();
      await verdict("wait");
      assert.equal(await page.locator("#week .gap").count(), 7);
      await fits();
      const max = 999999999;
      await upload(toCSV([max, max, 1, max, max, max, max, max]));
      await el("p7").filter({ visible: true }).waitFor();
      await page.waitForFunction(
        () => document.getElementById("p7").value === "999999999",
      );
      await el("cap").fill(String(max));
      await el("drop").fill(String(max));
      await verdict("no");
      await fits();
      await chosen(0).click();
      assert.equal(await el("drop").inputValue(), "5000");
      assert.equal(await download(), csv);
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px chart, weekly rule, keyboard, CSV import and export, validation and offline checks passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserChecks().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
