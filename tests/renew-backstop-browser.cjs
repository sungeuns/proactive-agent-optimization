"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const base = path.resolve(__dirname, "..");
const original = path.join(base, "docs/renew-backstop.ko.html");
const copy = process.env.OW_BACKSTOP_COPY || original;
const html = fs.readFileSync(original, "utf8");
const marker =
  /(<script id="sample" type="text\/plain">)([\s\S]*?)(<\/script>)/;
const sample = html.match(marker)[2];
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { HEADER, LIMIT, compare, defaults, paired, parseCSV } = runInNewContext(
  model + "\n;({ HEADER, LIMIT, compare, defaults,paired,parseCSV })",
  { TextEncoder },
);
const plain = (object) => JSON.parse(JSON.stringify(object));
const check = (raw, names = defaults) => plain(compare(raw, ...names));
const dataFile =
  process.env.OW_BACKSTOP_SAMPLE ||
  path.join(base, "examples/renew-backstop/observations.csv");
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

const summary = check(sample);
const asJSON = defaults.map((k) => k.replace(".html", ".json"));
assert.equal(summary.expected, check(sample, asJSON).expected);
assert(summary.expected > 0 && summary.negative > 0);
if (!process.env.OW_BACKSTOP_SAMPLE) {
  const result = JSON.parse(
    fs.readFileSync(
      path.join(base, "results/measured/catch-renew-backstop.json"),
      "utf8",
    ),
  );
  assert.deepEqual(result.comparison, {
    html: summary,
    json: check(sample, asJSON),
  });
  assert.equal(
    require("node:crypto").createHash("sha256").update(sample).digest("hex"),
    result.csvSha256,
  );
  assert.equal(parseCSV(sample).length, result.diagnosis.rows);
  assert.equal(summary.expected + summary.negative, result.cases.length);
}
for (const [a, b] of [
  ...["a_late_plain", "b_late", "c_early_plain", "d_early", "e_joined"].map(
    (k) => [k + ".html", k + ".json"],
  ),
  ...["html", "json"].flatMap((ext) => [
    ["a_late_plain." + ext, "b_late." + ext],
    ["c_early_plain." + ext, "d_early." + ext],
  ]),
]) {
  const q = paired(parseCSV(sample), a, b);
  const { pair } = check(sample, [
    a,
    b,
    defaults.find((n) => n !== a && n !== b),
  ]);
  assert.deepEqual(plain(q), {
    both: pair.both,
    a: pair.early_only,
    b: pair.late_only,
    miss: pair.neither,
    unknown: pair.unknown,
  });
}
const fmt = (rows) =>
  [HEADER, ...rows.map((r) => r.join(","))].join("\n") + "\n";
const names = ["A", "B", "C"];
const row = (name, type, id = "case", expected = 1) => [
  id,
  name,
  expected,
  1000,
  5000,
  1200,
  1400,
  204,
  ...{
    ok: [1450, 1600, 2600, 2900, "shown"],
    fast: [1450, 1500, 2600, 4999, "shown"],
    short: [1450, 1600, 2599, 4900, "shown"],
    late: [1450, 1600, 2900, 5000, "shown"],
    quiet: [null, null, null, null, "quiet"],
    blind: [null, null, null, null, "unknown"],
    unverified: [null, 1600, 2700, 2800, "shown"],
  }[type],
];
const scene = (id, kinds, expected = 1) =>
  kinds.map((k, i) => row(names[i], k, id, expected));
