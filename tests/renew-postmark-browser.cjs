"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const base = path.resolve(__dirname, "..");
const original = path.join(base, "docs/renew-postmark.ko.html");
const copy = process.env.OW_POSTMARK_COPY || original;
const html = fs.readFileSync(original, "utf8");
const marker =
  /(<script id="sample" type="text\/plain">)([\s\S]*?)(<\/script>)/;
const sample = html.match(marker)[2];
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { HEADER, LIMIT, analyse, parseCSV } = runInNewContext(
  model + "\n;({ HEADER, LIMIT, analyse, parseCSV })",
  { TextEncoder },
);
const plain = (object) => JSON.parse(JSON.stringify(object));
const check = (raw) => plain(analyse(raw).report);
const dataFile =
  process.env.OW_POSTMARK_SAMPLE ||
  path.join(base, "examples/renew-postmark/observations.csv");
if (process.argv.includes("--embed")) {
  const data = fs.readFileSync(dataFile, "utf8");
  check(data);
  assert(
    !data.includes("\r") && !data.startsWith("\ufeff"),
    "Embed LF CSV without a BOM so HTML does not normalize the bytes",
  );
  process.stdout.write(
    html.replace(marker, (_, before, old, after) => before + data + after),
  );
  return;
}
assert.equal(html, fs.readFileSync(copy, "utf8"));
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|indexedDB|sessionStorage|sendBeacon|XMLHttpRequest)\b/i,
);
assert.equal(sample, fs.readFileSync(dataFile, "utf8"));
assert.deepEqual(
  check(sample),
  JSON.parse(
    fs.readFileSync(
      path.join(base, "results/measured/catch-renew-postmark.json"),
      "utf8",
    ),
  ).diagnosis,
);
assert(
  parseCSV(sample).some(
    (r) =>
      r.screen === "quiet" &&
      r.expected === "1" &&
      r.http === "204" &&
      r.worker_ms !== null &&
      r.deadline_ms - r.worker_ms < 1420,
  ),
);

const fmt = (rows) =>
  [HEADER, ...rows.map((r) => r.join(","))].join("\n") + "\n";
const shown = [
  "arrival",
  "A",
  1,
  1000,
  5000,
  1100,
  1200,
  204,
  1300,
  1400,
  2400,
  2500,
  "shown",
];
const quiet = [
  "arrival",
  "B",
  1,
  1000,
  5000,
  3800,
  3900,
  204,
  null,
  null,
  null,
  null,
  "quiet",
];
const scenarios = fmt([
  quiet,
  shown,
  [
    "cart",
    "B",
    1,
    1000,
    5000,
    1250,
    1300,
    204,
    4200,
    4300,
    4700,
    5000,
    "shown",
  ],
  [
    "gap",
    "B",
    1,
    1000,
    5000,
    null,
    4100,
    204,
    null,
    null,
    null,
    null,
    "unknown",
  ],
  [
    "early",
    "B",
    1,
    1000,
    2000,
    1100,
    1300,
    204,
    null,
    null,
    null,
    null,
    "quiet",
  ],
  [
    "body",
    "B",
    1,
    1000,
    5000,
    1400,
    3800,
    204,
    4200,
    null,
    null,
    null,
    "quiet",
  ],
  [
    "blind",
    "B",
    1,
    1000,
    5000,
    1400,
    1600,
    204,
    null,
    null,
    null,
    null,
    "unknown",
  ],
  ["negative", "B", 0, ...shown.slice(3)],
  ["unknown", "B", null, ...shown.slice(3)],
  [
    "unverified",
    "B",
    1,
    1000,
    5000,
    1100,
    1200,
    204,
    null,
    1300,
    2300,
    2400,
    "shown",
  ],
  [
    "limit",
    "B",
    1,
    1000,
    5000,
    3580,
    3580,
    204,
    3580,
    3581,
    4581,
    4582,
    "shown",
  ],
]);
const target = check(scenarios);
assert.deepEqual(target.pairs, [
  { a: "A", b: "B", comparable: 1, both: 0, a_only: 1, b_only: 0, neither: 0 },
]);
const { headroom, lags, ...counts } = target.routes.B;
assert.deepEqual(counts, {
  rows: 10,
  expected: 8,
  negative: 1,
  unlabelled: 1,
  correct: 1,
  missed: 3,
  wrong: 1,
  quiet: 3,
  unknown: 2,
  unverified: 1,
  late: 1,
  short: 1,
});
assert.deepEqual(headroom.worker_ms, { missing: 1, late: 2, ready: 5 });
assert.deepEqual(lags.saved_shown, {
  count: 5,
  median_ms: 400,
  p95_ms: 3300,
  max_ms: 3300,
});
for (const text of [
  scenarios.trimEnd(),
  "\ufeff" + scenarios.replaceAll("\n", "\r\n"),
])
  assert.deepEqual(check(text), target);
