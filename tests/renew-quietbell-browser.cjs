"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-quietbell.ko.html"),
  copy = process.env.OW_QUIETBELL_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
assert.match(html, /id="shop"/);
assert.match(html, /href="#shop"/);
const {
  SAMPLE,
  STREAM,
  DEFAULTS,
  KEYS,
  LIMIT,
  DAY,
  MAX_PRICE,
  readField,
  parse,
  compare,
  attempt,
  alternatives,
  summaryCsv,
} = runInNewContext(
  model +
    "\n;({SAMPLE,STREAM,DEFAULTS,KEYS,LIMIT,DAY,MAX_PRICE,readField,parse,compare,attempt,alternatives,summaryCsv})",
);
const clean = (value) => JSON.parse(JSON.stringify(value));
const samplePath = path.resolve(
  __dirname,
  "../examples/renew-quietbell/sample.csv",
);
assert.equal(SAMPLE, fs.readFileSync(samplePath, "utf8"));
const streamPath = path.join(path.dirname(samplePath), "stream.csv");
assert.equal(STREAM, fs.readFileSync(streamPath, "utf8"));
const streamRows = parse(STREAM),
  measured = compare(streamRows, 100000, 2000, 300);
assert.deepEqual(
  [streamRows.length, measured.publications, measured.until],
  [199, 197, 11129],
);
assert.deepEqual(clean(measured.methods), {
  all: { wakes: 197, hits: 3, missed: 1 },
  watched: { wakes: 37, hits: 3, missed: 1 },
  drop: { wakes: 12, hits: 3, missed: 1 },
  entry: { wakes: 4, hits: 3, missed: 1 },
  periodic: { wakes: 5, hits: 1, missed: 3 },
});
assert.equal(alternatives(measured).faster, 238);
assert.equal(alternatives(measured).safePeriod, 500);
assert.equal(LIMIT, 1048576);
assert.equal(DAY, 86400000);
assert.equal(MAX_PRICE, 3000000000);
assert.deepEqual(clean(DEFAULTS), { cap: 100000, period: 2000, lag: 300 });
const rows = parse(SAMPLE),
  base = compare(rows, 100000, 2000, 300);
assert.deepEqual([base.publications, base.until], [38, 12000]);
assert.deepEqual(clean(base.methods), {
  all: { wakes: 38, hits: 5, missed: 1 },
  watched: { wakes: 22, hits: 5, missed: 1 },
  drop: { wakes: 13, hits: 5, missed: 1 },
  entry: { wakes: 6, hits: 5, missed: 1 },
  periodic: { wakes: 5, hits: 2, missed: 4 },
});
assert.deepEqual(clean(base.episodes.map((e) => [e.start, e.end, e.price])), [
  [650, 1350, 98000],
  [2550, 2780, 99000],
  [3800, 4900, 100000],
  [7100, 7900, 91000],
  [8250, 9150, 99000],
  [9860, 10700, 99500],
]);
assert.deepEqual(clean(attempt(rows, base, base.episodes[0])), {
  wake: 650,
  ready: 950,
  price: 95000,
  hit: true,
  remaining: 400,
});
assert.deepEqual(clean(attempt(rows, base, base.episodes.at(-1), true)), {
  wake: 10000,
  ready: 10300,
  price: 98000,
  hit: true,
  remaining: 400,
});
assert.deepEqual(clean(alternatives(base)), {
  min: 0,
  max: 3,
  safePeriod: 400,
  safeWakes: 29,
  faster: 229,
  improved: 6,
});
assert.deepEqual(clean(compare(rows, 100000, 400, 300).methods.periodic), {
  wakes: 29,
  hits: 5,
  missed: 1,
});
assert.equal(compare(rows, 100000, 2000, 229).methods.entry.hits, 6);
assert.equal(compare(rows, 100000, 2000, 230).methods.entry.hits, 5);
assert.deepEqual(
  clean(
    compare(
      rows.map((r) => ({ ...r, other: null })),
      100000,
      2000,
      300,
    ),
  ),
  clean(base),
);
assert.match(summaryCsv(base), /100000,2000,300,12000,38,6,all,38,5,1,33\r\n/);
assert.match(
  summaryCsv(base),
  /100000,2000,300,12000,38,6,periodic,5,2,4,3\r\n/,
);
assert.doesNotMatch(summaryCsv(base), /99500|98000|watched,other/);
assert.match(
  summaryCsv(measured, "stream"),
  /stream,simulation,100000,2000,300,11129,197,4,entry,4,3,1,1/,
);
assert.throws(() => summaryCsv(measured, "=command"));
const csv = (...lines) => ["ms,watched,other", ...lines].join("\n") + "\n";
const quoted =
  "\uFEFF" +
  SAMPLE.trimEnd()
    .split("\n")
    .map((line) =>
      line
        .split(",")
        .map((v) => '"' + v + '"')
        .join(","),
    )
    .join("\r\n");
