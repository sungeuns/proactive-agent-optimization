"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const base = path.resolve(__dirname, "..");
const pageFile = path.join(base, "docs/renew-intraday.ko.html");
const copy = process.env.OW_INTRADAY_COPY || pageFile;
const html = fs.readFileSync(pageFile, "utf8");
assert.equal(fs.readFileSync(copy, "utf8"), html);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|indexedDB|sessionStorage|sendBeacon|XMLHttpRequest)\b/i,
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const { HEADER, choices, sample, sharedCSV, parseCSV, exercise, compare } =
  runInNewContext(
    model + "\n;({HEADER,choices,sample,sharedCSV,parseCSV,exercise,compare})",
    { TextEncoder },
  );
const data = sample();
const plain = (x) => JSON.parse(JSON.stringify(x));
const check = (raw, reg = 1200, min = 1200, cap = 100000) =>
  plain(exercise(raw, reg, min, cap));
const fmt = (rows) =>
  [HEADER, ...rows.map((r) => r.join(","))].join("\n") + "\n";
const first = {
  current: true,
  touch: true,
  full: false,
  compact: false,
  kept: [
    [0, 1200, 118000, 1],
    [1200, 2400, 100000, 1],
  ],
};
for (const raw of [
  data,
  data.trimEnd(),
  "\ufeff" + data.replaceAll("\n", "\r\n"),
]) {
  assert.deepEqual(check(raw), first);
  assert.equal(parseCSV(raw).raw, raw);
  assert.equal(parseCSV(raw).rows.length, 8);
}
const full = check(data, ...choices.long);
assert.deepEqual(full, {
  ...first,
  full: true,
  compact: true,
  kept: [
    [0, 1200, 118000, 1],
    [5400, 6400, 108000, 1],
  ],
});
assert.deepEqual(check(data, ...choices.late), {
  ...first,
  touch: false,
  kept: full.kept,
});
assert.equal(check(sample("gap"), ...choices.gap).full, false);
assert.equal(check(data, 5400, 1000).full, true);
assert.equal(check(data, 5401, 1000).full, false);
assert.equal(check(data, 5399, 1000, 108000).full, false);
assert.equal(check(data, 5400, 1000, 107999).full, true);
assert.equal(check(data, 6400, 1).touch, false);
assert.equal(check(data, 6399, 1).touch, true);
assert.equal(check(data, 1200, 1000, 99999).current, false);
const big = fmt([[0, 86400000, 999999999, 1]]);
assert.equal(check(big, 0, 86400000, 999999998).compact, true);
assert.equal(check(big, 1, 86400000, 999999998).full, false);
const one = fmt([[0, 1, 1, 0]]);
const tenThousand = fmt(
  Array.from({ length: 10000 }, (_, i) => [i, i + 1, 200000 - i, 1]),
);
assert.equal(check(tenThousand, 0, 1).kept.length, 10000);
const malformed = [
  "",
  HEADER,
  HEADER + "\n",
  data + data,
  data + "\n",
  one.trimEnd() + ",0",
  one.replace("total_krw", "Total_KRW"),
  one.replace("\n", "\r"),
  one.replace("\n", " \n"),
  "\ufeff\ufeff" + data,
  fmt([[0, 0, 1, 1]]),
  fmt([[1, 1, 100, 1]]),
  fmt([[3, 2, 1, 1]]),
  fmt([
    [3, 4, 1, 1],
    [0, 1, 1, 1],
  ]),
  fmt([
    [0, 2, 1, 1],
    [1, 3, 2, 0],
  ]),
  "1".repeat(1048577),
  tenThousand + "10000,10001,1,1\n",
  "가".repeat(350000),
  ...[0, 1, 2, 3].flatMap((i) =>
    [
      "",
      " 1",
      "1 ",
      "01",
      "-1",
      "1e2",
      "1.0",
      "+1",
      "=1",
      "１",
      "1\n",
      "1\r1",
      "1\u2028",
      "1\u0000",
      "1\u000b",
      "0xff",
      "1000000000",
    ].map((x) => {
      const r = [0, 1, 1, 1];
      r[i] = x;
      return fmt([r]);
    }),
  ),
  fmt([[0, 86400001, 1, 1]]),
  fmt([[0, 10, 0, 1]]),
  fmt([[0, 10, 1, 2]]),
];
for (const raw of malformed)
  assert.throws(() => check(raw), undefined, JSON.stringify(raw.slice(0, 70)));