const longName = "Q".repeat(48);
const largest = fmt([
  [
    longName,
    longName,
    1,
    1,
    999999999999999,
    1,
    1,
    599,
    2,
    999999999999999,
    999999999999999,
    999999999999999,
    "shown",
  ],
]);
assert.equal(
  check(largest).routes[longName].lags.saved_shown.max_ms,
  999999999999998,
);
const boundary = fmt(
  Array.from({ length: 10000 }, (_, i) => [String(i), ...shown.slice(1)]),
);
assert.equal(check(boundary).routes.A.correct, 10000);
const one = fmt([shown]);
const wrong = (idx, val) => fmt([shown.with(idx, val)]);
const malformed = [
  "",
  HEADER,
  HEADER + "\n",
  one + "\n",
  one + one,
  one.replace("case", "Case"),
  one.replace("\n", "\r\n"),
  "\ufeff\ufeff" + one,
  one.replaceAll("\n", "\r"),
  one.trimEnd() + ",0",
  one.replace("arrival", "<script>"),
  "x".repeat(LIMIT + 1),
  "가".repeat(700000),
  boundary + shown.join(",") + "\n",
  fmt([shown, shown]),
  ...[
    [2, 0],
    [3, 900],
    [4, 5001],
  ].map(([i, v]) => fmt([shown, quiet.with(i, v)])),
  ...[0, 1].flatMap((i) =>
    [
      "",
      longName + "1",
      "@x",
      "_proto",
      "<x>",
      "ㄱ",
      ".",
      "constructor ",
      "=10",
      "-20",
      "x\u0000",
      "x\u2028",
      "x\r",
    ].map((v) => wrong(i, v)),
  ),
  ...[3, 4, 5, 6, 8, 9, 10, 11].flatMap((i) =>
    [
      "0",
      "-1",
      "+1",
      "01",
      " 2",
      "1e1",
      "2.0",
      "1\u000b",
      "1\u2028",
      "４",
      "1000000000000000",
    ].map((v) => wrong(i, v)),
  ),
  ...[3, 4, 9, 10, 11].map((i) => wrong(i, null)),
  ...[
    [2, "yes"],
    [4, 1000],
    [4, 999],
    [5, 999],
    [6, 1099],
    [8, 1199],
    [9, 1299],
    [10, 1399],
    [11, 2399],
    [7, 600],
    [7, 99],
    [7, "0204"],
    [12, "quiet"],
    [12, "unknown"],
    [12, "Shown"],
  ].map(([i, v]) => wrong(i, v)),
  fmt([quiet.with(12, "shown")]),
  fmt([quiet.with(11, 4000)]),
];
for (const text of malformed)
  assert.throws(() => check(text), undefined, JSON.stringify(text.slice(-96)));
