"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm"),
  cp = require("node:child_process");
const root = path.resolve(__dirname, ".."),
  read = (file) => fs.readFileSync(path.join(root, file), "utf8");
const html = read("docs/renew-firstlook.ko.html");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|fetch|WebSocket|XMLHttpRequest|sendBeacon|innerHTML|indexedDB)\b/,
);
const context = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  context,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
function data(key) {
  const script = html.match(
    new RegExp('<script [^>]*id="' + key + '"[^>]*>([\\s\\S]*?)</script>'),
  );
  return JSON.parse(script[1]);
}
const header = "window_ms,check_ms,signal_ms\n",
  csv = (rows) => header + rows.map((r) => r.join(",")).join("\n") + "\n";
const fixture = data("practice");
const score = (source, lag, reserve) =>
  JSON.parse(JSON.stringify(context.firstLook(source, lag, reserve)));
function check(source, lag, reserve) {
  const js = score(source, lag, reserve);
  // Use an ordinary input descriptor for environments where Node pipes are unavailable.
  const folder = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "firstlook-cli-"),
  );
  const file = path.join(folder, "input.csv");
  fs.writeFileSync(file, source, { flag: "wx" });
  const fd = fs.openSync(file, "r");
  let py;
  try {
    py = JSON.parse(
      cp.execFileSync(
        "python3",
        [
          "-B",
          "-I",
          "tools/offerwatch_renew_firstlook.py",
          String(lag),
          String(reserve),
        ],
        {
          cwd: root,
          stdio: [fd, "pipe", "pipe"],
          encoding: "utf8",
          timeout: 4000,
        },
      ),
    );
  } finally {
    fs.closeSync(fd);
    fs.unlinkSync(file);
    fs.rmdirSync(folder);
  }
  assert.deepEqual(js, py);
  assert.equal(js.rows, js.combined + js.missed);
  assert.equal(js.combined, js.check + js.rescued);
  assert.equal(js.signal + js.lost, js.combined);
  assert.equal(js.faster + js.slower + js.same + js.lost, js.check);
  return js;
}
const totals = check(fixture, 200, 0);
assert.deepEqual(totals, {
  rows: 12,
  check: 7,
  signal: 8,
  combined: 10,
  rescued: 3,
  faster: 3,
  same: 1,
  slower: 1,
  lost: 2,
  missed: 2,
});
assert.deepEqual(totals, score(fixture.trimEnd(), 200, 0));
assert.deepEqual(totals, score(fixture.replaceAll("\n", "\r\n"), 200, 0));
const archive = {};
for (const [key, suffix, lag] of [
  ["demand", "-demand", 0],
  ["weekly", "", 60000],
]) {
  const source = data(key);
  assert.deepEqual(
    source,
    JSON.parse(read("results/catch-renew-firstlook" + suffix + ".json"))
      .calculator,
  );
  assert.ok(source.length > 0 && source.length <= 10000);
  const raw = csv(source);
  archive[key] = [raw, lag, check(raw, lag, 0)];
  for (const reserve of [3600000, 86400000]) check(raw, lag, reserve);
}
const cap = 31536000000;
for (const bad of [
  null,
  "",
  0,
  undefined,
  header,
  fixture + "\n",
  "\uFEFF" + fixture,
  fixture.replaceAll("\n", "\r"),
  header + "10,0,-\n\n1,0,0",
  header + "1,-,0\n".repeat(10001),
  header + "1,0,0,".repeat(100000),
])
  assert.throws(() => score(bad, 200, 0));
for (const bad of [
  "",
  "-1",
  "+1",
  "-0",
  "=0",
  "00",
  "12e3",
  "1.0",
  "０",
  '"5"',
  " 1",
  "1 ",
  String(cap + 1),
  "\t",
  "\x00",
  "~",
  "0\r",
  "0\u2028",
  "0\u2029",
  "<img src=x>",
]) {
  for (let i = 0; i < 3; i++) {
    const fields = [1, 0, 0];
    fields[i] = bad;
    assert.throws(
      () => score(header + fields.join(","), 0, 0),
      JSON.stringify(fields),
    );
  }
}
for (const value of [
  null,
  undefined,
  NaN,
  Infinity,
  true,
  "0",
  -1,
  1.1,
  cap + 1,
]) {
  assert.throws(() => score(fixture, value, 0));
  assert.throws(() => score(fixture, 0, value));
}
for (const invalid of ["0,0,-", "-,-,0", "1,0", "1,0,0,0"])
  assert.throws(() => score(header + invalid, 0, 0));