for (const args of [
  [true, 1, 1],
  [0, 0, 1],
  [0, 86400001, 1],
  [0, 1, 0],
  [1, 1, 1000000000],
  [-1, 1, 1],
  [86400001, 1, 1],
  [0, "21", 1],
  [0, 1.2, 10],
])
  assert.throws(() => check(one, ...args));
let count = 0;
for (let code = 1; code < 5 ** 5; code++) {
  const states = Array.from(
    { length: 5 },
    (_, i) => Math.floor(code / 5 ** i) % 5,
  );
  const prices = [0, 120000, 100000, 110000, 120000];
  const raw = fmt(
    states.flatMap((s, i) =>
      s === 0 ? [] : [[i, i + 1, prices[s], s === 1 ? 0 : 1]],
    ),
  );
  const rows = parseCSV(raw).rows;
  for (const min of [1, 2, 4]) {
    const possible = rows.filter(([a, b, p, v]) => v && b - a >= min);
    const retained = possible.filter(
      ([a, b, p], i) => !possible.slice(i + 1).some((x) => x[2] >= p),
    );
    for (const cap of [100000, 110000]) {
      for (let reg = 0; reg <= 5; reg++) {
        const seen = states.slice(reg);
        const qualifying = (s) => s > 1 && prices[s] > cap;
        const want = seen.some(
          (s, i) =>
            qualifying(s) &&
            i + min <= seen.length &&
            seen.slice(i, i + min).every((v) => v === s),
        );
        const r = compare(rows, reg, min, cap);
        assert.equal(r.full, want);
        assert.equal(r.compact, want);
        assert.equal(r.touch, seen.some(qualifying));
        if (reg === 0 && cap === 100000) assert.deepEqual(r.kept, retained);
        count++;
      }
    }
  }
}
console.log(
  count +
    " independent interval comparisons, " +
    malformed.length +
    " malformed CSVs, 10,000-row boundary passed",
);

