"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-stockbell.ko.html"),
  copy = process.env.OW_STOCKBELL_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const {
  SAMPLE,
  observed,
  DEFAULTS,
  parse,
  compare,
  replay,
  diagnose,
  field,
  LIMIT,
  DAY,
  MAX_PRICE,
  POLICIES,
  exportCsv,
} = runInNewContext(
  model +
    "\n;({SAMPLE,observed,DEFAULTS,parse,compare,replay,diagnose,field,LIMIT,DAY,MAX_PRICE,POLICIES,exportCsv})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const sample = parse(SAMPLE),
  base = compare(sample, 100000, 100, 0),
  limited = compare(sample, 100000, 100, 1200);
assert.deepEqual(clean(DEFAULTS), { cap: 100000, delay: 100, cooldown: 0 });
assert.deepEqual(clean(base.methods), {
  price: {
    issued: 2,
    timely: 2,
    missed: 5,
    unsupported: 0,
    late: 1,
    short: 0,
    blocked: 0,
  },
  any: {
    issued: 8,
    timely: 5,
    missed: 2,
    unsupported: 2,
    late: 1,
    short: 2,
    blocked: 0,
  },
  confirmed: {
    issued: 6,
    timely: 5,
    missed: 2,
    unsupported: 0,
    late: 1,
    short: 1,
    blocked: 0,
  },
});
assert.equal(base.events[0].end, 1300);
assert.equal(base.events[4].end, 5420);
assert.deepEqual(clean(diagnose(limited).groups.rescued), [3, 6]);
assert.equal(diagnose(base).decisions.confirmed[6].remaining, 500);
assert.equal(diagnose(base).decisions.confirmed[6].action, "timely");
assert.equal(diagnose(base).decisions.confirmed[7].action, "late");
assert.equal(
  replay(base.events, "any", 100, 1100).decisions[3].action,
  "timely",
);
assert.equal(
  replay(base.events, "any", 100, 1101).decisions[3].action,
  "blocked",
);
assert.equal(field("cap", "100,000"), 100000);
for (const text of ["-1", "0.1", "01", "1,00", "1e3", "", " 1", "3000000001"])
  assert.equal(field("cap", text), null);
for (const args of [
  [1, 0, -1],
  [1, DAY + 1, 0],
  [0, 0, 0],
  [MAX_PRICE + 1, 0, 0],
  [1, 1.5, 0],
])
  assert.throws(() => compare(sample, ...args));
const csv = (rows) => "ms,total,state\n" + rows + "\n";
assert.deepEqual(clean(diagnose(base).groups.short), [4, 5]);
// An early release can both suppress and restore price hits by shifting the cooldown.
const shifted = csv(
  "0,,held\n100,1,ready\n200,2,ready\n900,1,ready\n1520,2,ready\n1700,1,ready\n2300,,end",
);
const changes = diagnose(compare(parse(shifted), 1, 0, 1000)).groups;
assert.deepEqual(clean(changes.gained), []);
assert.deepEqual(clean(changes.lost), [1]);
assert.deepEqual(clean(changes.shifted), [2]);
const edge = csv("0,,held\n1,3000000000,ready\n86400000,,end");
const large = csv(
  Array.from(
    { length: 4095 },
    (_, i) => i + [",,held", ",1000,ready", ",,unknown", ",2,ready"][i % 4],
  ).join("\n") + "\n4095,,end",
);
assert.equal(parse(large).length, 4096);
assert.deepEqual(parse("\uFEFF" + SAMPLE.replaceAll("\n", "\r\n")), sample);
assert.equal(parse(csv('"0","","held"\n"1",,"end"')).length, 2);
for (const rows of [
  "0,,end",
  "0,,held\n1,,held",
  "1,,held\n2,,end",
  "0,,held\n0,,end",
  "0,,held\n01,,end",
  "0,,held\n86400001,,end",
  "0,,end\n1,,end",
  "0,1,ready\n1,1,end",
  "0,,held\n1,,end\n",
  "0,,held\r1,,end",
  "0,,held\n1,,end,",
  "0,,bad\n1,,end",
  ...[
    "1,held",
    "1,unknown",
    ",ready",
    "0,ready",
    "-1,ready",
    "3000000001,ready",
    "01,ready",
    "=A1,ready",
  ].map((x) => "0," + x + "\n1,,end"),
])
  assert.throws(() => parse(csv(rows)));
for (const bad of [
  "a".repeat(LIMIT + 1),
  SAMPLE.replace("state", "extra"),
  large.replace("4095,,end", "4095,,held\n4096,,end"),
])
  assert.throws(() => parse(bad));
assert.throws(() => exportCsv(base, "=1+1"));
const measured = observed && compare(parse(observed), 100000, 100, 0);
if (observed)
  assert.deepEqual(
    clean(
      POLICIES.map((p) => [
        measured.methods[p].timely,
        measured.methods[p].unsupported,
      ]),
    ),
    [
      [3, 0],
      [10, 3],
      [10, 0],
    ],
  );
for (let mask = 0; mask < 1024; mask++) {
  const history = Array.from(
    { length: 5 },
    (_, i) =>
      500 * i +
      [",1,ready", ",2,ready", ",,held", ",,unknown"][(mask >> (2 * i)) & 3],
  );
  const result = compare(
    parse(csv(history.join("\n") + "\n2500,,end")),
    1,
    0,
    0,
  );
  const { price, any, confirmed } = result.methods;
  assert.equal(confirmed.unsupported, 0);
  assert.equal(confirmed.timely, any.timely);
  assert.equal(confirmed.issued + any.unsupported, any.issued);
  assert.ok(confirmed.timely >= price.timely);
  for (const score of Object.values(result.methods))
    assert.equal(score.missed + score.timely, confirmed.timely);
}
console.log("StockBell boundaries + 1024 stock histories passed");
if (process.argv.includes("--parity")) {
  const dir = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "ow-stockbell-"),
  );
  const file = path.join(dir, "case.csv");
  try {
    let n = 0;
    for (const text of [
      SAMPLE,
      observed,
      large,
      edge,
      "\uFEFF" + SAMPLE.replaceAll("\n", "\r\n"),
    ].filter(Boolean)) {
      fs.writeFileSync(file, text);
      for (const args of [
        [100000, 100, 0],
        [100000, 100, 1200],
        [95000, 0, DAY],
        [MAX_PRICE, 0, 0],
        [1, DAY, DAY],
        [99999, 101, 1100],
      ]) {
        const expected = JSON.parse(
          require("node:child_process").execFileSync(
            "python3",
            [
              "-I",
              "-B",
              "-S",
              path.resolve("tools/offerwatch_renew_stockbell_compare.py"),
              file,
              ...args.map(String),
            ],
            { encoding: "utf8", timeout: 5000 },
          ),
        );
        assert.deepEqual(clean(compare(parse(text), ...args)), expected);
        n++;
      }
    }
    console.log(n + " Python/JS reports matched");
  } finally {
    fs.rmSync(file, { force: true });
    fs.rmdirSync(dir);
  }
}

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 365, 366, 390, 500, 501, 700, 701, 840, 841, 980, 981, 1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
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
      const at = (k) => page.locator("#" + k),
        content = (k) => at(k).textContent(),
        click = (k) => at(k).click();

      const fit = async () => {
        const issues = await page.evaluate(() => {
          const over = [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,a,form,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
            ),
          ]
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
            ]);
          return over;
        });
        assert.deepEqual(
          issues,
          [],
          width + "px overflow " + JSON.stringify(issues),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "stockbell-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const check = async (result, type) => {
        const m = result.methods;
        assert.equal(
          await content("priceHits"),
          "적시 " + m.price.timely + "건",
        );
        assert.equal(
          await content("confirmedHits"),
          "적시 " + m.confirmed.timely + "건",
        );
        assert.equal(await content("anySent"), "발송 " + m.any.issued + "건");
        assert.equal(
          await content("confirmedSent"),
          "발송 " + m.confirmed.issued + "건",
        );
        assert.equal(await content("badge"), type);
        assert.ok(await at("report").isVisible());
      };
      const upload = async (bytes) =>
        at("file").setInputFiles({
          name: "private-case.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(bytes),
        });
      const download = async (id, name, expected) => {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          click(id),
        ]);
        assert.equal(download.suggestedFilename(), name);
        assert.equal(fs.readFileSync(await download.path(), "utf8"), expected);
      };
      await check(base, "가상 예시");
      assert.match(await content("basis"), /대상 7건/);
      assert.ok(await at("cartbell").isHidden());
      await preview("start");
      await page.locator('#quick button[data-ms="1200"]').click();
      await check(limited, "가상 예시");
      await page.locator("#tradeoff button").click();
      assert.equal(await at("pick").inputValue(), "3");
      assert.match(await content("decisions"), /간격 차단/);
      await page.locator("#decisions button").first().click();
      assert.equal(await at("pick").inputValue(), "2");
      assert.match(await content("decisions"), /근거 없음/);
      await click("previous");
      await click("next");
      await click("defaults");
      await at("pick").selectOption("0");
      assert.match(await content("scene"), /재확인 1회/);
      await at("pick").selectOption("7");
      assert.match(await content("decisions"), /검토 지연/);
      await at("delay").fill("101");
      await at("cooldown").fill("1,200");
      await click("apply");
      await check(compare(sample, 100000, 101, 1200), "가상 예시");
      await click("defaults");
      await at("cap").fill("0");
      await at("cap").press("Enter");
      assert.ok(await at("error").isVisible());
      assert.ok(await at("save").isDisabled());
      await at("cap").fill("1");
      await click("apply");
      assert.ok(await at("empty").isVisible());
      await click("defaults");
      if (observed) {
        await click("lab");
        await check(measured, "매장 기록");
        assert.ok(await at("labInfo").isVisible());
        await preview("lab");
        if (width === 1280)
          await download(
            "save",
            "StockBell-results.csv",
            exportCsv(measured, "observed"),
          );
        await click("sample");
      } else assert.ok(await at("lab").isDisabled());
      if (width === 1280) await download("download", "sample.csv", SAMPLE);
      await upload(SAMPLE);
      await page.locator("#badge", { hasText: "내 CSV" }).waitFor();
      await check(base, "내 CSV");
      await page.locator("#rules summary").click();
      await page.locator("#guide summary").click();
      await fit();
      assert.ok(!(await page.content()).includes("private-case.csv"));
      if (width === 1280) {
        await download(
          "save",
          "StockBell-results.csv",
          exportCsv(base, "local"),
        );
        await upload(large);
        await page.locator("#status", { hasText: "4,095행" }).waitFor();
        await fit();
      }
      for (const invalid of [
        SAMPLE.replace("held", "secret-value"),
        Buffer.from([255]),
        Buffer.alloc(LIMIT + 1),
      ]) {
        await upload(invalid);
        await at("error").waitFor({ state: "visible" });
        assert.ok(await at("report").isHidden());
        assert.equal(await content("scores"), "");
        assert.ok(await at("save").isDisabled());
        assert.ok(!(await page.content()).includes("secret-value"));
      }
      await click("sample");
      await click("clear");
      assert.ok(await at("report").isHidden());
      await upload(large);
      await click("sample");
      await check(base, "가상 예시");
      await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      assert.ok(await at("report").isHidden());
      assert.equal(await content("scene"), "");
      const kit = html.match(/const kit =\s*"([^"]*)"/)[1];
      if (kit) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-StockBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px stockbell interaction checks passed");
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