const parity = [
  sample,
  scenarios,
  largest,
  fmt([
    ["constructor", "toString", ...shown.slice(2)],
    ["constructor", "10", ...quiet.slice(2)],
    ["other", "constructor", ...quiet.slice(2)],
  ]),
];
// Enumerate all paired outcomes, including absence of screen or verification.
let combinations = 0;
for (const expected of ["", 0, 1]) {
  const variants = [
    [null, null, null, null, "quiet"],
    [null, null, null, null, "unknown"],
    [null, 3000, 4000, 4100, "shown"],
    ...[999, 1000, 1001].flatMap((d) =>
      [4999, 5000, 5001].map((t) => [1600, 3000, 3000 + d, t, "shown"]),
    ),
  ];
  const outcome = (v) =>
    expected !== 1 || v[4] === "unknown" || (v[4] === "shown" && v[0] === null)
      ? null
      : v[4] === "shown" && v[2] >= 4000 && v[3] < 5000;
  for (const left of variants)
    for (const right of variants) {
      const build = (name, v) => [
        "pair",
        name,
        expected,
        ...shown.slice(3, 8),
        ...v,
      ];
      const raw = fmt([build("a", left), build("b", right)]);
      const report = check(raw);
      const a = outcome(left),
        b = outcome(right),
        ok = a !== null && b !== null;
      assert.deepEqual(report.pairs[0], {
        a: "a",
        b: "b",
        comparable: +ok,
        both: +(ok && a && b),
        a_only: +(ok && a && !b),
        b_only: +(ok && !a && b),
        neither: +(ok && !a && !b),
      });
      assert.equal(report.routes.a.correct, Number(a === true));
      assert.equal(report.routes.b.correct, Number(b === true));
      parity.push(raw);
      combinations++;
    }
}
console.log(
  combinations +
    " paired checks, " +
    malformed.length +
    " malformed inputs, 10,000-row boundary passed",
);
async function python() {
  let seed = 1141;
  const pick = (n) =>
    (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n;
  for (let i = 0; i < 1100; i++) {
    const rows = [];
    for (let j = 0, n = 1 + pick(8); j < n; j++) {
      const saved = 1800000000000 + pick(20000),
        expected = [1, 1, 1, 0, null][pick(5)],
        end = saved + 1 + pick(9000);
      for (const route of ["fast", "slow", "10", "2", "constructor"].slice(
        0,
        pick(5) + 1,
      )) {
        const screen = ["unknown", "quiet", "shown", "shown"][pick(4)];
        let t = saved;
        const step = () => (t += pick(1400));
        const opt = () => (pick(5) ? step() : null);
        rows.push([
          "r" + j,
          route,
          expected,
          saved,
          end,
          opt(),
          opt(),
          [204, 500, null][pick(3)],
          opt(),
          ...(screen === "shown"
            ? [step(), step(), step()]
            : [null, null, null]),
          screen,
        ]);
      }
    }
    const raw =
      (i % 4 ? "" : "\ufeff") +
      fmt(rows).replaceAll("\n", i % 2 ? "\n" : "\r\n");
    parity.push(raw);
  }
  const cases = [
    ...parity.map((s) => JSON.stringify([s, check(s)])),
    ...malformed
      .filter((s) => s.length < 2048)
      .map((s) => JSON.stringify([s, null])),
  ];
  const script = [
    "import json,sys",
    "from tools.offerwatch_renew_postmark import diagnose",
    "for i,line in enumerate(sys.stdin,1):",
    "    text,want=json.loads(line)",
    "    try: got=diagnose(text.encode())",
    "    except ValueError: got=None",
    "    assert want==got,(i,text,want,got)",
    "print(i)",
  ].join("\n");
  const proc = require("node:child_process").spawn(
    "python3",
    ["-E", "-B", "-S", "-c", script],
    { cwd: base, stdio: ["pipe", "pipe", "inherit"], timeout: 90000 },
  );
  const done = require("node:events").once(proc, "close");
  let output = "";
  proc.stdout.setEncoding("utf8");
  proc.stdout.on("data", (s) => (output += s));
  proc.stdin.end(cases.join("\n"));
  const [exit] = await done;
  assert.equal(exit, 0);
  assert.equal(Number(output), cases.length);
  console.log(cases.length + " reports matched the Python implementation");
}
async function browserCheck() {
  const chromium = require("playwright").chromium;
  const browser = await chromium.launch();
  try {
    for (const width of [320, 390, 660, 661, 900, 901, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 820 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const url = pathToFileURL(copy).href,
        errors = [];
      page.on("request", (req) => {
        if (req.url() !== url) errors.push(req.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.setDefaultTimeout(5000);
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const snap = async (name) => {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "postmark-" + name + "-" + width + ".png",
            ),
          });
      };
      const fit = async () => {
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "body, header, main, section, footer, p, h1, h2, h3, label, button, div, td, th, code, b, span",
            ),
          ]
            .filter(
              (x) =>
                !x.classList.contains("sr") &&
                x.clientWidth > 0 &&
                x.scrollWidth > x.clientWidth + 2,
            )
            .map((x) => [
              x.className,
              x.id,
              x.textContent.slice(0, 40),
              x.clientWidth,
              x.scrollWidth,
            ]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const save = async (id) => {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          at(id).press("Enter"),
        ]);
        return fs.readFileSync(await download.path(), "utf8");
      };
      const open = async (input) => {
        await at("file").setInputFiles({
          name: "orders.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(input),
        });
        await page.waitForFunction(
          () =>
            !document.getElementById("dashboard").hidden ||
            !document.getElementById("problem").hidden,
        );
      };
      assert.equal(await at("http").innerText(), "HTTP 204");
      assert.equal(await at("verdict").innerText(), "표시 누락");
      assert.equal(await save("save"), sample);
      assert.deepEqual(JSON.parse(await save("summary")), check(sample));
      await fit();
      await snap("sample");
      assert.equal(await at("event").inputValue(), "first.stalled");
      await at("swap").press("Enter");
      assert.equal(await at("route").inputValue(), "c_direct.html");
      assert.equal(await at("verdict").innerText(), "유효 표시");
      await at("flip").press("Space");
      assert.equal(await at("event").inputValue(), "first.stalled");
      assert.equal(await at("route").inputValue(), "c_direct.json");
      await at("swap").press("Enter");
      assert.equal(await at("route").inputValue(), "a_queue.json");
      await at("event").selectOption("first.merged");
      assert.match(await at("title").innerText(), /합쳐/);
      await at("event").selectOption("first.queue_503");
      assert.match(await at("title").innerText(), /오류/);
      await at("route").selectOption("b_ledger.json");
      await at("event").selectOption("first.merged");
      assert.equal(await at("verdict").innerText(), "유효 표시");
      const own = "\ufeff" + scenarios.replaceAll("\n", "\r\n");
      await open(own);
      assert.equal(await save("save"), own);
      assert.deepEqual(JSON.parse(await save("summary")), target);
      assert.equal(await at("verdict").innerText(), "유효 표시");
      await at("route").press("ArrowDown");
      assert.equal(await at("event").inputValue(), "arrival");
      assert.match(await at("title").innerText(), /본문을 준비/);
      assert.match(await at("action").innerText(), /대기열/);
      assert.match(await at("delta").innerText(), /2,700ms 일찍/);
      await at("swap").press("Space");
      assert.equal(await at("route").inputValue(), "A");
      assert.equal(await at("event").inputValue(), "arrival");
      await at("swap").press("Enter");
      await at("next").press("Space");
      assert.match(await at("title").innerText(), /수신 이후/);
      assert.match(await at("observed").innerText(), /마감과 동시/);
      await fit();
      await snap("cart");
      await at("event").press("ArrowDown");
      assert.match(await at("title").innerText(), /좁힐 수 없습니다/);
      assert.equal(await at("verdict").innerText(), "화면 미확인");
      await at("prev").press("Enter");
      assert.equal(await at("event").inputValue(), "cart");
      for (const [key, want] of [
        ["early", /저장할 때/],
        ["body", /본문 준비와 수신/],
        ["blind", /기록이 부족/],
        ["negative", /비대상/],
        ["unknown", /대상 여부/],
        ["unverified", /기록이 부족/],
        ["limit", /수신 이후/],
      ]) {
        await at("event").selectOption(key);
        assert.match(await at("title").innerText(), want);
      }
      assert.equal(await at("verdict").innerText(), "유효 표시");
      await at("details").locator("summary").press("Enter");
      await open(largest);
      await fit();
      for (const raw of [
        one + "\n",
        Buffer.from([255]),
        "x".repeat(LIMIT + 1),
      ]) {
        await open(raw);
        assert(await at("problem").isVisible());
        assert(await at("dashboard").isHidden());
        assert(await at("summary").isDisabled());
        assert(await at("save").isDisabled());
      }
      if (width === 1280) {
        await open(boundary);
        await at("event").press("End");
        assert.equal(await at("event").inputValue(), "9999");
        await fit();
      }
      await at("reset").press("Enter");
      assert.equal(await at("verdict").innerText(), "표시 누락");
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width + "px offline keyboard, diagnosis, imports and downloads passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (process.argv.includes("--python"))
  python().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
else if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
