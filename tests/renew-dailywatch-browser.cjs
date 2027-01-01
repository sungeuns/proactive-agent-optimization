"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-dailywatch.ko.html"),
  copy = process.env.OW_DAILYWATCH_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const {
  DEFAULTS,
  PERIODS,
  PRESETS,
  LIMIT,
  HEADER,
  field,
  rate,
  parse,
  compare,
  reportText,
} = runInNewContext(
  model +
    "\n;({DEFAULTS,PERIODS,PRESETS,LIMIT,HEADER,field,rate,parse,compare,reportText})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const summary = ({ timeline, ...r }) => r;
assert.deepEqual(clean(DEFAULTS), { cap: 292000, fee: 0, period: 3 });
assert.deepEqual(clean(PERIODS), [1, 2, 3, 7, 14]);
assert.equal(HEADER, "day,shop,sku,price_minor");
assert.equal(LIMIT, 1048576);
assert.equal(rate(0, 0), null);
assert.equal(rate(1, 3), 33.3);
const all = PRESETS.map((x) => compare(parse(x.csv)));
assert.deepEqual(clean(all.map(summary)), [
  {
    rows: 32,
    days: 16,
    runs: 1,
    affordable: 10,
    checks: 5,
    opportunities: 5,
    html: 1,
    history: 4,
    recovered: 3,
    missed: 1,
  },
  {
    rows: 20,
    days: 10,
    runs: 1,
    affordable: 7,
    checks: 3,
    opportunities: 1,
    html: 1,
    history: 1,
    recovered: 0,
    missed: 0,
  },
  {
    rows: 23,
    days: 11,
    runs: 3,
    affordable: 5,
    checks: 2,
    opportunities: 3,
    html: 1,
    history: 2,
    recovered: 1,
    missed: 1,
  },
  {
    rows: 14,
    days: 7,
    runs: 1,
    affordable: 5,
    checks: 2,
    opportunities: 2,
    html: 1,
    history: 2,
    recovered: 1,
    missed: 0,
  },
]);
const bundleCSV = PRESETS[3].csv,
  bundle = parse(bundleCSV);
assert.equal(PRESETS[3].title, "단가는 그대로");
assert.equal(bundleCSV.split("\n")[0], HEADER + ",two_minor");
assert.equal(bundle.bundled, true);
assert.equal(bundle.shop, "Linen");
assert.deepEqual(clean(bundle.skus), ["Queen", "Single"]);
const quotes = [192000, 184000, 184000, 186000, 192000, 183000, 184000];
assert.deepEqual(
  clean(bundle.days),
  quotes.map((two, i) => ({
    day: "2026-03-0" + (i + 1),
    a: 96000,
    b: 106000,
    two,
  })),
);
assert.deepEqual(
  clean(all[3].timeline.map((t) => t.total)),
  quotes.map((x) => x + 106000),
);
assert.deepEqual(
  clean(all[3].timeline.filter((t) => t.event).map((t) => t.event)),
  ["both", "history"],
);
assert.equal(compare(bundle, 292000, 10000, 1).opportunities, 0);
assert.equal(compare(bundle, 296000, 4000, 3).history, 2);
assert.equal(
  compare(parse(bundleCSV.replaceAll(/,192000|,18[346]000/g, ",192000")))
    .opportunities,
  0,
);
assert.equal(
  compare(parse(bundleCSV.replace("2026-03-05,Linen,Queen,96000,192000\n", "")))
    .opportunities,
  1,
);
assert.equal(
  compare(parse(bundleCSV.replace("2026-03-05,Linen,Single,106000,\n", "")))
    .opportunities,
  1,
);
assert.doesNotMatch(
  reportText(all[3]),
  /Linen|Queen|Single|192000|183000|106000|96000/,
);
const exact = (a, t, b = "1") =>
  HEADER +
  ",two_minor\n2028-01-01,S,A," +
  a +
  "," +
  t +
  "\n2028-01-01,S,B," +
  b +
  ",";
assert.equal(
  compare(
    parse(exact(1000000000, 2000000000, 1000000000)),
    4000000000,
    1000000000,
    1,
  ).timeline[0].total,
  4000000000,
);
assert.equal(compare(parse(exact(10, 11)), 12, 0, 1).affordable, 1);
for (const fail of [
  ...["", "0", "01", "011", "9", "10", "21", "20.0", "1e1", "-1", ""].map((t) =>
    exact(10, t),
  ),
  exact(1000000000, 2000000001),
  exact(10, 12).slice(0, -1),
  exact(10, 12) + "13",
  bundleCSV.replace("two_minor", "Two_minor"),
  bundleCSV.replace("two_minor", ""),
  bundleCSV.replace("96000,192000", "96000"),
  bundleCSV.replace(",two_minor", ""),
  bundleCSV.replace("106000,", "106000,1"),
])
  assert.throws(() => parse(fail));
assert.deepEqual(
  clean(
    all[0].timeline
      .filter((x) => x.event)
      .map((x) => [x.day.slice(8), x.event, x.found]),
  ),
  [
    ["03", "history", 3],
    ["06", "missed", null],
    ["08", "both", 9],
    ["13", "history", 12],
    ["15", "history", 15],
  ],
);
const store = "PrivateStore",
  skuA = "Z" + "X".repeat(63),
  skuB = skuA.toLowerCase();
const pair = (body) => HEADER + "\n" + body;
const lines = pair(
  [
    "2028-03-01," + store + "," + skuA + ",1",
    "2028-02-28," + store + "," + skuB + ",5",
    "2028-02-28," + store + "," + skuA + ",1",
    "2028-02-29," + store + "," + skuA + ",2",
    "2028-02-29," + store + "," + skuB + ",2",
    "2028-03-01," + store + "," + skuB + ",2",
  ].join("\n"),
);
const record = parse(lines);
assert.deepEqual(clean(record), {
  shop: store,
  skus: [skuA, skuB],
  days: [
    { day: "2028-02-28", a: 1, b: 5 },
    { day: "2028-02-29", a: 2, b: 2 },
    { day: "2028-03-01", a: 1, b: 2 },
  ],
});
assert.deepEqual(
  clean(parse("\uFEFF" + lines.replaceAll("\n", "\r\n") + "\r\n")),
  clean(record),
);
assert.equal(compare(record, 10, 4, 1).html, 1);
assert.equal(compare(record, 9, 4, 2).history, 1);
assert.equal(compare(record, 7, 4, 1).opportunities, 0);
assert.equal(compare(record, 10, 4, 3).missed, 1);
const hidden = reportText(compare(record, 10, 4, 3));
assert.doesNotMatch(hidden, /PrivateStore|XX|xx|2028|292000|10/);
assert.equal(hidden.trim().split("\n").length, 11);
for (const line of hidden.trim().split("\n").slice(1))
  assert.match(line, /^[가-힣 ]+\t[0-9]+$/u);
const valid = pair("2000-02-29,1,A,1000000000\n2000-02-29,1,a,1000000000\n");
assert.equal(
  compare(parse(valid), 4000000000, 1000000000, 7).timeline[0].total,
  4000000000,
);
const asymmetric = pair("2099-12-30,S,A,10\n2099-12-31,S,b,20");
assert.equal(compare(parse(asymmetric)).days, 0);
for (const raw of [
  null,
  0,
  {},
  HEADER,
  "",
  valid.replace(HEADER, "DAY,shop,sku,price_minor"),
  valid + "\n",
  valid.replace("\n", "\r"),
  valid.replace("1,A", "1, A"),
  valid.replace("1,A", '1,"A"'),
  valid.replace("1,a", "1,A"),
  valid.replace("1,a", "2,a"),
  valid.replace("1,A", "1,=A"),
  valid.replace("1,A", "1,_A"),
  valid.replace("1,A", "1,한글"),
  valid.replace("1,A", "1," + "z".repeat(65)),
  valid.replace("1,A", "1,A,"),
  valid.replace("1,A", "A"),
  valid + "2000-02-29,1,A,1",
  valid + "2000-02-29,1,C,1",
  "\uFEFF\uFEFF" + valid,
  valid + "\u0000",
  valid.replace("1,A", "1,<img>"),
  valid.replace("1,A", "1,A\u2028"),
  "1".repeat(LIMIT + 1),
  ...[
    "0",
    "-1",
    "01",
    "1.0",
    "1e1",
    "1000000001",
    "10000000001",
    "+10",
    "1\\n",
    "",
  ].map((n) => valid.replace("1000000000", n)),
  ...[
    "1999-12-31",
    "2100-01-01",
    "2001-02-29",
    "2025-06-31",
    "2000-13-01",
    "2000-02-00",
    "2000-1-31",
    "2000-01-1",
  ].map((d) => valid.replace("2000-02-29", d)),
])
  assert.throws(() => parse(raw));
for (const args of [
  [0, 0, 1],
  [4000000001, 0, 1],
  [1, -1, 1],
  [1, 1000000001, 1],
  [1, 0, 4],
  [1, 0, true],
  [1, 0, "3"],
  [null, 1, 1],
  [1, 1.1, 1],
])
  assert.throws(() => compare(record, ...args));
for (const n of ["01", "0.0", "1e3", "2,000", " 2", "-1", "1000000001"])
  assert.equal(field(n, 1000000000), null);
function generate(s) {
  const rows = [];
  for (let i = 0; i < s.length; i++) {
    const date = new Date(Date.UTC(2025, 11, 30 + i))
      .toISOString()
      .slice(0, 10);
    if (s[i] === 3) continue;
    rows.push(date + ",Store,A,10");
    if (s[i] !== 2) rows.push(date + ",Store,B," + (s[i] === 0 ? 6 : 5));
  }
  return pair(rows.join("\n"));
}
// 0 = over, 1 = within, 2 = missing B, 3 = missing both. Compare by independent slices.
function oracle(prices, k) {
  const r = {
    rows: 0,
    days: 0,
    runs: 0,
    affordable: 0,
    checks: 0,
    opportunities: 0,
    html: 0,
    history: 0,
  };
  let i = 0;
  while (i < prices.length) {
    if (prices[i] >= 2) {
      r.rows += prices[i++] === 2 ? 1 : 0;
      continue;
    }
    const from = i;
    r.runs++;
    while (i < prices.length && prices[i] < 2) {
      r.rows += 2;
      r.days++;
      r.affordable += prices[i];
      if (i > from && prices[i] === 1 && prices[i - 1] === 0) r.opportunities++;
      i++;
    }
    for (let j = from + k; j < i; j += k) {
      r.checks++;
      if (prices[j] === 1) {
        if (prices[j - k] === 0) r.html++;
        if (prices.slice(j - k, j).includes(0)) r.history++;
      }
    }
  }
  return {
    ...r,
    recovered: r.history - r.html,
    missed: r.opportunities - r.history,
  };
}
let checks = 0;
function exhaustive(series) {
  const input = parse(generate(series));
  for (const k of PERIODS) {
    const result = compare(input, 27, 2, k);
    assert.deepEqual(summary(result), oracle(series, k));
    const cells = result.timeline;
    const events = cells.filter((x) => x.event);
    assert.equal(events.length, result.opportunities);
    assert.equal(
      events.filter((x) => x.event === "missed").length,
      result.missed,
    );
    for (const e of events.filter((x) => x.event === "missed")) {
      const next = cells
        .slice(cells.indexOf(e) + 1)
        .find((x) => x.start || x.total === null || x.total > 27);
      const closed = next && !next.start && next.total !== null;
      assert.equal(e.closedAt, closed ? cells.indexOf(next) : null);
    }
    for (const e of events.filter((x) => x.found !== null)) {
      assert.equal(e.closedAt, null);
      const check = cells[e.found];
      assert.ok(check.check && check.day >= e.day && check.total <= 27);
      assert.equal(cells[check.source], e);
    }
    checks++;
  }
}
for (let j = 0; j < 4096; j++)
  exhaustive([
    j % 2,
    ...Array.from({ length: 6 }, (_, i) => (j >> (2 * i)) & 3),
  ]);
let seed = 9091;
for (let j = 0; j < 100; j++) {
  exhaustive([
    1,
    ...Array.from({ length: 83 }, () => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return seed >>> 29 < 4 ? 0 : seed >>> 29 < 7 ? 1 : (seed % 2) + 2;
    }),
  ]);
}
const large = generate(Array.from({ length: 5000 }, (_, i) => i % 2));
assert.equal(compare(parse(large), 25, 0, 1).history, 2500);
assert.throws(() => parse(large + "\n2099-01-01,Store,A,1"));
console.log("DailyWatch " + checks + " independent daily comparisons passed");

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 335, 359, 360, 390, 430, 470, 471, 540, 660, 740, 741, 820, 930, 931,
      990, 1060, 1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 930 },
      });
      const errors = [];
      page.setDefaultTimeout(4000);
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
        content = (id) => at(id).textContent(),
        click = (id) => at(id).click(),
        choose = (group, k) => at(group).locator("button").nth(k).click();
      const fit = async (label) => {
        const issue = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,table,tr,td,th,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary,dl,dd,dt",
            ),
          )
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
            ]),
        );
        assert.deepEqual(
          issue,
          [],
          width + "px overflow " + JSON.stringify(issue),
        );
        if (
          label &&
          process.env.OW_PREVIEW &&
          [320, 390, 1280].includes(width)
        ) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "dailywatch-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      assert.match(await content("lead"), /3건/);
      assert.match(await content("htmlValue"), /1건 · 20%/);
      assert.match(await content("historyValue"), /4건 · 80%/);
      assert.match(await content("focusDay"), /03-03/);
      assert.match(await content("next"), /넘은 경우 1건.*끝난 경우 0건/);
      await fit("start");
      await click("jump");
      assert.match(await content("focusDay"), /03-06/);
      assert.match(await content("detail"), /놓칩니다/);
      await click("forward");
      assert.match(await content("focusDay"), /03-08/);
      await click("prev");
      await choose("presets", 3);
      assert.match(await content("bundleNote"), /그대로인 복귀는 2건/);
      assert.match(await content("htmlValue"), /1건 · 50%/);
      assert.match(await content("historyValue"), /2건 · 100%/);
      assert.match(
        await content("equation"),
        /A 단가 96,000 · 두 개 183,000 \+ 106,000 \+ 0 = 289,000원/,
      );
      await fit("bundle");
      await choose("presets", 1);
      assert.ok(await at("bundleNote").isHidden());
      assert.match(await content("lead"), /모두/);
      await choose("presets", 2);
      assert.equal(await content("runs"), "3개");
      await choose("chart", 1);
      assert.match(await content("detail"), /다시 등록/);
      await choose("chart", 6);
      assert.match(await content("detail"), /앞선 1일/);
      await choose("alternatives", 0);
      assert.equal(await content("checks"), "8회");
      assert.match(await content("lead"), /모두/);
      await choose("periods", 4);
      assert.equal(await content("checks"), "0회");
      assert.match(await content("next"), /넘은 경우 1건.*끝난 경우 2건/);
      await at("fee").fill("1000000001");
      assert.ok(await at("problem").isVisible());
      assert.ok(await at("output").isHidden());
      await at("fee").fill("0");
      await at("cap").fill("1");
      assert.match(await content("historyValue"), /—/);
      await at("method").locator("summary").click();
      await fit();
      await choose("presets", 0);
      await at("open").press("Enter");
      assert.ok(await at("output").isHidden());
      await click("bundleTemplate");
      assert.equal(await at("csv").inputValue(), bundleCSV);
      await at("csv").fill(bundleCSV.replace("106000,", "106000,1"));
      await click("apply");
      assert.match(await content("csvError"), /B 행/);
      await click("bundleTemplate");
      await click("apply");
      assert.match(await content("bundleNote"), /그대로인 복귀는 2건/);
      assert.equal(await content("source"), "내 자료");
      await click("open");
      await click("template");
      assert.equal(await at("csv").inputValue(), PRESETS[0].csv);
      await fit("editor");
      await at("csv").fill("<img src=x>");
      await click("apply");
      assert.ok(await at("csvError").isVisible());
      assert.equal(await page.locator("img").count(), 0);
      await at("csv").fill(lines);
      await click("apply");
      assert.equal(await content("skuA"), skuA);
      assert.equal(await content("skuB"), skuB);
      await at("cap").fill("10");
      await at("fee").fill("4");
      await choose("periods", 0);
      assert.match(await content("historyValue"), /1건 · 100%/);
      await fit();
      if ([320, 390, 1280].includes(width)) {
        const download = page.waitForEvent("download");
        await click("export");
        const f = await download;
        assert.equal(f.suggestedFilename(), "DailyWatch-counts.txt");
        assert.equal(
          fs.readFileSync(await f.path(), "utf8"),
          reportText(compare(record, 10, 4, 1)),
        );
        await click("open");
        const upload = (buffer) =>
          at("file").setInputFiles({
            name: "input.csv",
            mimeType: "text/csv",
            buffer,
          });
        await upload(Buffer.alloc(LIMIT + 1));
        await at("csvError").waitFor();
        assert.match(await content("csvError"), /1 MiB/);
        await upload(Buffer.from([255]));
        await page.waitForFunction(() =>
          document.getElementById("csvError").textContent.includes("UTF-8"),
        );
        await upload(Buffer.from("\uFEFF" + asymmetric));
        await page.waitForFunction(() =>
          document.getElementById("csv").value.includes("2099"),
        );
        await click("apply");
        assert.equal(await content("days"), "0일");
        assert.match(await content("lead"), /없습니다/);
        await fit();
        await click("open");
        await upload(Buffer.from(large));
        await page.waitForFunction(
          () => document.getElementById("csv").value.length > 10000,
        );
        await click("apply");
        await at("cap").fill("25");
        await at("fee").fill("0");
        assert.match(await content("lead"), /모두/);
        await fit();
      }
      await click("open");
      await click("close");
      await choose("presets", 0);
      assert.equal(await at("csv").inputValue(), "");
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px DailyWatch passed");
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