const edges = [];
for (const window of [1, 2, 3, 5, 10, cap]) {
  const points = ["-", 0, 1, window - 1, window, Math.min(window + 1, cap)];
  for (const a of points) for (const b of points) edges.push([window, a, b]);
}
for (const [lag, reserve] of [
  [0, 0],
  [0, 1],
  [1, 1],
  [2, 2],
  [cap, cap],
  [1, cap - 1],
])
  check(csv(edges), lag, reserve);
assert.equal(check(csv([[5, 2, 0]]), 1, 2).check, 1);
assert.equal(check(csv([[5, 2, 0]]), 3, 0).check, 0);
assert.equal(
  check(
    (header + (cap + "," + cap + "," + cap + "\n").repeat(10000)).replaceAll(
      "\n",
      "\r\n",
    ),
    0,
    0,
  ).missed,
  10000,
);
console.log(
  "FirstLook verified shared Python/JS results, 216 boundary cases and 10,000 rows.",
  Object.entries(archive).map(([k, v]) => [k, v[2]]),
);
if (process.argv.includes("--data-only")) process.exit(0);
async function browserTest() {
  const browser = await require("playwright").chromium.launch({
    args: ["--disable-gpu"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const failures = [];
    page.on("pageerror", (e) => failures.push(e.message));
    page.on("request", (r) => failures.push(r.url()));
    page.setDefaultTimeout(4500);
    await page.setContent(html);
    const el = (id) => page.locator("#" + id),
      text = (id) => el(id).textContent(),
      click = (id) => el(id).click();
    const fill = (id, value) => el(id).fill(String(value));
    const values = async (raw) => {
      for (const key of ["check", "signal", "combined"])
        assert.equal(
          await text(key + "Count"),
          raw[key].toLocaleString("ko-KR") + "건",
        );
      assert.equal(
        await text("rescue"),
        (raw.rescued ? "+" : "") + raw.rescued.toLocaleString("ko-KR") + "건",
      );
      assert.equal(await el("board").isVisible(), true);
      assert.equal(await el("error").isVisible(), false);
    };
    const blocked = async () => {
      assert.equal(await el("board").isVisible(), false);
      assert.equal(await el("breakdown").isVisible(), false);
      assert.equal(await el("error").isVisible(), true);
      assert.equal(await el("summary").inputValue(), "");
    };
    await values(totals);
    assert.equal(await text("detailTitle"), "추가 포착 · CSV 2번째 줄");
    await el("next").press("Enter");
    assert.equal(await text("checkStatus"), "확인 없음");
    await click("next");
    assert.equal(await el("next").isDisabled(), true);
    assert.match(await text("checkStatus"), /600ms · 마감됨/);
    await click("prev");
    for (const key of [
      "faster",
      "same",
      "slower",
      "lost",
      "missed",
      "rescued",
    ]) {
      await click(key);
      assert.equal(await el(key).getAttribute("aria-pressed"), "true");
      assert.equal(await el("prev").isDisabled(), true);
      assert.ok((await text("detailText")).length > 12);
    }
    await click("slow");
    await values(score(fixture, 1000, 0));
    await click("breath");
    await values(score(fixture, 1000, 1000));
    await click("hour");
    await values(score(fixture, 1000, 3600000));
    assert.match(await text("ceiling"), /배수를 계산할 수 없습니다/);
    await fill("lag", "-52");
    await blocked();
    await click("default");
    await values(totals);
    await fill("reserve", "004");
    await blocked();
    await fill("reserve", "0");
    await values(totals);
    const widths = [
      280, 320, 360, 370, 375, 390, 412, 470, 525, 526, 575, 640, 749, 750, 751,
      780, 820, 875, 930, 960, 961, 1010, 1120, 1280, 1440,
    ];
    for (const [name, [raw, lag, counts]] of Object.entries({
      ...archive,
      practice: [fixture, 200, totals],
    })) {
      await click(name + "Button");
      await values(counts);
      assert.equal(await el("csv").inputValue(), raw);
      assert.equal(await el("lag").inputValue(), String(lag));
      for (const width of widths) {
        await page.setViewportSize({ width, height: 810 });
        const broken = await page.evaluate(() =>
          [
            document.documentElement,
            ...document.querySelectorAll(
              "header,main,button,.rail,.box,.marker,.inputs,.pair,.inspect,.board,.result,.source,.barhead,.meta,.quick,.panel,.deck,footer",
            ),
          ]
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => el.className || el.id || el.tagName),
        );
        assert.deepEqual(
          broken,
          [],
          name + " " + width + "px overflow " + broken.join(","),
        );
        assert.equal(
          await page
            .locator(".box span")
            .first()
            .evaluate((e) => e.getBoundingClientRect().height < 29),
          true,
        );
      }
      await click("hour");
      await values(score(raw, lag, 3600000));
      await click("default");
      await values(counts);
    }
    await click("copy");
    assert.equal(await el("fallback").isVisible(), true);
    assert.deepEqual(JSON.parse(await el("summary").inputValue()), {
      source: "practice",
      lag_ms: 200,
      reserve_ms: 0,
      ...totals,
    });
    await click("own");
    await fill("csv", header + "1,-,0");
    await blocked();
    await click("apply");
    await values(score(header + "1,-,0", 200, 0));
    await fill("lag", "0");
    assert.equal(await text("rescue"), "+1건");
    assert.doesNotMatch(await text("ceiling"), /10배|Infinity|NaN/);
    await fill("csv", header + "1,0,0\n" + "1,-,0\n".repeat(9));
    await click("apply");
    assert.match(await text("ceiling"), /10배 이상/);
    await fill("csv", header + "1,0,0\n" + "1,-,0\n".repeat(8) + "1,-,-");
    await click("apply");
    assert.match(await text("ceiling"), /현재 10배 미만/);
    await fill("csv", header + "4,0,1\n1,<svg>,0");
    await click("apply");
    await blocked();
    assert.match(await text("hint"), /3번째 줄/);
    await click("erase");
    await blocked();
    assert.equal(await el("csv").inputValue(), "");
    await click("restore");
    await values(totals);
    const upload = async (s) =>
      el("file").setInputFiles({
        name: "windows.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(s),
      });
    for (const bad of [
      "\uFEFF" + fixture,
      Buffer.from([0xff, 0x01]),
      "x".repeat(400001),
      header + "0,0,1",
    ]) {
      await upload(bad);
      await page.waitForFunction(
        () =>
          document.getElementById("error").textContent !== "" &&
          !document.getElementById("error").textContent.includes("확인하고"),
      );
      await blocked();
    }
    await upload(fixture.replaceAll("\n", "\r\n"));
    await el("board").waitFor();
    await values(totals);
    await page.evaluate(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async (text) => {
            window.testCopy = text;
          },
        },
      });
    });
    await click("copy");
    assert.deepEqual(JSON.parse(await page.evaluate(() => window.testCopy)), {
      source: "custom",
      lag_ms: 200,
      reserve_ms: 0,
      ...totals,
    });
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        return new Promise((resolve) => {
          window.finish = () => resolve(read.call(this));
        });
      };
    });
    await upload(header + "1000,500,0");
    await el("error").waitFor();
    await click("erase");
    await page.evaluate(() => window.finish());
    await blocked();
    await click("restore");
    await values(totals);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      click("sample"),
    ]);
    assert.equal(fs.readFileSync(await download.path(), "utf8"), fixture);
    assert.deepEqual(failures, []);
    console.log(
      "FirstLook offline Chromium passed",
      widths.length,
      "widths × 3 presets, CSV, stale reads, clipboard and aggregate checks.",
    );
  } finally {
    await browser.close();
  }
}
browserTest().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
