"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-livecross.ko.html"),
  copy = process.env.OW_LIVECROSS_COPY || source,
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
  STORES,
  HEADER,
  MAX_ROWS,
  LIMIT,
  MAX_PRICE,
  DEFAULT_CAP,
  capFromText,
  parse,
  replay,
  explain,
  exportCsv,
  schedule,
  chartSlice,
} = runInNewContext(
  model +
    "\n;({SAMPLE,STORES,HEADER,MAX_ROWS,LIMIT,MAX_PRICE,DEFAULT_CAP,capFromText,parse,replay,explain,exportCsv,schedule,chartSlice})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const samplePath = path.resolve(
  __dirname,
  "../examples/renew-livecross/sample.csv",
);
assert.equal(SAMPLE, fs.readFileSync(samplePath, "utf8"));
const sources = [[samplePath, parse(SAMPLE)]];
for (const zone of ["04524", "63122"]) {
  const file = path.join(path.dirname(samplePath), "store-" + zone + ".csv");
  assert.equal(STORES[zone], fs.readFileSync(file, "utf8"));
  const input = parse(STORES[zone]);
  sources.push([file, input]);
  const result = replay(input, 100000),
    { adjacent, endpoints, history } = result.methods;
  assert.deepEqual([result.revisions, result.wakes], [42, 20]);
  assert.deepEqual(
    [adjacent.hits, endpoints.hits, endpoints.false, history.hits],
    zone === "04524" ? [1, 4, 0, 7] : [1, 2, 1, 4],
  );
}
assert.equal(DEFAULT_CAP, 100000);
assert.equal(MAX_PRICE, 3000000000);
assert.equal(LIMIT, 1048576);
assert.equal(MAX_ROWS, 4096);
const rows = parse(SAMPLE),
  base = replay(rows, DEFAULT_CAP);
assert.deepEqual(
  [base.revisions, base.wakes, base.windows.length],
  [19, 10, 9],
);
assert.deepEqual(clean(base.methods), {
  adjacent: { hits: 1, missed: 3, false: 0 },
  endpoints: { hits: 2, missed: 2, false: 1 },
  history: { hits: 4, missed: 0, false: 0 },
});
assert.deepEqual(clean(base.windows.map((w) => w.entry)), [
  2,
  6,
  null,
  null,
  null,
  null,
  null,
  15,
  19,
]);
assert.deepEqual(clean(base.windows[1]), {
  start: 4,
  end: 7,
  current: 93000,
  entry: 6,
  adjacent: false,
  endpoints: false,
});
assert.deepEqual(clean(base.windows[4]), {
  start: 10,
  end: 12,
  current: 91000,
  entry: null,
  adjacent: false,
  endpoints: true,
});
assert.deepEqual(
  clean(base.windows.map((w) => explain(rows, w, base.cap).kind)),
  [
    "진입 유지",
    "재진입",
    "예산 초과",
    "확인 전 종료",
    "근거 부족",
    "다른 상품 변경",
    "예산 초과",
    "새 진입",
    "마지막 진입",
  ],
);
assert.deepEqual(
  clean(explain(rows, base.windows.at(-1), base.cap).crossings),
  [17, 19],
);
assert.match(exportCsv(rows, base), /100000,4,7,93000,6,100000,0,0,1\r\n/);
assert.match(exportCsv(rows, base), /100000,10,12,91000,,,0,1,0\r\n/);
assert.deepEqual(
  clean(
    replay(
      rows.map((r) => ({ ...r, other: null })),
      DEFAULT_CAP,
    ),
  ),
  clean(base),
);
assert.equal(
  replay(schedule(rows, "every"), DEFAULT_CAP).methods.history.hits,
  6,
);
assert.equal(replay(schedule(rows, "edges"), DEFAULT_CAP).windows[0].entry, 19);
assert.equal(replay(schedule(rows, "recorded"), DEFAULT_CAP).wakes, 10);
assert.throws(() => schedule(rows, "invalid"));
assert.equal(capFromText("100,000"), 100000);
assert.equal(capFromText("3,000,000,000"), 3000000000);
for (const x of [
  "",
  "01",
  "+1",
  "100 ",
  "100.0",
  "-7",
  "3,00",
  "100,000,",
  "3,000,000,001",
  "한",
  "1e4",
  "1,2,3",
  "00,001",
])
  assert.equal(capFromText(x), null);
