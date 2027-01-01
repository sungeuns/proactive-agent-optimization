"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-readycast.ko.html"),
  copy = process.env.OW_READYCAST_COPY || source,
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
  EXAMPLE,
  LAB,
  labAt,
  LIMIT,
  parse,
  analyze,
  classify,
  timings,
  summaryCsv,
  breakdown,
} = runInNewContext(
  model +
    "\n;({EXAMPLE,LAB,labAt,LIMIT,parse,analyze,classify,timings,summaryCsv,breakdown})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const lines = EXAMPLE.trimEnd().split("\n"),
  header = lines[0];
const row = (...values) => [header, ...values].join("\n") + "\n";
const first = lines[1].split(",");
const replace = (index, value) =>
  first.map((s, i) => (i === index ? value : s)).join(",");
const from = (r, id, m) => r.cases.get(id).rows.get(m);
const example = analyze(EXAMPLE);
assert.equal(
  LAB,
  fs.readFileSync(
    path.resolve(__dirname, "../examples/renew-readycast/lab.csv"),
    "utf8",
  ),
);
assert.equal(labAt(800), LAB);
assert.throws(() => labAt(999));
for (const deadline of [650, 800, 1100, 1500]) {
  const sample = analyze(labAt(deadline));
  assert.deepEqual(
    [sample.cases.size, sample.common, sample.eligible],
    [24, 24, 24],
  );
  assert.deepEqual(clean(sample.stats.map((s) => s.method)), [
    "START",
    "STORE",
    "AGENT",
    "ALL",
  ]);
  assert.deepEqual(
    clean(sample.stats.map((s) => s.hit)),
    deadline < 1100 ? [0, 0, 24, 24] : [24, 24, 24, 24],
  );
  const raw = analyze(LAB);
  for (const c of sample.cases.values()) {
    assert.equal(c.deadline, deadline);
    for (const [id, r] of c.rows) {
      assert.deepEqual(
        clean(r),
        clean({ ...raw.cases.get(c.id).rows.get(id), deadline }),
      );
    }
  }
  assert.ok(
    sample.stats.every(
      (s) =>
        s.callbacks === 24 &&
        s.shown === 24 &&
        s.miss === s.late &&
        s.short + s.wrong + s.extra === 0,
    ),
  );
  assert.match(
    summaryCsv(sample, false, deadline),
    new RegExp("lab_" + deadline + "ms,24,24,24,24,START"),
  );
}
assert.equal(
  EXAMPLE,
  fs.readFileSync(
    path.resolve(__dirname, "../examples/renew-readycast/paired.csv"),
    "utf8",
  ),
);
assert.deepEqual(clean(breakdown(example).pairs), [
  {
    left: "CAST",
    right: "POLL",
    leftOnly: 2,
    rightOnly: 0,
    both: 2,
    first: "A01",
  },
]);
assert.deepEqual(
  [example.cases.size, example.common, example.allEligible, example.eligible],
  [8, 6, 7, 5],
);
assert.deepEqual(clean(example.stats), [
  {
    method: "POLL",
    hit: 2,
    miss: 3,
    wrong: 1,
    late: 1,
    short: 0,
    extra: 0,
    shown: 4,
    callbacks: 5,
    missing: 0,
    unknown: 1,
  },
  {
    method: "CAST",
    hit: 4,
    miss: 1,
    wrong: 1,
    late: 0,
    short: 1,
    extra: 1,
    shown: 6,
    callbacks: 6,
    missing: 1,
    unknown: 0,
  },
]);
assert.deepEqual(clean(timings(from(example, "A01", "POLL"))), {
  stages: [100, 630, 120, 50, 250],
  total: 1150,
  slow: [1],
});
assert.deepEqual(clean(timings(from(example, "A06", "POLL"))), {
  stages: [120, null, null, 60, 290],
  total: 1510,
  slow: [],
});
assert.equal(classify(from(example, "A01", "POLL")).margin, -150);
assert.equal(classify(from(example, "A02", "POLL")).margin, 0);
assert.equal(classify(from(example, "A02", "POLL")).hit, true);
assert.equal(classify(from(example, "A03", "POLL")).miss, true);
assert.equal(classify(from(example, "A04", "POLL")).miss, false);
assert.equal(classify(from(example, "A04", "CAST")).wrong, true);
assert.equal(classify(from(example, "A05", "CAST")).short, true);
assert.equal(classify(from(example, "A07", "POLL")).status, "화면 미관측");
assert.equal(classify(from(example, "A08", "CAST")).status, "행 누락");
assert.doesNotMatch(summaryCsv(example, true), /A0\d/);
assert.match(
  summaryCsv(example, true),
  /example,8,6,7,5,POLL,2,3,1,1,0,0,4,5,0,1\r\n/,
);
assert.match(
  summaryCsv(example, false),
  /local,8,6,7,5,CAST,4,1,1,0,1,1,6,6,1,0\r\n/,
);
const quoted =
  "\uFEFF" +
  lines
    .map((l) =>
      l
        .split(",")
        .map((f) => '"' + f + '"')
        .join(","),
    )
    .join("\r\n");
assert.deepEqual(clean(analyze(quoted).stats), clean(example.stats));
const exact = row("A,constructor,1,500,,,,,0,500,1,1");
const limit = row("A,constructor,1,499,,,,,0,499,0,10000");
assert.equal(analyze(exact).stats[0].hit, 1);
assert.equal(analyze(exact).stats[0].callbacks, 0);
assert.deepEqual(clean(analyze(limit).stats[0]), {
  method: "constructor",
  hit: 0,
  miss: 1,
  wrong: 1,
  late: 1,
  short: 1,
  extra: 9999,
  shown: 1,
  callbacks: 0,
  missing: 0,
  unknown: 0,
});
assert.equal(analyze(row(lines[7], lines[8])).eligible, 0);
assert.equal(analyze(row(lines[13], lines[14])).common, 0);
assert.equal(analyze(row(lines[1], lines[4])).common, 0);
assert.equal(analyze(row(lines[1])).stats.length, 1);
assert.equal(analyze(row(replace(3, 2147483647))).stats[0].hit, 1);
for (const invalid of [
  "",
  header,
  header + "\n",
  EXAMPLE + "\n",
  EXAMPLE.replace("eligible", "ELIGIBLE"),
  EXAMPLE.replace("A01", '"A01'),
  EXAMPLE.replace("A01", "A01\r"),
  row(",,,,,,,,,,,"),
  row(lines[1] + ","),
  row(lines[1], lines[1]),
  row(lines[1], lines[2].replace("1500", "1501")),
  row(lines[1], lines[2].replace("1,1500", "0,1500")),
  row(...Array.from({ length: 9 }, (_, i) => replace(1, "M" + i))),
  "A".repeat(LIMIT + 1),
  ...[
    [0, "=1"],
    [0, "가"],
    [0, "_"],
    [0, "A".repeat(33)],
    [1, "<svg>"],
    [1, ""],
    [1, " POLL"],
    [2, ""],
    [2, 2],
    [3, 0],
    [3, 2147483648],
    [4, 731],
    [4, "-1"],
    [4, "02"],
    [4, "0.5"],
    [4, "1e3"],
    [5, " "],
    [6, 901],
    [7, 1151],
    [8, 890],
    [8, ""],
    [9, 0],
    [9, ""],
    [10, -1],
    [10, 2],
    [10, ""],
    [11, 10001],
    [11, ""],
    [11, 0],
  ].map(([i, v]) => row(replace(i, v))),
  ...[8, 9, 10].map((i) =>
    row(
      lines[5]
        .split(",")
        .map((x, j) => (i === j ? 1 : x))
        .join(","),
    ),
  ),
])
  assert.throws(() => parse(invalid), undefined, invalid.slice(0, 100));
const many = Array.from({ length: 10000 }, (_, i) => replace(0, "R" + i));
assert.equal(analyze(row(...many)).eligible, 10000);
assert.throws(() => parse(row(...many, lines[1])));
console.log("ReadyCast paired timing, validation and privacy checks passed.");

function parity(observations) {
  const audit = path.resolve(
    __dirname,
    "../tools/offerwatch_renew_readycast_audit.py",
  );
  const py = JSON.parse(
    require("node:child_process").execFileSync(
      "python3",
      [
        "-B",
        "-S",
        "-c",
        'import json,runpy,sys; print(json.dumps(runpy.run_path(sys.argv[1])["summarize"](sys.argv[2].encode())))',
        audit,
        observations,
      ],
      {
        timeout: 5000,
        encoding: "utf8",
      },
    ),
  );
  const report = analyze(observations);
  const { medians, pairs } = breakdown(report);
  assert.equal(report.common, py.comparable);
  assert.equal(report.cases.size, py.cases);
  assert.deepEqual(
    clean(
      pairs.map(({ left, right, leftOnly, rightOnly, both }) => ({
        left,
        right,
        leftOnly,
        rightOnly,
        both,
      })),
    ),
    py.pairs,
  );
  for (const s of report.stats) {
    const m = py.methods[s.method];
    assert.deepEqual(
      [
        report.eligible,
        s.hit,
        s.miss,
        s.wrong,
        s.late,
        s.short,
        s.extra,
        s.missing,
        s.unknown,
      ],
      [
        m.eligible,
        m.hits,
        m.missed,
        m.false,
        m.late,
        m.short,
        m.duplicates,
        m.missingRows,
        m.unobserved,
      ],
    );
    assert.deepEqual(
      clean(medians.find((x) => x.method === s.method).stages),
      Object.values(m.stageMs),
    );
  }
}
assert.deepEqual(
  clean(
    breakdown(example).medians.map((s) => s.stages.map((t) => [t.n, t.median])),
  ),
  [
    [
      [6, 100],
      [5, 630],
      [5, 160],
      [5, 50],
      [4, 215],
    ],
    [
      [6, 100],
      [6, 100],
      [6, 145],
      [6, 70],
      [6, 135],
    ],
  ],
);
if (process.argv.includes("--parity")) {
  const cases = [];
  for (let i = 0; i < 97; i++)
    for (let j = 0; j < 4; j++) {
      const p = i * 4 + j;
      if (i % 19 === 3 && j === 2) continue;
      const seen = p % 31 === 0 ? null : p % 7 === 0 ? 0 : 1 + (p % 3);
      const t = 350 + ((p * 37) % 700);
      cases.push(
        [
          "K" + i,
          "M" + j,
          i % 4 === 2 ? 0 : 1,
          1300,
          10,
          p % 5 ? 50 : null,
          70,
          100,
          seen ? t : null,
          seen ? 400 + (p % 300) : null,
          seen ? (p % 9 ? 1 : 0) : null,
          seen,
        ].join(","),
      );
    }
  for (const data of [
    EXAMPLE,
    LAB,
    labAt(650),
    labAt(1100),
    labAt(1500),
    quoted,
    exact,
    limit,
    row(lines[13], lines[14]),
    row(...cases),
  ])
    parity(data);
  console.log(
    "ReadyCast Python CLI and browser counts, pairs and stage medians agree.",
  );
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 361, 390, 411, 480, 481, 600, 720, 721, 850, 851, 1280,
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
              "html,body,header,main,section,p,article,button,label,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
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
              "readycast-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const upload = async (buffer) =>
        at("file").setInputFiles({
          name: "sample.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(buffer),
        });
      const choose = async (value) => at("pick").selectOption(value);
      const paste = async (raw) => {
        await click("paste");
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "raw",
        );
        await at("raw").fill(raw);
        await click("apply");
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
      assert.match(await content("badge"), /가상 예시/);
      assert.match(await content("coverage"), /전체 8건 중 공통 6건/);
      assert.match(await content("scores"), /40%/);
      assert.match(await content("scores"), /80%/);
      assert.match(await content("warning"), /2건/);
      assert.match(await content("case"), /기기 수신 630ms/);
      assert.match(await content("case"), /150ms 지각/);
      await preview("start");
      await click("lab");
      assert.equal(await content("badge"), "격리 실측");
      assert.equal(await at("deadline").inputValue(), "800");
      assert.match(await content("labResult"), /300ms/);
      assert.match(await content("case"), /첫 표시까지 423ms/);
      assert.match(await content("case"), /최장 구간 수신→검산 354ms/);
      assert.match(await content("case"), /최장 구간 요청→수신 53ms/);
      assert.match(await content("scores"), /판매자만 상주/);
      const rates = () => page.locator(".result strong").allTextContents();
      assert.deepEqual(await rates(), ["0%", "0%", "100%", "100%"]);
      await preview("lab");
      await choose("repeat_3_4");
      for (const d of [650, 1100, 1500]) {
        await at("deadline").selectOption(String(d));
        assert.equal(await at("pick").inputValue(), "repeat_3_4");
        assert.deepEqual(
          await rates(),
          d < 1100 ? ["0%", "0%", "100%", "100%"] : Array(4).fill("100%"),
        );
        assert.match(await content("case"), /첫 표시까지 20ms/);
        await fit();
      }
      if (width === 390 || width === 1280)
        assert.deepEqual(await download("export"), [
          "ReadyCast-summary.csv",
          summaryCsv(analyze(labAt(1500)), false, 1500),
        ]);
      await click("reset");
      assert.equal(await at("labPanel").isVisible(), false);
      assert.equal(await content("badge"), "가상 예시");
      assert.deepEqual(await rates(), ["40%", "80%"]);
      await choose("A03");
      assert.match(await content("case"), /콜백 뒤 표시 없음/);
      await choose("A07");
      assert.match(await content("case"), /콜백 뒤 화면 미관측/);
      await choose("A08");
      assert.match(await content("case"), /행 누락/);
      await choose("A06");
      assert.match(await content("case"), /최장 구간 미상/);
      assert.equal(await page.locator(".track .unknown").count(), 1);
      await preview("gaps");
      await page.locator("#diagnostics summary").click();
      assert.match(await content("breakdown"), /CAST만 2건/);
      await fit();
      await page.locator("#diagnostics button").click();
      assert.equal(await at("pick").inputValue(), "A01");
      await preview("paired");
      await page.locator("#guide summary").click();
      await fit();
      await click("clear");
      assert.equal(await at("report").isVisible(), false);
      assert.equal(await content("scores"), "");
      assert.equal(await content("case"), "");
      assert.equal(await at("export").isDisabled(), true);
      await click("lab");
      await paste(row(replace(0, "PRIVATEKEY")));
      assert.equal(await at("labPanel").isVisible(), false);
      await click("lab");
      assert.doesNotMatch(await content("pick"), /PRIVATEKEY/);
      assert.equal(await at("raw").inputValue(), "");
      await upload(quoted);
      await page
        .locator("#badge", { hasText: "내 CSV" })
        .waitFor({ state: "visible" });
      assert.equal(await at("labPanel").isVisible(), false);
      assert.equal(await content("badge"), "내 CSV");
      assert.doesNotMatch(await content("scores"), /변경 전송/);
      await paste(row(lines[13], lines[14]));
      assert.match(await content("warning"), /계산할 수 없습니다/);
      assert.doesNotMatch(await content("scores"), /%/);
      await paste(row(lines[7], lines[8]));
      assert.match(await content("scores"), /—/);
      assert.match(await content("case"), /안내 보류 대상/);
      await paste(exact);
      assert.match(await content("warning"), /한 방식/);
      assert.match(await content("scores"), /100%/);
      assert.match(await content("case"), /첫 표시까지 0ms/);
      const wide = row(
        ...Array.from({ length: 8 }, (_, i) =>
          [
            "T".repeat(32),
            "Z".repeat(31) + i,
            1,
            2147483647,
            1,
            1,
            2,
            2,
            2147483647,
            2147483647,
            0,
            10000,
          ].join(","),
        ),
      );
      await paste(wide);
      await page.locator("#diagnostics summary").click();
      await fit();
      await paste(row(replace(0, "<secret>")));
      assert.equal(await at("report").isVisible(), false);
      assert.doesNotMatch(await page.locator("body").innerText(), /secret/);
      assert.match(await content("error"), /2행/);
      await click("reset");
      if ([320, 390, 1280].includes(width)) {
        assert.deepEqual(await download("example"), [
          "ReadyCast-example.csv",
          EXAMPLE,
        ]);
        assert.deepEqual(await download("export"), [
          "ReadyCast-summary.csv",
          summaryCsv(example, true),
        ]);
        await upload(Buffer.from([255, 255]));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /UTF-8/);
        assert.equal(await at("report").isVisible(), false);
        await upload(Buffer.alloc(LIMIT + 1));
        await at("error").waitFor({ state: "visible" });
        assert.match(await content("error"), /1 MiB/);
        await upload(EXAMPLE);
        await at("report").waitFor({ state: "visible" });
        assert.deepEqual(await download("export"), [
          "ReadyCast-summary.csv",
          summaryCsv(example, false),
        ]);
        await at("pick").focus();
        await page.keyboard.press("ArrowDown");
        assert.equal(await at("pick").inputValue(), "A02");
        await at("paste").focus();
        await page.keyboard.press("Enter");
        await at("raw").fill("private");
        await click("cancel");
        assert.equal(await at("raw").inputValue(), "");
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        assert.equal(await content("case"), "");
        assert.equal(await content("pick"), "");
        await click("reset");
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-ReadyCastTools.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px readycast interaction checks passed");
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