assert.deepEqual(clean(parse(quoted)), clean(rows));
const empty = csv("0,,", "1,,");
assert.equal(compare(parse(empty), 100000, 1, 0).methods.periodic.wakes, 0);
const long = csv(
  "0,3000000000,",
  "1,2999999999,3000000000",
  "86400000,2999999999,3000000000",
);
const longest = compare(parse(long), 2999999999, 1, 0);
assert.deepEqual(clean(longest.methods.periodic), {
  wakes: 86399999,
  hits: 1,
  missed: 0,
});
assert.equal(alternatives(longest).safePeriod, DAY - 1);
assert.deepEqual(
  clean(alternatives(compare(parse(long), 2999999999, DAY, DAY))),
  {
    min: 0,
    max: 0,
    safePeriod: null,
    safeWakes: null,
    faster: 86399998,
    improved: 1,
  },
);
const tiny = csv("0,101,", "1,100,", "2,100,");
const closed = compare(parse(tiny), 100, 2, 1);
assert.equal(closed.methods.periodic.wakes, 0);
assert.equal(closed.methods.entry.hits, 0);
assert.equal(alternatives(closed).faster, 0);
const changed = csv(
  "0,101,",
  "2,100,",
  "3,,",
  "4,90,",
  "5,110,",
  "6,99,",
  "7,99,",
  "8,99,",
);
assert.deepEqual(clean(compare(parse(changed), 100, 2, 0).methods), {
  all: { wakes: 6, hits: 2, missed: 0 },
  watched: { wakes: 5, hits: 2, missed: 0 },
  drop: { wakes: 2, hits: 2, missed: 0 },
  entry: { wakes: 2, hits: 2, missed: 0 },
  periodic: { wakes: 3, hits: 2, missed: 0 },
});
const maximum = csv(
  ...Array.from({ length: 4096 }, (_, i) =>
    [i, i === 4095 ? 101 : i % 2 ? 100 : 101, 1].join(","),
  ),
);
assert.equal(compare(parse(maximum), 100, 1, 0).episodes.length, 2047);
assert.throws(() => parse(maximum + "4096,101,1\n"));
for (const bad of [
  "",
  SAMPLE + "\n",
  SAMPLE.replace("watched", "Watched"),
  SAMPLE.replace("0,120000", "1,120000"),
  SAMPLE.replace("0,120000", "0,120000\r"),
  "\uFEFF" + quoted,
  "a".repeat(LIMIT + 1),
  csv(),
  csv("0,1,1"),
  csv("0,1,1", "0,1,1"),
  csv("0,,", "3,,", "2,,"),
  csv("0,1,1", "1,1,2"),
  csv("0,1,1", "1,2,1"),
  csv("0,1,1", "1,1,"),
  csv("0,,", "86400001,,"),
  csv("0,1", "1,1"),
  csv("0,,,", "1,,,"),
  ...[
    "0.1",
    "-1",
    "+12",
    " 4",
    "01",
    "1,2",
    "1e5",
    "<private>",
    "=5",
    "NaN",
    "1 ",
    "{}",
    "null",
    '1"',
    "\t",
    "\u0000",
    "가",
    "3000000001",
  ].flatMap((x) => [
    csv("0,,", x + ",,"),
    csv("0," + x + ",", "1," + x + ","),
    csv("0,," + x, "1,," + x),
  ]),
  csv("0,0,", "1,0,"),
  csv("0,,0", "1,,0"),
])
  assert.throws(() => parse(bad), undefined, bad.slice(0, 100));
