"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const base = path.resolve(__dirname, "..");
const pageFile = path.join(base, "docs/renew-daybook.ko.html");
const copy = process.env.OW_DAYBOOK_COPY || pageFile;
const html = fs.readFileSync(pageFile, "utf8");
assert.equal(fs.readFileSync(copy, "utf8"), html);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|indexedDB|sessionStorage|sendBeacon|XMLHttpRequest)\b/i,
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { HEADER, sample, cartCSV, exercise, compare, parseCSV, evaluate } =
  runInNewContext(
    model + "\n;({HEADER,sample,cartCSV,exercise,compare,parseCSV,evaluate})",
    { TextEncoder },
  );
const plain = (x) => JSON.parse(JSON.stringify(x));
const data = sample(),
  end = "\n";
const check = (raw, cap = 100000, min = 5000) => plain(exercise(raw, cap, min));
const expected = [
  ["OW-01", "hold", "candidate"],
  ["OW-02", "candidate", "candidate"],
  ["OW-03", "candidate", "candidate"],
  ["OW-04", "hold", "candidate"],
  ["OW-05", "skip", "skip"],
  ["OW-06", "skip", "skip"],
  ["OW-07", "unavailable", "unavailable"],
  ["OW-08", "skip", "skip"],
];
const reverse = data.trimEnd().split(end).slice(1).reverse();
for (const raw of [
  data,
  "\ufeff" + data.replaceAll(end, "\r\n"),
  data.trimEnd(),
  HEADER + end + reverse.join(end),
]) {
  assert.deepEqual(check(raw), expected);
  assert.equal(parseCSV(raw).raw, raw);
}
assert.deepEqual(check(sample(true))[0], ["OW-01", "skip", "skip"]);
const candidates =
  "as_of,shop,sku,zone,total_krw\n2026-12-08,Demo,OW-02,63122,100000\n2026-12-08,Demo,OW-03,63122,98000\n";
const parsed = parseCSV(data);
assert.equal(cartCSV(parsed, evaluate(parsed, 100000, 5000)), candidates);
const line = "2000-02-29,Demo,ID-1,00123,1,1";
const one = HEADER + end + line;
const change = (from, to) => one.replace(from, to);
assert.deepEqual(check(one), [["ID-1", "hold", "hold"]]);
assert.deepEqual(check(one.replace("2000-02-29", "2000-01-01")), [
  ["ID-1", "hold", "hold"],
]);
const absent =
  one + end + line.replace("02-29", "03-01").replace("ID-1", "ID-2");
assert.equal(check(absent)[0][1], "unavailable");
const large =
  HEADER +
  end +
  Array.from({ length: 25000 }, (_, i) => line.replace("ID-1", String(i))).join(
    end,
  );
assert.equal(check(large).length, 25000);
const malformed = [
  "",
  HEADER,
  HEADER + end,
  one + end + line,
  one + end + end,
  one + end + " ",
  one + ",1",
  one.replace(end, "\r"),
  one.replace("sku", "SKU"),
  "\ufeff\ufeff" + one,
  ...[
    "",
    "1999-12-31",
    "2100-02-01",
    "2001-02-29",
    "2000-6-09",
    "2000-02-30",
    "2000-04-31",
    "2000-12-32",
    "2000-00-01",
    "2000-01-00",
    "2000-02-29Z",
    " 2000-02-29",
  ].map((x) => change("2000-02-29", x)),
  ...[
    "-id",
    "_a",
    "%X",
    "한글",
    "a".repeat(49),
    "A=B",
    "1 1",
    '""',
    "=A1",
  ].flatMap((x) => [change("Demo", x), change("ID-1", x)]),
  ...["", "0135", "000000", "1234a", "1234 ", "０１２３４"].map((x) =>
    change("00123", x),
  ),
  ...[
    "",
    "0",
    "-5",
    "1.0",
    "1000000000",
    "01",
    "1E3",
    "1 1",
    "1e0",
    "\x001",
    "1,000",
    " 1",
    "+3",
    "１２",
  ].map((x) => change(",1,1", "," + x + ",1")),
  ...["", "true", "0.0", "2", "-1", "00", "1 "].map(
    (x) => one.slice(0, -1) + x,
  ),
  one + end + line.replace("02-29", "03-08"),
  one + end + line.replace("Demo", "new"),
  one + end + line.replace("00123", "01234"),
  large + end + line,
  "A".repeat(4 * 1024 * 1024 + 1),
];
for (const [i, bad] of malformed.entries())
  assert.throws(() => parseCSV(bad), undefined, "invalid example " + i);