for (const x of [null, 0, 1.2, 3000000001, "100", NaN, Infinity])
  assert.throws(() => replay(rows, x));
const csv = (...lines) => [HEADER, ...lines].join("\n") + "\n";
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
const single = csv("1,,,1");
assert.equal(replay(parse(single), 1).windows.length, 0);
const huge = csv(
  ...Array.from({ length: MAX_ROWS }, (_, i) =>
    [i + 1, i % 2 ? 1 : MAX_PRICE, MAX_PRICE, 1].join(","),
  ),
);
assert.equal(replay(parse(huge), 1).methods.history.hits, MAX_ROWS / 2);
assert.throws(() => parse(huge + "4097,1,1,1\n"));
const wide = csv(
  ...Array.from({ length: 61 }, (_, i) =>
    [i + 1, i % 2 ? 3000000000 : 2999999999, null, +(i === 0 || i === 60)].join(
      ",",
    ),
  ),
);
const gap = csv(
  "1,170000,,1",
  "2,,,0",
  "3,101000,,0",
  "4,100000,,0",
  "5,99999,,1",
);
assert.equal(replay(parse(gap), 100000).windows[0].entry, 4);
for (const x of [
  "",
  HEADER,
  HEADER + "\n",
  SAMPLE + "\n",
  SAMPLE.replace("watched", "watchedX"),
  SAMPLE.replace("1,124000", "2,124000"),
  SAMPLE.replace("1,124000", "1,124000\r"),
  "\uFEFF" + quoted,
  "A".repeat(LIMIT + 1),
  csv("1,1,1,1", "2,1,1,0"),
  csv("1,1,1,0", "2,1,1,1"),
  csv("1,1,1,1", "1,1,1,1"),
  csv("1,1,1,1", "3,1,1,1"),
  ...[
    "1,1,1",
    "1,1,1,1,",
    "01,1,1,1",
    "1,1,2,01",
    "1,,,2",
    "1,,, ",
    "1,1,2,",
    "1,1,1,0",
    '1,1,2,"1',
  ].map((x) => csv(x)),
  ...[
    "0",
    "01",
    "-45",
    "+8",
    " 5",
    "1 ",
    "3.5",
    "1e4",
    "3000000001",
    "99999999999",
    "=1",
    "11,000",
    "NaN",
    "null",
    "<svg>",
    "₩1",
    "\r",
    " \t ",
    "\u0000",
    '1"',
  ].flatMap((s) => [csv("1," + s + ",,1"), csv("1,," + s + ",1")]),
])
  assert.throws(() => parse(x), undefined, x.slice(0, 80));
for (const n of [2, 3, 4, 75, 4096])
  for (const count of [2, 4, 8])
    for (const focus of [1, n, Math.ceil(n / 2)]) {
      const { first, last } = chartSlice(1, n, count, focus);
      assert.equal(last - first + 1, Math.min(count, n));
      assert.ok(first >= 1 && last <= n && first <= focus && last >= focus);
    }
// Separate oracle works backward from each wake. Test every 5-release history and wake mask.
let runs = 0;
for (let code = 0; code < 4 ** 5; code++)
  for (let mask = 0; mask < 8; mask++) {
    const watched = Array.from(
      { length: 5 },
      (_, i) => [null, 99, 100, 101][(code >> (2 * i)) & 3],
    );
    const data = watched.map((value, i) => ({
      revision: i + 1,
      watched: value,
      other: 105,
      wake: Number(i === 0 || i === 4 || Boolean(mask & (1 << (i - 1)))),
    }));
    const scan = replay(data, 100);
    let lower = 0;
    for (const w of scan.windows) {
      let i = w.end - 1;
      while (i > lower && watched[i] !== null && watched[i] <= 100) i--;
      const expected = i < w.end - 1 && watched[i] > 100 ? i + 2 : null;
      assert.equal(w.entry, expected);
      assert.equal(w.current, watched[w.end - 1]);
      assert.equal(w.adjacent, w.end === lower + 2 && expected !== null);
      assert.equal(
        w.endpoints,
        watched[lower] > 100 && w.current !== null && w.current <= 100,
      );
      lower = w.end - 1;
    }
    assert.equal(lower, 4);
    for (const m of Object.values(scan.methods))
      assert.equal(m.hits + m.missed, scan.methods.history.hits);
    assert.equal(scan.methods.adjacent.false, 0);
    runs++;
  }
