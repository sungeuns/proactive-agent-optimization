"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-unitbell.ko.html"),
  copy = process.env.OW_UNITBELL_COPY || source,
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
  timely,
  diagnose,
  field,
  LIMIT,
  DAY,
  MAX_CAP,
  POLICIES,
  exportCsv,
} = runInNewContext(
  model +
    "\n;({SAMPLE,observed,DEFAULTS,parse,compare,timely,diagnose,field,LIMIT,DAY,MAX_CAP,POLICIES,exportCsv})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));

const sample = parse(SAMPLE),
  base = compare(sample, 2, 196000, 100, 0),
  limited = compare(sample, 2, 196000, 100, 2000);
assert.deepEqual(clean(DEFAULTS), {
  qty: 2,
  cap: 196000,
  delay: 100,
  cooldown: 0,
});
function summary({ events, ...counts }) {
  return { candidates: events.length, ...counts };
}
assert.deepEqual(summary(base.methods.flag), {
  candidates: 6,
  issued: 5,
  timely: 3,
  missed: 6,
  unsupported: 1,
  late: 1,
  blocked: 0,
  stale: 3700,
});
assert.deepEqual(summary(base.methods.units), {
  candidates: 9,
  issued: 8,
  timely: 7,
  missed: 2,
  unsupported: 0,
  late: 1,
  blocked: 0,
  stale: 0,
});
const groups = diagnose(sample, base).groups;
assert.deepEqual(clean(groups.returning), [1, 2, 5, 7]);
assert.deepEqual(clean(groups.stale), [0, 3, 4, 6]);
assert.deepEqual(clean(groups.late), [8]);
assert.deepEqual(clean(base.methods.flag.events[0]), {
  start: 460,
  end: 4080,
  total: 196000,
  at: 560,
  status: "sent",
  match: null,
  stale: 1740,
});
assert.equal(base.methods.flag.events[1].match, 5100);
assert.equal(base.methods.flag.events[1].end, 5670);
assert.equal(timely(base.methods.flag.events.at(-1)), true);
assert.equal(
  timely(compare(sample, 2, 196000, 101, 0).methods.units.events.at(-1)),
  false,
);
assert.equal(
  compare(sample, 2, 196000, 100, 1730).methods.units.events[1].status,
  "sent",
);
assert.equal(
  compare(sample, 2, 196000, 100, 1731).methods.units.events[1].status,
  "blocked",
);
assert.equal(field("cap", "3,000,000,000"), MAX_CAP);
for (const text of ["-1", "0.1", "01", "1,00", "1e3", "", " 1", "3000000001"])
  assert.equal(field("cap", text), null);
for (const args of [
  [1, 1, 0, -1],
  [1, 1, DAY + 1, 0],
  [1, 0, 0, 0],
  [1, MAX_CAP + 1, 0, 0],
  [0, 100, 0, 0],
  [100, 1, 0, 0],
  [1.1, 1, 0, 0],
  [1, 1, 1.5, 0],
])
  assert.throws(() => compare(sample, ...args));
const csv = (body) => "ms,unit,shipping,available\n" + body + "\n";
const edge = csv("0,1,0,0\n1,30000000,30000000,999999\n86400000,,,end");
const limit = compare(parse(edge), 99, MAX_CAP, 0, 0);
assert.equal(limit.methods.units.events[0].total, MAX_CAP);
assert.deepEqual(clean(parse(edge).at(-1)), [DAY, null, null, "end"]);
// Availability during review cannot retroactively support the first trigger.
const recovery = csv("0,2,0,0\n100,1,0,1\n200,1,0,2\n1000,,,end");
const after = compare(parse(recovery), 2, 2, 100, 0).methods;
assert.equal(after.flag.unsupported, 1);
assert.equal(after.flag.stale, 0);
assert.equal(after.flag.timely, 0);
assert.equal(after.units.timely, 1);
// Equal delivered sums continue the same event, changed but affordable sums close without a fresh alert.
const totals = csv(
  "0,5,0,0\n100,4,2,5\n600,5,0,6\n900,4,0,5\n1100,4,0,?\n1300,3,0,4\n2000,,,end",
);
const same = compare(parse(totals), 2, 10, 0, 0);
assert.equal(same.methods.flag.events.length, 1);
assert.equal(same.methods.units.events[0].end, 900);
assert.equal(same.methods.flag.events[0].total, 10);
const large = csv(
  Array.from(
    { length: 4095 },
    (_, i) => i + (",1000,0," + [0, 1, 2, 3][i % 4]),
  ).join("\n") + "\n4095,,,end",
);
assert.equal(parse(large).length, 4096);
assert.deepEqual(parse("\uFEFF" + SAMPLE.replaceAll("\n", "\r\n")), sample);
assert.deepEqual(clean(parse(csv('"0","1","0","?"\n"1",,,"end"'))), [
  [0, 1, 0, null],
  [1, null, null, "end"],
]);
for (const rows of [
  "0,,,end",
  "0,1,0,1\n1,1,0,1",
  "1,1,1,1\n2,,,end",
  "0,1,0,?\n0,,,end",
  "0,1,0,0\n01,,,end",
  "0,1,0,1\n86400001,,,end",
  "0,,,end\n1,,,end",
  "0,1,1,1\n1,1,,end",
  "0,1,0,0\n1,,,end\n",
  "0,1,0,?\r1,,,end",
  "0,1,0,2\n1,,,end,",
  ...[
    "1,0,",
    "1,0,-1",
    "1,0,1000000",
    "1,0,00",
    "0,0,0",
    "1,1, ?",
    "1,1,unknown",
    "1,1,=1",
    "1,,0",
    "1,-1,0",
    "1,30000001,0",
    "30000001,0,1",
    "1,0,1,0",
  ].map((x) => "0," + x + "\n1,,,end"),
])
  assert.throws(() => parse(csv(rows)));
for (const bad of [
  "a".repeat(LIMIT + 1),
  SAMPLE.replace("shipping", "other"),
  large.replace("4095,,,end", "4095,1,0,1\n4096,,,end"),
])
  assert.throws(() => parse(bad));
assert.throws(() => exportCsv(base, "=1+1"));
const measured = observed && compare(parse(observed), 2, 196000, 100, 0);
if (observed) {
  assert.deepEqual(summary(measured.methods.flag), {
    candidates: 12,
    issued: 12,
    timely: 6,
    missed: 6,
    unsupported: 5,
    late: 0,
    blocked: 0,
    stale: 6813,
  });
  assert.deepEqual(summary(measured.methods.units), {
    candidates: 12,
    issued: 12,
    timely: 11,
    missed: 1,
    unsupported: 0,
    late: 0,
    blocked: 0,
    stale: 0,
  });
  const single = compare(parse(observed), 1, 196000, 100, 0).methods;
  assert.deepEqual(single.flag, single.units);
  assert.equal(single.flag.timely, 2);
  assert.equal(diagnose(parse(observed), measured).groups.returning.length, 5);
}
const before = compare(parse(recovery), 2, 2, 99, 0);
assert.equal(diagnose(parse(recovery), before).groups.atIssue.length, 1);
assert.equal(
  diagnose(parse(recovery), compare(parse(recovery), 2, 2, 100, 0)).groups
    .atIssue.length,
  0,
);
const drop = csv("0,1,0,0\n100,1,0,2\n200,1,0,1\n1000,,,end");
const dropped = compare(parse(drop), 2, 2, 100, 0);
assert.equal(dropped.methods.flag.unsupported, 0);
assert.equal(dropped.methods.flag.stale, 800);
assert.equal(diagnose(parse(drop), dropped).groups.atIssue.length, 1);
for (const [name, data] of [
  ["sample", SAMPLE],
  ["stream", observed],
]) {
  const filename = path.resolve("examples/renew-unitbell", name + ".csv");
  if (data && fs.existsSync(filename))
    assert.equal(
      data,
      fs.readFileSync(filename, "utf8").replaceAll("\r\n", "\n"),
    );
}
// Five stock/price states for each of five observations, covering every order.
for (let mask = 0; mask < 3125; mask++) {
  const history = Array.from(
    { length: 5 },
    (_, i) =>
      500 * i +
      [",1,0,0", ",1,0,1", ",1,0,2", ",1,0,?", ",2,0,3"][
        Math.floor(mask / 5 ** i) % 5
      ],
  );
  const rows = parse(csv(history.join("\n") + "\n2500,,,end"));
  const single = compare(rows, 1, 2, 100, 700).methods;
  assert.deepEqual(single.flag, single.units);
  const { flag, units } = compare(rows, 2, 2, 0, 0).methods;
  assert.equal(units.unsupported + units.stale + units.missed, 0);
  assert.equal(flag.timely + flag.missed, units.timely);
  assert.equal(flag.issued, flag.timely + flag.unsupported);
  let stale = 0;
  for (const [time, , , n] of rows.slice(0, -1))
    if (n === 1 && flag.events.some((e) => e.at <= time && time < e.end))
      stale += 500;
  assert.equal(flag.stale, stale);
}
console.log("UnitBell boundaries and 3,125 histories passed");
if (process.argv.includes("--parity")) {
  const dir = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "ow-unitbell-"),
  );
  const file = path.join(dir, "case.csv");
  try {
    let n = 0;
    for (const text of [
      SAMPLE,
      observed,
      large,
      edge,
      recovery,
      totals,
      "\uFEFF" + SAMPLE.replaceAll("\n", "\r\n"),
    ].filter(Boolean)) {
      fs.writeFileSync(file, text);
      for (const args of [
        [2, 196000, 100, 0],
        [1, 196000, 100, 1200],
        [3, 196000, 0, DAY],
        [99, MAX_CAP, 0, 0],
        [1, 1, DAY, DAY],
        [2, 195999, 101, 1100],
        [2, 196000, 100, 2000],
      ]) {
        const expected = JSON.parse(
          require("node:child_process").execFileSync(
            "python3",
            [
              "-I",
              "-B",
              "-S",
              path.resolve("tools/offerwatch_renew_unitbell_compare.py"),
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
              "unitbell-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const check = async (result, type) => {
        assert.ok(await at("report").isVisible());
        assert.equal(await content("badge"), type);
        for (const method of POLICIES) {
          const scores = await page
            .locator(".score." + method + " [role=cell] b")
            .allTextContents();
          const summary = result.methods[method];
          assert.deepEqual(
            scores,
            [
              "issued",
              "timely",
              "missed",
              "unsupported",
              "late",
              "blocked",
              "stale",
            ].map((k) => summary[k].toLocaleString("ko-KR")),
          );
        }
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
      assert.ok(await at("stockbell").isHidden());
      assert.match(await content("impact"), /수량 복귀 4건/);
      assert.match(await content("scene"), /1개 가능 \/ 2개 필요/);
      assert.match(await content("decisions"), /1,740ms/);
      await preview("start");
      await page.locator('#decisions [data-direction="forward"]').click();
      assert.match(await content("scene"), /1,480ms/);
      await page.locator('#decisions [data-direction="back"]').click();
      await page.locator('[data-group="returning"]').click();
      assert.equal(await at("pick").inputValue(), "1");
      assert.match(await content("decisions"), /새 후보 없음/);
      await page.locator("#decisions button").click();
      assert.equal(await at("pick").inputValue(), "0");
      await click("next");
      await click("previous");
      await at("pick").selectOption("8");
      assert.match(await content("decisions"), /검토 지연/);
      await page.locator("#tradeoff button").click();
      await check(limited, "가상 예시");
      await page.locator('[data-group="blocked"]').click();
      assert.match(await content("decisions"), /간격 차단/);
      await click("defaults");
      for (const qty of [1, 3, 2]) {
        await page.locator('[data-qty="' + qty + '"]').click();
        await check(compare(sample, qty, 196000, 100, 0), "가상 예시");
      }
      await at("qty").fill("100");
      await at("qty").press("Enter");
      assert.ok(await at("error").isVisible());
      await at("qty").fill("2");
      await at("delay").fill("101");
      await at("cooldown").fill("1,200");
      await click("apply");
      await check(compare(sample, 2, 196000, 101, 1200), "가상 예시");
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
        assert.match(await content("metrics"), /6,813ms/);
        assert.match(await content("scene"), /930ms/);
        await page.locator('#decisions [data-direction="forward"]').click();
        assert.match(await content("scene"), /1,884ms/);
        assert.match(await content("decisions"), /적시 안내/);
        if (width === 1280)
          await download(
            "save",
            "UnitBell-results.csv",
            exportCsv(measured, "observed"),
          );
        for (const qty of [1, 3]) {
          await page.locator('[data-qty="' + qty + '"]').click();
          await check(
            compare(parse(observed), qty, 196000, 100, 0),
            "매장 기록",
          );
        }
        assert.match(await content("empty"), /292,000원/);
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
          "UnitBell-results.csv",
          exportCsv(base, "local"),
        );
        await upload(large);
        await page.locator("#status", { hasText: "4,095행" }).waitFor();
        await fit();
      }
      if ([320, 390, 1280].includes(width)) {
        await upload(edge);
        await page.locator("#status", { hasText: "86,400,000ms" }).waitFor();
        await at("qty").fill("99");
        await at("cap").fill("3,000,000,000");
        await at("delay").fill("0");
        await click("apply");
        await check(limit, "내 CSV");
        await fit();
        assert.match(await content("scene"), /3,000,000,000원/);
      }
      for (const invalid of [
        SAMPLE.replace("?", "secret-value"),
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
        assert.equal(file.suggestedFilename(), "OfferWatch-UnitBell.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px unitbell interaction checks passed");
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