const own = fmt([
  ...scene("shared", ["ok", "ok", "fast"]),
  ...scene("primary", ["ok", "quiet", "late"]),
  ...scene("backup", ["quiet", "ok", "ok"]),
  ...scene("fail", ["late", "quiet", "short"]),
  ...scene("extra", ["quiet", "short", "ok"]),
  ...scene("blind", ["unverified", "ok", "ok"]),
  ...scene("partial", ["quiet", "short"]),
  ...scene("neg", ["ok", "blind", "quiet"], 0),
  ...scene("na", ["fast", "ok", "fast"], ""),
  row("D", "fast", "ignored"),
]);
const target = check(own, names);
assert.deepEqual(target.pair, {
  both: 1,
  early_only: 1,
  late_only: 1,
  neither: 3,
  unknown: 1,
});
assert.deepEqual(target.triple, {
  comparable: 5,
  unknown: 2,
  early: 2,
  late: 2,
  either: 3,
  joined: 3,
  gained: 2,
  lost: 1,
  joined_only: 1,
  either_only: 1,
});
assert.equal(target.routes.A.wrong, 1);
assert.equal(target.routes.B.negative_unknown, 1);
assert.equal(target.timing.median_saved_ms, 100);
const owned = "\ufeff" + own.replaceAll("\n", "\r\n");
assert.deepEqual(check(owned, names), target);
const tests = [
  [sample, defaults],
  [sample, asJSON],
  [own, names],
  [owned, names],
  [own, ["B", "A", "D"]],
];
const outcomes = {
  ok: true,
  fast: true,
  short: false,
  late: false,
  quiet: false,
  blind: null,
  unverified: null,
};
const kinds = Object.keys(outcomes);
for (const a of kinds)
  for (const b of kinds)
    for (const c of kinds)
      for (const expected of ["", 0, 1]) {
        const raw = fmt(scene("n", [a, b, c], expected)),
          report = check(raw, names);
        const [x, y, z] = [a, b, c].map((k) => outcomes[k]);
        const all = expected === 1 && ![x, y, z].includes(null);
        assert.equal(report.triple.comparable, +all);
        assert.equal(report.triple.joined_only, +(all && z && !x && !y));
        assert.equal(report.triple.either_only, +(all && !z && (x || y)));
        assert.equal(
          report.pair.unknown,
          +(expected === 1 && (x === null || y === null)),
        );
        assert.equal(
          report.routes.C.wrong,
          +(expected === 0 && !["blind", "quiet"].includes(c)),
        );
        tests.push([raw, names]);
      }
