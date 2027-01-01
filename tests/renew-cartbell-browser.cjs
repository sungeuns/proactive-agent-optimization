"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-cartbell.ko.html"),
  copy = process.env.OW_CARTBELL_COPY || source,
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
assert.equal(html.match(/<a(?:\s|>)/g).length, 1);
const {
  observed,
  directed,
  NAMES,
  CODES,
  TARGET,
  LIMIT,
  DAY,
  HEADER,
  validateSet,
  parse,
  csv,
  filterSet,
  summarize,
  pair,
} = runInNewContext(
  model +
    "\n;({observed,directed,NAMES,CODES,TARGET,LIMIT,DAY,HEADER,validateSet,parse,csv,filterSet,summarize,pair})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
assert.equal(TARGET, 500);
assert.equal(DAY, 86400000);
assert.equal(LIMIT, 1048576);
assert.deepEqual(clean(NAMES), [
  "일반 훅",
  "전체 재계산",
  "변경 대조",
  "사전 회수",
]);
assert.deepEqual(clean(CODES), ["hook", "full", "check", "withdraw"]);
const lane = (first = null, valid = 0, stale = 0, late = null) => ({
  first,
  valid,
  stale,
  late,
});
const sourceCase = (run, id, name, duration, cause, ...lanes) => ({
  run,
  id,
  name,
  duration,
  cause,
  lanes,
});
const fixture = [
  sourceCase(
    1,
    1,
    "가격, 하락",
    1000,
    "원래 가격",
    lane(),
    lane(120, 600, 12, 21),
    lane(-2, 800, 30, 60),
    lane(10, 499),
  ),
  sourceCase(
    1,
    2,
    '상품명 "변경"',
    300,
    "선점",
    lane(2, 50),
    lane(10, 170),
    lane(11, 180, 0, 0),
    lane(15, 192),
  ),
  sourceCase(
    1,
    3,
    "정상 복귀",
    950,
    "수수료",
    lane(30, 500),
    lane(),
    lane(),
    lane(70, 720, 300, 301),
  ),
  sourceCase(
    2,
    1,
    "배송비",
    1050,
    "선점",
    lane(10, 610),
    lane(300, 500),
    lane(41, 500, 10, 10),
    lane(55, 632, 20, 33),
  ),
  sourceCase(
    2,
    2,
    "마감 임박",
    800,
    "수수료",
    lane(),
    lane(55, 430),
    lane(10, 700, 120, 170),
    lane(0, 730, 0, 0),
  ),
];
const input = csv(fixture);
assert.deepEqual(clean(parse(input)), fixture);
assert.deepEqual(
  clean(parse("\uFEFF" + input.replaceAll("\r\n", "\n").trimEnd())),
  fixture,
);
assert.match(input, /"가격, 하락"/);
assert.match(input, /"상품명 ""변경"""/);
assert.deepEqual(clean(summarize(fixture)), [
  { hit: 2, miss: 3, retained: 0, total: 0, latest: null, early: 0 },
  { hit: 2, miss: 3, retained: 1, total: 12, latest: 21, early: 0 },
  { hit: 3, miss: 2, retained: 4, total: 160, latest: 170, early: 1 },
  { hit: 3, miss: 2, retained: 3, total: 320, latest: 301, early: 0 },
]);
const paired = pair(fixture, 2, 3);
assert.deepEqual(
  clean(
    Object.fromEntries(Object.entries(paired).map(([k, v]) => [k, v.length])),
  ),
  {
    both: 2,
    lost: 1,
    gained: 1,
    neither: 1,
    less: 2,
    more: 2,
    same: 1,
    isolated: 2,
  },
);
assert.equal(filterSet(fixture, 1, "", "").length, 3);
assert.equal(filterSet(fixture, 2, "선점", "brief").length, 0);
assert.equal(filterSet(fixture, 0, "선점", "brief").length, 1);
assert.equal(filterSet(fixture, 0, "", "enough").length, 4);
function verify(data) {
  validateSet(data);
  assert.deepEqual(clean(parse(csv(data))), clean(data));
  const agg = summarize(data);
  for (let i = 0; i < 4; i++) {
    const lanes = data.map((e) => e.lanes[i]),
      seen = lanes.filter((l) => l.late !== null);
    assert.equal(agg[i].retained, seen.length);
    assert.equal(
      agg[i].latest,
      seen.length ? Math.max(...seen.map((l) => l.late)) : null,
    );
    assert.equal(agg[i].hit, lanes.filter((l) => l.valid >= 500).length);
    assert.equal(agg[i].miss + agg[i].hit, lanes.length);
    assert.equal(
      agg[i].total,
      lanes.reduce((sum, l) => sum + l.stale, 0),
    );
    for (let j = 0; j < 4; j++) {
      const { both, lost, gained, neither, more, less, same, isolated } = pair(
        data,
        i,
        j,
      );
      assert.equal(both.length + lost.length, agg[i].hit);
      assert.equal(both.length + gained.length, agg[j].hit);
      assert.equal(
        both.length + lost.length + gained.length + neither.length,
        data.length,
      );
      assert.equal(more.length + less.length + same.length, data.length);
      assert.ok(more.every((e) => e.lanes[i].stale < e.lanes[j].stale));
      assert.ok(less.every((e) => e.lanes[i].stale > e.lanes[j].stale));
      assert.ok(
        isolated.every((e) =>
          [i, j].some(
            (x) => e.lanes[x].late !== null && e.lanes[x].stale === 0,
          ),
        ),
      );
    }
  }
}
verify(fixture);
function measuredChecks(data, expected) {
  if (!data.length) return;
  verify(data);
  assert.equal(data.length, 26);
  assert.deepEqual(
    clean(summarize(data).map((s) => [s.hit, s.retained, s.total])),
    expected,
  );
}
measuredChecks(observed, [
  [20, 24, 5790],
  [22, 26, 3184],
  [22, 26, 3204],
  [20, 16, 766],
]);
measuredChecks(directed, [
  [20, 24, 5654],
  [22, 26, 3088],
  [22, 26, 3107],
  [22, 8, 619],
]);
const weird = clean(fixture);
weird[0].name = "+1원";
weird[0].cause = "=1+2";
assert.deepEqual(clean(parse(csv(weird))), weird);
assert.match(csv(weird), /"'\+1원"/);
const rows = input.trimEnd().split("\r\n"),
  row = rows[1];
for (const raw of [
  "",
  HEADER,
  HEADER + "\n",
  input + "\n",
  input.replace("duration_ms", "Duration"),
  input.replace('1,1,"가격, 하락"', "1,1,=2"),
  input.replace("선점", "<private>"),
  input.replace("1000", " 1000"),
  input.replace("1000", "-1"),
  input.replace("1000", "1e3"),
  input.replace("1000", "001"),
  input.replace("1000", "86400001"),
  input.replace(",hook,", ",other,"),
  input.replace("-2,800", "-2,1001"),
  input.replace("-2,800", "-2,-1"),
  input.replace("-2,800", "1001,800"),
  input.replace("-2,800", ",800"),
  input.replace("11,180,0,0", ",0,0,0"),
  input.replace("30,60", "30,20"),
  input.replace("30,60", "30,"),
  input.replace("원래 가격", "다른 사유"),
  input.replace("원래 가격", " "),
  input.replace("가격, 하락", "A".repeat(121)),
  input.replace(row, row + "\r\n" + row),
  input.replace(row + "\r\n", ""),
  input.replace(row, row + ","),
  input.replace("1,1,", "0,1,"),
  input.replace("1,1,", "1,0,"),
  input.replace("1,1,", "1,2147483648,"),
  input.replace("1,1,", "3,1,"),
  input.replace('가격, 하락"', "가격, 하락"),
  "x".repeat(LIMIT + 1),
  "가".repeat(LIMIT / 2),
])
  assert.throws(() => parse(raw), undefined, raw.slice(0, 80));
assert.throws(() => validateSet([...fixture, fixture[0]]));
const many = Array.from({ length: 1024 }, (_, i) => ({
  ...fixture[0],
  id: i + 1,
}));
assert.equal(parse(csv(many)).length, 1024);
assert.throws(() => parse(csv(many) + row + "\r\n"));
const wide = clean(fixture);
wide[0].name = "긴".repeat(120);
wide[0].cause = "무".repeat(120);
wide[0].duration = DAY;
wide[0].lanes = [
  lane(-DAY, DAY, DAY, DAY),
  lane(DAY, 0, 0, 0),
  lane(1, DAY - 1, DAY, DAY),
  lane(0, DAY, DAY, DAY),
];
verify(wide);
console.log(
  "CartBell checks passed for fixtures and " +
    (observed.length + directed.length) +
    " embedded observed cases.",
);

const measured = observed;
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 365, 366, 390, 500, 501, 700, 701, 850, 851, 1020, 1170, 1171, 1280,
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
              "html,body,header,main,section,p,button,label,article,code,a,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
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
              "cartbell-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const upload = async (value) =>
        at("file").setInputFiles({
          name: "CartBell.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(value),
        });
      const uploadData = async (data) => {
        await click("clear");
        await upload("\uFEFF" + csv(data));
        await at("report").waitFor({ state: "visible" });
        assert.equal(await content("badge"), "내 CSV");
        assert.equal(await at("file").inputValue(), "");
      };
      const exportData = async (expected = "CartBell-observations.csv") => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("export"),
        ]);
        assert.equal(file.suggestedFilename(), expected);
        return parse(fs.readFileSync(await file.path(), "utf8"));
      };
      if (measured.length) {
        assert.equal(await content("badge"), "격리 실측");
        assert.match(await content("cards"), /3,204ms→766ms/);
        assert.match(await content("title"), /상품명 변경 오경보/);
        assert.equal(
          await page.locator("#pick option").count(),
          measured.length,
        );
        assert.equal(
          await page.locator("#summary .score:not(.top)").count(),
          4,
        );
        await preview("observed");
        if ([320, 390, 1280].includes(width))
          assert.deepEqual(clean(await exportData()), clean(measured));
        await at("run").selectOption("1");
        await fit();
        await click("unfilter");
      } else assert.equal(await at("report").isVisible(), false);
      if (directed.length) {
        await click("followup");
        assert.equal(await content("badge"), "별도 재실행");
        assert.match(await content("cards"), /3,107ms→619ms/);
        assert.match(await content("cards"), /22건→22건/);
        assert.match(await content("design"), /120ms/);
        await preview("directed");
        await at("delay").selectOption("180ms");
        assert.equal(
          await page.locator("#pick option").count(),
          directed.filter((e) => e.name.endsWith(" · 180ms")).length,
        );
        if ([320, 390, 1280].includes(width))
          assert.deepEqual(
            clean(await exportData("CartBell-directed.csv")),
            clean(directed),
          );
        await click("reset");
        assert.equal(await at("delay").inputValue(), "");
        assert.match(await content("cards"), /3,204ms→766ms/);
      }
      await uploadData(fixture);
      assert.equal(
        await page
          .getByRole("table", { name: /네 방식/ })
          .getByRole("row")
          .count(),
        5,
      );
      assert.equal(await page.getByRole("rowheader").count(), 4);
      assert.match(await content("sample"), /선택 5건/);
      assert.match(await content("cards"), /160ms→320ms/);
      assert.match(await content("title"), /가격, 하락/);
      assert.match(await content("lanes"), /2ms 전/);
      assert.match(await content("lanes"), /499ms/);
      assert.equal(await page.locator("#pick option").count(), 5);
      await fit();
      await page.locator("#jumps button").nth(1).click();
      assert.equal(await at("subset").inputValue(), "gained");
      assert.match(await content("title"), /정상 복귀/);
      assert.equal(await at("next").isDisabled(), true);
      await at("subset").selectOption("isolated");
      assert.match(await content("lanes"), /종료 0ms 후/);
      assert.equal(await page.locator("#pick option").count(), 2);
      await click("next");
      assert.match(await content("title"), /마감 임박/);
      await click("prev");
      assert.match(await content("title"), /상품명/);
      await at("run").selectOption("1");
      assert.match(await content("sample"), /선택 3건/);
      await at("cause").selectOption("선점");
      assert.match(await content("sample"), /선택 1건/);
      await at("length").selectOption("enough");
      assert.equal(await at("noMatch").isVisible(), true);
      assert.equal(await at("results").isVisible(), false);
      assert.equal(await content("lanes"), "");
      await at("length").selectOption("brief");
      assert.match(await content("lanes"), /500ms 미만/);
      if ([320, 390, 1280].includes(width))
        assert.deepEqual(clean(await exportData()), fixture);
      await click("unfilter");
      await at("base").selectOption("3");
      assert.equal(await at("test").inputValue(), "2");
      assert.match(await content("cards"), /320ms→160ms/);
      await at("test").selectOption("3");
      assert.equal(await at("base").inputValue(), "2");
      await at("base").selectOption("0");
      assert.match(await content("cards"), /2건→3건/);
      await at("pick").selectOption("0");
      await at("pick").focus();
      await page.keyboard.press("ArrowDown");
      assert.equal(await at("pick").inputValue(), "1");
      await page.locator("#method summary").click();
      await page.locator("#csvGuide summary").click();
      await fit();
      await uploadData(wide);
      await fit();
      await click("clear");
      assert.equal(await content("cause"), "");
      assert.equal(await content("title"), "");
      assert.equal(await content("pick"), "");
      assert.equal(await at("export").isDisabled(), true);
      await upload(input.replace("선점", "<private>"));
      await at("error").waitFor({ state: "visible" });
      assert.doesNotMatch(await page.locator("body").innerText(), /private/);
      assert.equal(await at("report").isVisible(), false);
      if ([320, 390, 1280].includes(width)) {
        await click("clear");
        await upload(Buffer.from([255, 255]));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /UTF-8/);
        await click("clear");
        await upload(Buffer.alloc(LIMIT + 1));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /1 MiB/);
        await uploadData(fixture);
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        assert.equal(await content("summary"), "");
        assert.equal(await content("lanes"), "");
      }
      if (observed.length) {
        await click("reset");
        assert.equal(await content("badge"), "격리 실측");
        assert.equal(
          await page.locator("#pick option").count(),
          observed.length,
        );
      }
      const kit = html.match(/const kit =\s*"([^"]*)"/)[1];
      if (kit) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-CartBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px cartbell interaction checks passed");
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