async function python() {
  let state = 7300;
  const pick = (n) =>
    (state = (Math.imul(state, 1664525) + 1013904223) >>> 0) % n;
  const cases = [];
  for (let i = 0; i < 6000; i++) {
    let a = pick(30);
    const rows = [];
    const size = 1 + pick(20);
    for (let j = 0; j < size; j++) {
      a += pick(4) === 0 ? pick(5) : 0;
      let b = a + pick(5000) + 1;
      rows.push([
        a,
        b,
        [99999, 100000, 100001, 100001, 110000, 999999999][pick(6)],
        pick(5) === 0 ? 0 : 1,
      ]);
      a = b;
    }
    const min = pick(6000) + 1,
      reg = pick(a + 2),
      cap = [99999, 100000, 100001, 109999, 999999999][pick(5)];
    const raw =
      (i % 3 === 0 ? "\ufeff" : "") +
      fmt(rows).replaceAll("\n", i % 2 ? "\r\n" : "\n");
    cases.push(JSON.stringify([raw, reg, min, cap, check(raw, reg, min, cap)]));
  }
  for (const raw of malformed.filter((x) => x.length < 2048))
    cases.push(JSON.stringify([raw, 1, 1, 1, null]));
  const script = [
    "import sys,json",
    "from tools.offerwatch_renew_intraday import exercise",
    "for i,line in enumerate(sys.stdin,1):",
    "  raw,reg,minimum,cap,expected=json.loads(line)",
    "  try: observed=exercise(raw.encode(),reg,minimum,cap)",
    "  except ValueError: observed=None",
    "  assert observed==expected, (i,observed,expected,raw)",
    "print(i)",
  ].join("\n");
  const proc = require("node:child_process").spawn(
    "python3",
    ["-E", "-B", "-S", "-c", script],
    { cwd: base, stdio: ["pipe", "pipe", "inherit"], timeout: 90000 },
  );
  const done = require("node:events").once(proc, "close");
  let answer = "";
  proc.stdout.setEncoding("utf8");
  proc.stdout.on("data", (s) => (answer += s));
  proc.stdin.end(cases.join("\n"));
  const [exit] = await done;
  assert.equal(exit, 0);
  assert.equal(Number(answer), cases.length);
  console.log(cases.length + " interval sets matched the Python oracle");
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 355, 390, 610, 611, 790, 791, 970, 971, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 820 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const url = pathToFileURL(copy).href;
      const errors = [];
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
      const verify = async () => {
        const overflow = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "body, header, main, footer, section, button, h1, h2, h3, p, div, td, th, label, b, span, input[inputmode]",
            ),
          ]
            .filter(
              (x) =>
                !x.classList.contains("sr") &&
                x.clientWidth > 0 &&
                x.scrollWidth > x.clientWidth + 2,
            )
            .map((x) => [
              x.tagName,
              x.className,
              x.id,
              x.textContent.trim().slice(0, 50),
              x.scrollWidth,
              x.clientWidth,
            ]),
        );
        assert.deepEqual(
          overflow,
          [],
          "width " + width + " " + JSON.stringify(overflow),
        );
      };
      const snap = async (name) => {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "intraday-" + name + "-" + width + ".png",
            ),
          });
      };
      const save = async (id) => {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          at(id).click(),
        ]);
        return fs.readFileSync(await download.path(), "utf8");
      };
      const load = async (input) => {
        await at("file").setInputFiles({
          name: "demo.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(input),
        });
        await page.waitForFunction(
          () =>
            !document.getElementById("dashboard").hidden ||
            !document.getElementById("problem").hidden,
        );
      };

      const scene = (name) => page.locator('[data-scene="' + name + '"]');
      assert.equal(await at("touch").innerText(), "과잉 후보");
      assert.equal(await at("full").innerText(), "제외");
      assert.match(await at("reason").innerText(), /200ms 부족/);
      assert.equal(await page.locator("#rows tr").count(), 8);
      assert.equal(await save("save"), data);
      assert.equal(await save("summary"), sharedCSV(first.kept, 1200));
      await snap("start");
      await verify();
      await scene("long").press("Space");
      assert.equal(await at("full").innerText(), "후보");
      assert.equal(await at("compact").innerText(), "후보");
      assert.equal(await save("summary"), sharedCSV(full.kept, 1000));
      await snap("match");
      await verify();
      await at("reg").fill("5400");
      await at("registrationRange").press("ArrowRight");
      assert.equal(await at("reg").inputValue(), "5401");
      assert.equal(await at("full").innerText(), "제외");
      assert.equal(await save("summary"), sharedCSV(full.kept, 1000));
      await at("reg").fill("5400");
      await at("cap").fill("108000");
      assert.equal(await at("full").innerText(), "제외");
      await at("cap").fill("99999");
      assert.equal(await at("current").innerText(), "제외");
      await scene("late").press("Enter");
      assert.equal(await at("touch").innerText(), "제외");
      await scene("gap").press("Enter");
      assert.equal(await at("compact").innerText(), "제외");
      assert.match(await at("reason").innerText(), /품절/);
      await at("minimum").fill("86400000");
      assert.equal(await at("summary").isDisabled(), true);
      await at("cap").fill("999999999");
      await at("reg").fill("86400000");
      await at("details").locator("summary").press("Enter");
      await verify();
      for (const [id, input] of [
        ["minimum", "0"],
        ["reg", "01"],
        ["cap", ""],
      ]) {
        await at("reset").click();
        await at(id).fill(input);
        assert.equal(await at("problem").isVisible(), true);
        assert.equal(await at("dashboard").isVisible(), false);
      }
      await at("reset").click();
      for (const bad of [one + "\n", Buffer.from([255]), "a".repeat(1048577)]) {
        await load(bad);
        assert.equal(await at("problem").isVisible(), true);
        assert.equal(await at("save").isDisabled(), true);
        assert.equal(await at("dashboard").isVisible(), false);
      }
      const own = "\ufeff" + data.replaceAll("\n", "\r\n");
      await load(own);
      assert.equal(await save("save"), own);
      await load(
        fmt(
          Array.from({ length: 20 }, (_, i) => [
            80000000 + 3000 * i,
            80002500 + 3000 * i,
            i === 19 ? 999999999 : 100000,
            1,
          ]),
        ),
      );
      await at("next").press("Space");
      assert.equal(await at("pages").innerText(), "9–16 / 20개");
      await at("locate").press("Enter");
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "highlight",
      );
      assert.equal(await at("pages").innerText(), "17–20 / 20개");
      await verify();
      await at("prev").press("Enter");
      assert.equal(await at("pages").innerText(), "9–16 / 20개");
      if (width === 1280) {
        await load(tenThousand);
        await at("minimum").fill("1");
        assert.match(await at("reduction").innerText(), /10,000개 → 10,000개/);
      }
      await at("reset").press("Enter");
      assert.equal(await at("touch").innerText(), "과잉 후보");
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px keyboard, timeline, registration, duration, compression, download and paging passed",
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