const boundary = fmt(
  Array.from({ length: 10000 }, (_, i) => row(names[i % 3], "quiet", i)),
);
assert.equal(check(boundary, names).expected, 10000);
const largest = fmt(
  names.map((n, i) => row(n.repeat(48), "ok", "L".repeat(48))),
);
const invalid = [
  own + "\n",
  own + own,
  own.replace("A,1", "A,2"),
  own.replace(",A,", ",<svg>,"),
  own.replace(",A,", ",_bad,"),
  own.replace(",A,", ",a".padEnd(50, "z") + ","),
  own.replace(",A,", ",B,"),
  own.replace("1000,5000", "5000,5000"),
  own.replace("1200,1400", "1500,1400"),
  own.replace(",204,", ",600,"),
  own.replace("B,1", "B,0"),
  own.replace("shown", "quiet"),
  own.replace("quiet", "shown"),
  own.replace("\n", "\r\n"),
  own.replace("D,1", "D,8"),
  own.replace("1600", "1e3"),
  own.replace("1600", "0"),
  own.replace("1600", "001600"),
  own.replace("1600", "1234567890123456"),
  "\ufeff\ufeff" + own,
  "",
  HEADER + "\n",
  boundary + row("A", "ok", "more").join(","),
  "a".repeat(LIMIT + 1),
];
for (const raw of invalid) {
  assert.throws(() => check(raw, names));
  if (raw.length < 4096) tests.push([raw, names]);
}
for (const bad of [
  ["A", "A", "B"],
  ["A", "B", "Z"],
]) {
  assert.throws(() => check(own, bad));
  tests.push([own, bad]);
}
for (let i = 0; i < 180; i++) {
  const choices = ["toString", "1", "constructor"];
  const rows = [];
  for (let j = 0; j < 8; j++)
    for (let k = 0; k < 3; k++) {
      if (j > 0 && (19 * i + 11 * j + k) % 7 === 0) continue;
      const r = row(
        choices[k],
        kinds[(37 * i + 13 * j + 29 * k) % 7],
        j,
        [0, 1, "", 1, 1][(i + j) % 5],
      );
      rows.push(r);
    }
  tests.push([fmt(rows), choices]);
}
console.log(
  3 * kinds.length ** 3 +
    " matched cases, " +
    invalid.length +
    " invalid files, 10,000-row boundary passed",
);
async function python() {
  const input = tests
    .map(([csv, keys]) => {
      let report = null;
      try {
        report = check(csv, keys);
      } catch {}
      return JSON.stringify([csv, keys, report]);
    })
    .join("\n");
  const src = [
    "import json,sys",
    "from tools.offerwatch_renew_backstop import compare",
    "for i,line in enumerate(sys.stdin,1):",
    "    text,keys,want=json.loads(line)",
    "    try: got=compare(text.encode(),*keys)",
    "    except ValueError: got=None",
    "    assert want==got,(i,want,got)",
    "print(i)",
  ].join("\n");
  const run = require("node:child_process").spawn(
    "python3",
    ["-E", "-B", "-S", "-c", src],
    { cwd: base, timeout: 60000, stdio: ["pipe", "pipe", "inherit"] },
  );
  const done = require("node:events").once(run, "close");
  let output = "";
  run.stdout.setEncoding("utf8");
  run.stdout.on("data", (s) => (output += s));
  run.stdin.end(input);
  const [exit] = await done;
  assert.equal(exit, 0);
  assert.equal(+output, tests.length);
  console.log(tests.length + " comparisons matched Python");
}
async function browserCheck() {
  const chromium = require("playwright").chromium;
  const browser = await chromium.launch();
  try {
    for (const width of [320, 390, 600, 601, 820, 821, 1280]) {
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
              "backstop-" + name + "-" + width + ".png",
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
            !document.getElementById("config").hidden ||
            !document.getElementById("problem").hidden,
        );
        if (await at("start").isVisible()) {
          assert(await at("summary").isDisabled());
          assert(await at("dashboard").isHidden());
          await at("start").press("Enter");
        }
      };

      assert.equal(await at("early").inputValue(), defaults[0]);
      assert.equal(await save("save"), sample);
      assert.deepEqual(JSON.parse(await save("summary")), summary);
      const item = await at("event").inputValue();
      assert.equal(item, "first.early_503");
      await fit();
      await snap("sample");
      await at("flip").press("Enter");
      assert.equal(await at("event").inputValue(), item);
      assert.deepEqual(
        JSON.parse(await save("summary")),
        check(sample, asJSON),
      );
      await at("flip").press("Space");
      await at("early").selectOption("b_late.json");
      assert.equal(await at("late").inputValue(), "d_early.json");
      assert.equal(await at("joined").inputValue(), "e_joined.json");
      await at("ab").locator("summary").press("Enter");
      assert.equal(await at("proof").locator(".line").count(), 4);
      assert.equal(await at("formats").locator(".line").count(), 5);
      await fit();
      await snap("paired");
      await open(sample);
      assert.equal(await at("early").inputValue(), defaults[0]);
      assert.deepEqual(JSON.parse(await save("summary")), summary);
      await open(owned);
      assert(await at("ab").isHidden());
      await fit();
      await snap("own");
      assert.equal(await save("save"), owned);
      assert.deepEqual(JSON.parse(await save("summary")), target);
      assert.equal(await at("event").inputValue(), "backup");
      assert.match(await at("headline").innerText(), /1건 증가/);
      await at("pairs").locator("button").nth(3).press("Enter");
      assert.equal(await at("filter").inputValue(), "neither");
      assert.equal(await at("event").inputValue(), "fail");
      await at("next").press("Space");
      assert.equal(await at("event").inputValue(), "extra");
      assert.match(await at("insight").innerText(), /기기에서만/);
      await at("prev").press("Enter");
      await at("filter").selectOption("negative");
      assert.match(await at("cards").innerText(), /잘못된 표시/);
      await at("early").selectOption("B");
      assert.equal(await at("late").inputValue(), "A");
      assert.deepEqual(
        JSON.parse(await save("summary")),
        check(own, ["B", "A", "C"]),
      );
      await at("guide").locator("summary").press("Enter");
      await open(largest);
      await fit();
      for (const raw of [
        fmt([row("A", "quiet"), row("B", "ok")]),
        own + "\n",
        Buffer.from([255]),
        "a".repeat(LIMIT + 1),
      ]) {
        await open(raw);
        assert(await at("problem").isVisible());
        assert(await at("dashboard").isHidden());
        assert(await at("save").isDisabled());
        assert(await at("summary").isDisabled());
      }
      if (width === 1280) {
        await open(boundary);
        await at("event").press("End");
        assert.equal(await at("event").inputValue(), "9999");
        await fit();
      }
      await at("reset").press("Enter");
      assert.equal(await at("early").inputValue(), defaults[0]);
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width + "px offline selection, comparison, upload and export passed",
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