for (const x of [0, -1, 1.1, 1e9, NaN, true, "5000"]) {
  assert.throws(() => check(data, x, 5000));
  assert.throws(() => check(data, 100000, x));
}
const regular = 100000,
  increment = 5000;
function oracle(days, copy, cap = regular, minimum = increment) {
  const today = days[7];
  if (today == null) return "unavailable";
  let past = days.slice(0, -1);
  if (copy)
    past = past.map(
      (v, i) =>
        v ??
        past
          .slice(0, i)
          .reverse()
          .find((x) => x != null),
    );
  const gate = today + minimum;
  const assess = (fill) => {
    const amounts = past.map((v) => v ?? fill);
    const yesterday = amounts[6];
    return (
      today <= cap &&
      yesterday > cap &&
      amounts.sort((a, b) => a - b)[2] >= gate
    );
  };
  if (assess(0)) return "candidate";
  if (assess(Infinity)) return "hold";
  return "skip";
}
const bins = [null, undefined, 99999, 104999, 105000];
let checks = 0;
for (let k = 0; k < bins.length ** 7; k++) {
  let code = k;
  const days = Array.from({ length: 7 }, () => {
    const x = bins[code % bins.length];
    code = Math.floor(code / bins.length);
    return x;
  });
  days.push(100000);
  const row = compare({ sku: "ID", days }, regular, increment);
  assert.equal(row.strict.code, oracle(days, false));
  assert.equal(row.filled.code, oracle(days, true));
  if (row.risk) assert.equal(row.strict.code, "hold");
  checks += 2;
}
console.log(
  checks +
    " weekly decisions, " +
    malformed.length +
    " rejected CSV cases and 25,000-item boundary verified",
);