console.log(
  "LiveCross data checks passed, " +
    runs +
    " exhaustive price/wake combinations.",
);
if (process.argv.includes("--parity")) {
  const script = path.resolve(
    __dirname,
    "../tools/offerwatch_renew_livecross_replay.py",
  );
  for (const [fixture, inputs] of sources)
    for (const cap of [
      1, 90000, 93000, 95000, 99999, 100000, 105000, 119000, 120000, 3000000000,
    ]) {
      const py = JSON.parse(
        require("node:child_process").execFileSync(
          "python3",
          ["-I", "-B", "-S", script, fixture, String(cap)],
          { encoding: "utf8", timeout: 5000 },
        ),
      );
      assert.deepEqual(clean(replay(inputs, cap)), py);
    }
  console.log(
    "LiveCross and Python CLI agree on three datasets and ten budgets.",
  );
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 390, 420, 421, 580, 581, 720, 721, 900, 901, 1050, 1051, 1280,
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
              "livecross-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const choose = async (i) => at("pick").selectOption(String(i));
      const cap = async (v) => {
        await at("cap").fill(v);
        assert.equal(await at("report").isVisible(), false);
        await at("cap").press("Enter");
      };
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
      const upload = async (value) =>
        at("file").setInputFiles({
          name: "sample.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(value),
        });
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
      const rowsVisible = () => page.locator("#rows tr").count();
      assert.equal(await content("source"), "가상 예시");
      assert.equal(await content("count"), "4");
      assert.match(await content("ended"), /6건 중 2건/);
      assert.equal(
        await page
          .getByRole("table", { name: "세 방식의 포착과 누락" })
          .getByRole("row")
          .count(),
        4,
      );
      assert.equal(await page.getByRole("columnheader").count(), 4);
      assert.equal(await page.getByRole("rowheader").count(), 3);
      assert.equal(
        await page.getByRole("textbox", { name: "배송 포함 예산" }).count(),
        1,
      );
      assert.equal(await at("pick").inputValue(), "1");
      assert.match(await content("verdict"), /재진입/);
      assert.match(await content("verdict"), /6판 100,000원 → 7판 93,000원/);
      assert.match(await content("specific"), /놓침/);
      assert.equal(await page.locator("#chart .entry").count(), 1);
      await preview("start");
      await click("next");
      assert.match(await content("verdict"), /예산 초과/);
      await click("prev");
      assert.equal(await at("pick").inputValue(), "1");
      await page.locator("#jumps button").nth(1).click();
      assert.equal(await at("pick").inputValue(), "4");
      assert.match(await content("verdict"), /근거 부족/);
      assert.equal(await page.locator("#chart .unknown").count(), 1);
      assert.equal(await page.locator("#chart path").count(), 0);
      await page.locator("#details summary").click();
      await page.locator("#rows tr").first().waitFor({ state: "attached" });
      assert.equal(await rowsVisible(), 3);
      await preview("gap");
      await choose(5);
      assert.match(await content("verdict"), /다른 상품 변경/);
      assert.equal(await rowsVisible(), 2);
      await choose(8);
      assert.match(await content("verdict"), /마지막 진입/);
      assert.equal(await at("next").isDisabled(), true);
      await choose(0);
      assert.equal(await at("prev").isDisabled(), true);
      assert.match(await content("verdict"), /97,000원/);
      await at("pace").selectOption("every");
      assert.equal(await content("count"), "6");
      assert.match(await content("ended"), /6건 모두/);
      assert.match(await content("source"), /가정/);
      await at("pace").selectOption("edges");
      assert.match(await content("state"), /2회/);
      assert.equal(await content("count"), "1");
      assert.equal(await at("pages").isVisible(), true);
      assert.equal(await at("later").isDisabled(), true);
      const range = await content("range");
      await click("earlier");
      assert.notEqual(await content("range"), range);
      await click("later");
      assert.equal(await content("range"), range);
      await at("pace").selectOption("recorded");
      await cap("95,000");
      assert.equal(
        await content("count"),
        String(replay(rows, 95000).methods.history.hits),
      );
      await cap("0");
      assert.equal(await at("report").isVisible(), false);
      assert.match(await content("error"), /예산/);
      await cap("1,000,000,0000");
      assert.equal(await at("report").isVisible(), false);
      await cap("100000");
      assert.equal(await content("count"), "4");
      await paste(single);
      assert.equal(await at("none").isVisible(), true);
      assert.equal(await at("save").isDisabled(), true);
      await paste(wide);
      await cap("2,999,999,999");
      await page.locator("#details summary").click();
      await page.locator("#rows tr").first().waitFor({ state: "attached" });
      assert.equal(await rowsVisible(), 61);
      await fit();
      await paste(csv("1,<private>,1,1"));
      assert.equal(await at("report").isVisible(), false);
      assert.equal(await content("verdict"), "");
      assert.doesNotMatch(await page.locator("body").innerText(), /private/);
      await click("clear");
      assert.equal(await content("rows"), "");
      assert.equal(await at("pace").isDisabled(), true);
      await upload(quoted);
      await at("report").waitFor({ state: "visible" });
      assert.equal(await content("source"), "내 CSV");
      assert.equal(await content("count"), "4");
      assert.equal(await at("file").inputValue(), "");
      await click("zoneA");
      assert.equal(await content("count"), "7");
      assert.equal(await at("storeInfo").isVisible(), true);
      await click("fee");
      assert.match(await content("verdict"), /100,000원/);
      await click("held");
      assert.match(await content("verdict"), /기록 단절/);
      await click("freight");
      assert.match(await content("verdict"), /100,000원/);
      const zoneSelection = await at("pick").inputValue();
      await preview("shop");
      await click("zoneB");
      assert.equal(await content("count"), "4");
      assert.equal(await at("pick").inputValue(), zoneSelection);
      assert.match(await content("verdict"), /예산 초과/);
      await click("held");
      assert.match(await content("verdict"), /근거 부족/);
      await at("pace").selectOption("every");
      assert.equal(await at("situations").isVisible(), false);
      await click("zoneA");
      assert.equal(await at("pace").inputValue(), "every");
      await click("sample");
      assert.equal(await at("storeInfo").isVisible(), false);
      assert.equal(await content("source"), "가상 예시");
      await page.locator(".shopLink").click();
      assert.match(page.url(), /#shop$/);
      await page.locator("#guide summary").click();
      await fit();
      if ([320, 390, 1280].includes(width)) {
        assert.deepEqual(await download("download"), ["sample.csv", SAMPLE]);
        assert.deepEqual(await download("save"), [
          "LiveCross-recorded.csv",
          exportCsv(rows, base),
        ]);
        await upload(Buffer.from([255, 254, 255]));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /UTF-8/);
        await upload(Buffer.alloc(LIMIT + 1));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /1 MiB/);
        await click("sample");
        await at("pick").focus();
        await page.keyboard.press("ArrowDown");
        assert.equal(await at("pick").inputValue(), "2");
        await at("paste").focus();
        await page.keyboard.press("Enter");
        await at("raw").fill("private");
        await click("cancel");
        assert.equal(await at("raw").inputValue(), "");
        await paste(gap);
        assert.match(await content("verdict"), /99,999원/);
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        assert.equal(await content("labels"), "");
        assert.equal(await content("pick"), "");
        assert.equal(await at("report").isVisible(), false);
        await click("sample");
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-LiveCross.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px livecross interaction checks passed");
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