for (const args of [
  [0, 1, 0],
  [1, 0, 0],
  [1, 1, -1],
  [1, 1, DAY + 1],
  [MAX_PRICE + 1, 1, 1],
  [1, DAY + 1, 1],
  [true, 1, 0],
  [1, 1, 0.1],
  ["100", 2, 0],
])
  assert.throws(() => compare(rows, ...args));
for (const bad of [
  "0",
  "000",
  " 12",
  "-5",
  "1.2",
  "1,0",
  "123,00",
  "1e3",
  "1,000,000,0000",
  "3,000,000,001",
  "",
])
  assert.equal(readField(bad, "cap"), null);
assert.equal(readField("3,000,000,000", "cap"), MAX_PRICE);
assert.equal(readField("86,400,000", "period"), DAY);
assert.equal(readField("0", "lag"), 0);
assert.equal(readField("0", "period"), null);
// Independent check: expand every millisecond on a small clock and evaluate actual wake lists.
// Unknown, below, equal and over are all distinct. Phases are exhaustively enumerated here only.
function oracle(prices, period, lag) {
  const times = [0, 1, 3, 5, 8],
    until = 10;
  const input = times.map((ms, i) => ({
    ms,
    watched: prices[i],
    other: 100 + i,
  }));
  input.push({ ms: until, watched: prices[4], other: 104 });
  const result = compare(input, 100, period, lag);
  const wakes = { all: [], watched: [], drop: [], entry: [], periodic: [] },
    states = Array(until);
  let previous = prices[0],
    start = null;
  for (let t = 1; t < until; t++) {
    if (t % period === 0) wakes.periodic.push(t);
    const i = times.indexOf(t);
    if (i > 0) {
      const price = prices[i];
      wakes.all.push(t);
      if (previous !== price) wakes.watched.push(t);
      if (price !== null && price < previous) wakes.drop.push(t);
      if (previous > 100 && price !== null && price <= 100) {
        start = t;
        wakes.entry.push(t);
      }
      if (price === null || price > 100) start = null;
      previous = price;
    }
    states[t] = start;
  }
  function hits(timeList, delay) {
    const found = new Set();
    for (const t of timeList)
      if (states[t] !== null && states[t] === states[t + delay])
        found.add(states[t]);
    return found.size;
  }
  for (const key of KEYS) {
    const score = result.methods[key];
    assert.equal(score.wakes, wakes[key].length);
    assert.equal(score.hits, hits(wakes[key], lag));
    assert.equal(score.hits + score.missed, wakes.entry.length);
  }
  function range(p) {
    const counts = [];
    for (let offset = 1; offset <= p; offset++) {
      const list = [];
      for (let t = offset; t < until; t += p) list.push(t);
      counts.push(hits(list, lag));
    }
    return [Math.min(...counts), Math.max(...counts)];
  }
  const plan = alternatives(result);
  assert.deepEqual([plan.min, plan.max], range(period));
  if (plan.safePeriod !== null)
    assert.equal(range(plan.safePeriod)[0], result.methods.entry.hits);
  else assert.equal(result.methods.entry.hits, 0);
  if (plan.faster !== null) {
    assert.equal(hits(wakes.entry, plan.faster), plan.improved);
    assert.ok(plan.improved > result.methods.entry.hits);
    assert.equal(hits(wakes.entry, plan.faster + 1), result.methods.entry.hits);
  } else assert.equal(result.methods.entry.missed, 0);
}
let combinations = 0;
for (let mask = 0; mask < 1024; mask++) {
  const prices = Array.from(
    { length: 5 },
    (_, i) => [null, 99, 100, 101][(mask >> (2 * i)) & 3],
  );
  for (const period of [1, 3, 7])
    for (const lag of [0, 1, 4, 9]) {
      oracle(prices, period, lag);
      combinations++;
    }
}
console.log(
  "QuietBell data checks passed, " +
    combinations +
    " timing and price scenarios with exhaustive integer phases.",
);
if (process.argv.includes("--parity")) {
  const script = path.resolve(
    __dirname,
    "../tools/offerwatch_renew_quietbell_compare.py",
  );
  let n = 0;
  for (const [file, data] of [
    [samplePath, rows],
    [streamPath, streamRows],
  ])
    for (const cap of [1, 95000, 100000, MAX_PRICE])
      for (const [period, lag] of [
        [2000, 300],
        [400, 229],
        [1, 0],
        [DAY, DAY],
      ]) {
        const py = JSON.parse(
          require("node:child_process").execFileSync(
            "python3",
            [
              "-I",
              "-B",
              "-S",
              script,
              file,
              String(cap),
              String(period),
              String(lag),
            ],
            { encoding: "utf8", timeout: 5000 },
          ),
        );
        assert.deepEqual(clean(compare(data, cap, period, lag)), py);
        n++;
      }
  console.log("QuietBell Python CLI agrees under " + n + " settings.");
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 365, 366, 390, 520, 521, 680, 681, 720, 920, 921, 1050, 1051, 1280,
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
              "html,body,header,main,section,p,button,label,td,code,a,table,form,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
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
              "quietbell-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const enter = async (key, value) => {
        await at(key).fill(value);
        if (await at("apply").isEnabled())
          assert.equal(await at("report").isVisible(), false);
        await at(key).press("Enter");
      };
      const set = async (cap, period, lag) => {
        for (const [k, v] of Object.entries({ cap, period, lag }))
          await at(k).fill(String(v));
        await click("apply");
      };
      const upload = async (value) =>
        at("file").setInputFiles({
          name: "sample.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(value),
        });
      const paste = async (text) => {
        await click("paste");
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "raw",
        );
        await at("raw").fill(text);
        await click("use");
        assert.equal(await at("raw").inputValue(), "");
      };
      const download = async (id) => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click(id),
        ]);
        return [
          file.suggestedFilename(),
          fs.readFileSync(await file.path(), "utf8"),
        ];
      };
      const select = async (i) => at("pick").selectOption(String(i));
      const metric = async (key) =>
        page.locator("#totals tr." + key + " td").allTextContents();
      assert.equal(await content("badge"), "가상 예시");
      assert.match(await content("state"), /발행 38회 · 진입 6건/);
      assert.equal(await content("reduction"), "38회 → 6회");
      assert.equal(await content("kept"), "5건 / 6건");
      assert.deepEqual(await metric("periodic"), ["5", "2", "4"]);
      assert.deepEqual(await metric("entry"), ["6", "5", "1"]);
      assert.match(await content("lanes"), /95,000원 안내/);
      assert.match(await content("storyText"), /최신가/);
      assert.match(await content("phase"), /0~3건/);
      assert.equal(
        await page
          .getByRole("table", { name: /다섯 방식/ })
          .getByRole("row")
          .count(),
        6,
      );
      assert.equal(
        await page.getByRole("textbox", { name: "배송 포함 예산" }).count(),
        1,
      );
      await preview("start");
      assert.deepEqual(await page.locator("#chips button").allTextContents(), [
        "정기만 놓침 3건",
        "둘 다 놓침 1건",
        "둘 다 성공 2건",
      ]);
      await click("stream");
      assert.equal(await content("badge"), "실측 시각");
      assert.match(await content("sourceNote"), /모의 계산/);
      assert.match(await content("state"), /발행 197회/);
      assert.equal(await content("kept"), "3건 / 4건");
      assert.equal(await content("reduction"), "197회 → 4회");
      assert.deepEqual(await metric("periodic"), ["5", "1", "3"]);
      await preview("stream");
      if ([320, 390, 1280].includes(width))
        assert.deepEqual(await download("save"), [
          "QuietBell-results.csv",
          summaryCsv(measured, "stream"),
        ]);
      if ([320, 390, 1280].includes(width))
        assert.deepEqual(await download("sampleStream"), [
          "stream.csv",
          STREAM,
        ]);
      await click("tryLag");
      assert.equal(await content("kept"), "4건 / 4건");
      await click("reset");
      assert.equal(await at("sourceNote").isVisible(), false);
      assert.equal(await content("kept"), "5건 / 6건");
      await click("next");
      assert.match(await content("lanes"), /70ms 늦음/);
      await click("prev");
      assert.equal(await at("prev").isDisabled(), true);
      await page.locator("#chips button").nth(1).click();
      assert.equal(await at("pick").inputValue(), "1");
      await click("tryLag");
      assert.equal(await at("lag").inputValue(), "229");
      assert.equal(await content("kept"), "6건 / 6건");
      assert.equal(await at("pick").inputValue(), "1");
      assert.match(await content("lanes"), /1ms 여유/);
      assert.equal(await at("tryLag").isVisible(), false);
      await click("default");
      await click("tryPeriod");
      assert.equal(await at("period").inputValue(), "400");
      assert.deepEqual(await metric("periodic"), ["29", "5", "1"]);
      assert.match(await content("phase"), /항상 5건/);
      await select(5);
      assert.equal(await at("next").isDisabled(), true);
      await click("default");
      assert.match(await content("lanes"), /98,000원 안내/);
      await page.locator("#inspect summary").click();
      await page.locator("#events tr").first().waitFor({ state: "attached" });
      assert.equal(await page.locator("#events tr").count(), 5);
      await preview("latest");
      await page.locator("#why summary").click();
      await fit();
      await enter("cap", "95,000");
      assert.equal(await content("kept"), "3건 / 3건");
      await enter("period", "0");
      assert.match(await content("error"), /간격/);
      assert.equal(await at("report").isVisible(), false);
      await set(100000, 2000, 230);
      await select(1);
      assert.match(await content("lanes"), /종료와 동시/);
      await paste(empty);
      assert.equal(await at("episode").isVisible(), false);
      assert.equal(await content("kept"), "진입 없음");
      await paste(long);
      await set(2999999999, 1, 0);
      assert.deepEqual(await metric("periodic"), ["86,399,999", "1", "0"]);
      assert.equal(await content("reduction"), "1회 → 1회");
      await page.locator("#inspect summary").click();
      await page.locator("#events tr").first().waitFor({ state: "attached" });
      await fit();
      await set(2999999999, DAY, DAY);
      assert.equal(await at("tryPeriod").isVisible(), false);
      await fit();
      await paste(tiny);
      await set(100, 2, 1);
      await click("tryLag");
      assert.equal(await at("lag").inputValue(), "0");
      assert.match(await content("lanes"), /100원 안내/);
      await paste(csv("0,<private>,", "1,<private>,"));
      assert.equal(await at("report").isVisible(), false);
      assert.equal(await content("totals"), "");
      assert.doesNotMatch(await page.locator("body").innerText(), /private/);
      assert.equal(await at("save").isDisabled(), true);
      await click("clear");
      assert.equal(await content("events"), "");
      await upload(quoted);
      await at("report").waitFor({ state: "visible" });
      assert.equal(await content("badge"), "내 CSV");
      assert.equal(await content("kept"), "5건 / 6건");
      assert.equal(await at("file").inputValue(), "");
      await page.locator("header a").click();
      assert.match(page.url(), /#shop$/);
      await page.locator("#guide summary").click();
      await fit();
      if ([320, 390, 1280].includes(width)) {
        assert.deepEqual(await download("sample"), ["sample.csv", SAMPLE]);
        assert.deepEqual(await download("save"), [
          "QuietBell-results.csv",
          summaryCsv(base),
        ]);
        await upload(Buffer.from([255, 255]));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /UTF-8/);
        await upload(Buffer.alloc(LIMIT + 1));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /1 MiB/);
        await click("reset");
        await at("pick").focus();
        await page.keyboard.press("ArrowDown");
        assert.equal(await at("pick").inputValue(), "1");
        await at("paste").focus();
        await page.keyboard.press("Enter");
        await at("raw").fill("private");
        await click("cancel");
        assert.equal(await at("raw").inputValue(), "");
        await paste(changed);
        await set(100, 2, 0);
        assert.equal(await content("kept"), "2건 / 2건");
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        assert.equal(await content("pick"), "");
        assert.equal(await content("lanes"), "");
        assert.equal(await at("report").isVisible(), false);
        await click("reset");
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-QuietBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px quietbell interaction checks passed");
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