async function python() {
  let state = 299;
  const pick = (n) =>
    (state = (Math.imul(state, 1664525) + 1013904223) >>> 0) % n;
  const cases = [];
  const count = 3600;
  for (let i = 0; i < count; i++) {
    const cap = pick(999999) + 1,
      min = pick(25000) + 1;
    const records = [];
    for (const sku of ["Z-1", "1-a", "A-1", "a_2"]) {
      const now = pick(cap) + 1;
      for (let j = 0; j < 8; j++) {
        const x = pick(9);
        if (x === 0 && (sku !== "Z-1" || j !== 7)) continue;
        const value =
          j === 7
            ? now
            : [
                now,
                cap,
                cap + 1,
                now + min,
                now + min + 1,
                now + min - 1,
                1,
                999999999,
              ][pick(8)];
        records.push(
          [
            "2026-01-0" + (j + 1),
            "A0",
            sku,
            "04524",
            value,
            x === 1 ? 0 : 1,
          ].join(","),
        );
      }
    }
    const csv =
      (i % 2 ? "\ufeff" : "") +
      [HEADER, ...records.reverse()].join(i % 3 ? "\r\n" : "\n");
    cases.push(JSON.stringify([csv, cap, min, check(csv, cap, min)]));
  }
  const oraclePython = [
    "import json,sys",
    "from tools.offerwatch_renew_daybook import exercise",
    "n=0",
    "for line in sys.stdin:",
    "    raw,cap,minimum,expected=json.loads(line)",
    "    value=exercise(raw.encode(),cap,minimum)",
    "    assert value==expected, (raw,cap,minimum,value,expected)",
    "    n += len(value)",
    "print(n)",
  ].join(end);
  const proc = require("node:child_process").spawn(
    "python3",
    ["-E", "-B", "-S", "-c", oraclePython],
    {
      cwd: base,
      stdio: ["pipe", "pipe", "inherit"],
      timeout: 90000,
    },
  );
  const complete = require("node:events").once(proc, "close");
  let answer = "";
  proc.stdout.setEncoding("utf8");
  proc.stdout.on("data", (piece) => (answer += piece));
  proc.stdin.end(cases.join(end));
  const [code] = await complete;
  assert.equal(code, 0);
  assert.equal(Number(answer), count * 4);
  console.log(count * 4 + " seeded SKU comparisons matched the Python oracle");
}

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 665, 666, 940, 941, 1130, 1131, 1280]) {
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
      const stat = (k) => page.locator('[data-filter="' + k + '"]');
      const skus = () =>
        page
          .locator("#list button")
          .evaluateAll((nodes) => nodes.map((b) => b.dataset.sku));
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
              "daybook-" + name + "-" + width + ".png",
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
      assert.equal(await at("candidate").innerText(), "2");
      assert.equal(await at("hold").innerText(), "2");
      assert.equal(await at("risk").innerText(), "2");
      assert.deepEqual(
        await skus(),
        expected.map((x) => x[0]),
      );
      await verify();
      await snap("start");
      await stat("risk").press("Space");
      assert.deepEqual(await skus(), ["OW-01", "OW-04"]);
      assert.equal(await save("download"), candidates);
      await at("reveal").press("Enter");
      assert.equal(await at("risk").innerText(), "1");
      assert.match(await at("reason").innerText(), /99,000/);
      assert.equal(await save("save"), sample(true));
      await snap("observed");
      await verify();
      await at("reveal").click();
      await at("query").fill("ow-04");
      assert.deepEqual(await skus(), ["OW-04"]);
      await page.locator("#list button").first().press("Enter");
      assert.equal(await at("selected").innerText(), "OW-04");
      assert.equal(await page.locator("#ledger .estimate").count(), 2);
      if (width <= 940) {
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "choice",
        );
        await at("back").press("Enter");
        assert.equal(
          await page.evaluate(() => document.activeElement.dataset.sku),
          "OW-04",
        );
      }
      await at("query").fill("no item");
      assert.equal(await at("choice").isVisible(), false);
      await at("query").fill("");
      await at("cap").fill("99999");
      assert.equal(await at("candidate").innerText(), "1");
      await at("minimum").fill("999999999");
      assert.equal(await at("candidate").innerText(), "0");
      assert.equal(await at("download").isDisabled(), true);
      await at("cap").fill("00");
      assert.equal(await at("dashboard").isVisible(), false);
      assert.equal(await at("problem").isVisible(), true);
      await at("reset").click();
      assert.equal(await save("save"), data);
      for (const bad of [one + end + line, Buffer.from([255]), ""]) {
        await load(bad);
        assert.equal(await at("problem").isVisible(), true);
        assert.equal(await at("save").isDisabled(), true);
        assert.equal(await at("dashboard").isVisible(), false);
      }
      const own = "\ufeff" + data.replaceAll("\n", "\r\n");
      await load(own);
      assert.equal(await at("reveal").isVisible(), false);
      assert.equal(await save("save"), own);
      assert.equal(await save("download"), candidates);
      const lots = Array.from({ length: 19 }, (_, i) =>
        [
          "2026-12-01",
          "W".repeat(48),
          String(i).padStart(48, "A"),
          "00001",
          999999999,
          1,
        ].join(","),
      );
      await load([HEADER, ...lots].join("\n"));
      assert.equal(await at("all").innerText(), "19");
      await at("cap").fill("999999999");
      await at("minimum").fill("999999999");
      await verify();
      await at("next").press("Enter");
      assert.equal(await at("matches").innerText(), "9–16 / 19개");
      await at("next").click();
      assert.equal((await skus()).length, 3);
      await at("prev").click();
      assert.equal((await skus()).length, 8);
      await at("reset").click();
      assert.deepEqual(
        await skus(),
        expected.map((x) => x[0]),
      );
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px keyboard, criteria, filters, copied-price risk, download, validation and page controls passed",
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
