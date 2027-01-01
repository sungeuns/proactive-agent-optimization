"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const crypto = require("node:crypto");
const { deflateSync } = require("node:zlib");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { pathToFileURL } = require("node:url");
const PairFit = require("../tools/lantern_latch_pulse_gap_window_pair.js");

const root = path.resolve(__dirname, "..");
const file = path.join(
  root,
  "docs/lantern-latch-pulse-gap-window-pair.ko.html",
);
const header = "kind,start_ms,end_ms\n";
const fixture = (rows) => header + rows.join("\n") + "\n";
const csv = (deals, main = [], backup = []) =>
  fixture(
    [
      ["DEAL", deals],
      ["PRIMARY", main],
      ["BACKUP", backup],
    ].flatMap(([label, times]) =>
      times.map(([a, b]) => [label, a, b].join(",")),
    ),
  );

function sealedPage() {
  const html = fs.readFileSync(file, "utf8");
  const record = JSON.parse(html.match(/const record = ([^\n]+);/)[1]);
  const [zip, guide] = [...html.matchAll(/bytes\("([A-Za-z0-9+/=]+)"\)/g)].map(
    (m) => Buffer.from(m[1], "base64"),
  );
  return { html, record, zip, guide };
}

test("one-screen continuity, distinct touching opportunities and strict time bounds", () => {
  const run = (...a) => PairFit.audit(csv(...a));
  for (const length of [4629, 4630, 4631]) {
    const hit = Number(length > 4630);
    assert.equal(run([[0, length]], [[0, 5000]]).either, hit);
    assert.equal(run([[0, 5000]], [[0, length]]).either, hit);
    assert.equal(
      run([[1, 10810000]], [], [[10800001 - length, 10810000]]).added,
      hit,
    );
    assert.equal(
      run([[604790000, 604800000]], [], [[604800000 - length, 604800000]])
        .added,
      hit,
    );
  }
  assert.equal(run([[0, 6000]], [[0, 3000]], [[3000, 6000]]).either, 0);
  assert.equal(
    run(
      [[0, 6000]],
      [
        [0, 3000],
        [3000, 6000],
      ],
    ).either,
    1,
  );
  assert.equal(
    run(
      [[0, 6000]],
      [
        [0, 3000],
        [3001, 6000],
      ],
    ).either,
    0,
  );
  assert.equal(
    run(
      [
        [0, 3000],
        [3000, 6000],
      ],
      [[0, 6000]],
    ).too_short,
    2,
  );
  const both = run(
    [
      [0, 12000],
      [12000, 22000],
    ],
    [[6000, 22000]],
    [
      [0, 6000],
      [12000, 22000],
    ],
  );
  assert.deepEqual(
    [both.both, both.first_primary, both.first_backup, both.added],
    [2, 1, 1, 0],
  );
  for (const n of [19, 20, 21]) {
    const offers = Array.from({ length: n }, (_, i) => [
      5000 * i,
      5000 * (i + 1),
    ]);
    assert.equal(run(offers, [[0, (n - 1) * 5000]]).possible_95, n >= 20);
  }
});

test("browser and Python audit agree on short-window combinations and malformed input", () => {
  const edges = [0, 2, 4631, 4634, 4636, 9265, 9268];
  const masks = Array.from({ length: 64 }, (_, m) =>
    edges.slice(1).flatMap((b, i) => (m & (1 << i) ? [[edges[i], b]] : [])),
  );
  const valid = masks.flatMap((a) =>
    masks.map((b) =>
      csv(
        [
          [0, 4634],
          [4634, 9268],
        ],
        a,
        b,
      ),
    ),
  );
  valid.push(
    header + "BACKUP,0,5000\nDEAL,0,10000",
    "\uFEFF" + valid.at(-1).replaceAll("\n", "\r\n"),
  );
  const single = csv([[0, 7000]]);
  const invalid = [
    "",
    header,
    "anything\nDEAL,0,1",
    header + "PRIMARY,0,1",
    single + "\n",
    single + "DEAL,6999,8000",
    single + "PRIMARY,0,1\nPRIMARY,0,1",
    single + "BACKUP,4,5\nBACKUP,0,4",
    single + "constructor,1,2",
    single + "__proto__,1,2",
    single + "OTHER,1,2",
    single + "DEAL,8000,604800001",
    header + "DEAL,00,1",
    header + "DEAL,-1,1",
    header + "DEAL,1,1",
    header + "DEAL,2,1",
    header + "DEAL,1,1e5",
    header + "DEAL,1,5,extra",
    header + "DEAL,1, 5",
    header + "DEAL,1,5\r",
    header + "DEAL,1,１２３",
    header + "DEAL,0,9\u0000",
  ];
  const cases = valid.concat(invalid);
  const script = [
    "import json, sys, base64, zlib",
    "sys.path.insert(0, sys.argv[1])",
    "from tools.lantern_latch_pulse_gap_window_pair_audit import audit",
    "def checked(s):",
    "    try: return audit(s.encode('utf-8'))",
    "    except ValueError: return None",
    "fixtures = json.loads(zlib.decompress(base64.b64decode(sys.argv[2])))",
    "print(json.dumps([checked(x) for x in fixtures]))",
  ].join("\n");
  const compressed = deflateSync(JSON.stringify(cases)).toString("base64");
  const reference = JSON.parse(
    execFileSync(
      "python3",
      ["-I", "-B", "-S", "-c", script, root, compressed],
      {
        stdio: ["ignore", "pipe", "pipe"],
        maxBuffer: 4 * 1024 * 1024,
        timeout: 15000,
      },
    ),
  );
  assert.equal(reference.length, cases.length);
  for (const [i, s] of valid.entries())
    assert.deepEqual(PairFit.audit(s), reference[i], String(i));
  for (const [i, s] of invalid.entries()) {
    assert.equal(reference[valid.length + i], null);
    assert.throws(() => PairFit.audit(s));
  }
  const rows =
    single +
    Array.from(
      { length: 49999 },
      (_, i) => ["PRIMARY", i, i + 1].join(",") + "\n",
    ).join("");
  assert.equal(PairFit.audit(rows).primary, 1);
  for (const s of [
    rows + "PRIMARY,49999,50000",
    null,
    42,
    single + "x".repeat(2 * 1024 * 1024),
  ])
    assert.throws(() => PairFit.audit(s));
});

test("sealed offline page uses the reproducible kit, real lab and paired observations", () => {
  const {
    html,
    record: { data, lab, example },
    zip,
    guide,
  } = sealedPage();
  for (const tag of ["style", "script"]) {
    const source = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0];
    const actual = crypto.createHash("sha256").update(source).digest("base64");
    assert.ok(html.includes(tag + "-src 'sha256-" + actual + "'"));
  }
  assert.match(html, /connect-src 'none'/);
  assert.doesNotMatch(
    html,
    /\b(?:eval|fetch|localStorage|sessionStorage|XMLHttpRequest|innerHTML)\b/,
  );
  assert.ok(
    html.includes(
      fs.readFileSync(
        path.join(root, "tools/lantern_latch_pulse_gap_window_pair.js"),
        "utf8",
      ),
    ),
  );
  assert.deepEqual(
    guide,
    fs.readFileSync(
      path.join(root, "pilot/lantern-latch-pulse-gap-window-resume.ko.md"),
    ),
  );
  for (const folder of ["", "artifacts"]) {
    const candidate = path.join(root, folder, "OfferWatch-Resume.zip");
    if (fs.existsSync(candidate))
      assert.deepEqual(zip, fs.readFileSync(candidate));
  }
  assert.ok(zip.length > 10000);
  const sample = PairFit.audit(example);
  assert.deepEqual(
    [sample.opportunities, sample.either, sample.added, sample.sent],
    [5, 4, 2, false],
  );
  assert.deepEqual(
    [
      lab.carts,
      lab.panels,
      lab.methods.current.timely,
      lab.methods.history.timely,
    ],
    [90, 9, 4, 5],
  );
  assert.equal(lab.cases.return.screens.current_backup, 0);
  assert.ok(lab.cases.return.screens.history_backup >= 3000);
  assert.equal(data.diesel.all.gaps[360].independent.strict, 24069);
  assert.equal(data.SP95.all.checks.pass95, 31);
  for (const series of Object.values(data)) {
    const annual = Object.keys(series).filter((k) => k !== "all");
    assert.equal(annual.length, 8);
    assert.equal(
      annual.reduce((n, y) => n + series[y].target, 0),
      series.all.target,
    );
    for (const row of Object.values(series)) {
      const checks = row.checks;
      assert.equal(checks.count, 32);
      assert.equal(
        checks.hits.filter((n) => 100 * n >= 95 * row.target).length,
        checks.pass95,
      );
      for (const gap of Object.values(row.gaps))
        for (const arm of Object.values(gap)) {
          assert.equal(arm.primary + arm.backup, arm.strict);
          assert.equal(arm.strict, gap.single.strict + arm.gained - arm.lost);
          assert.ok(arm.strict <= arm.oracle && arm.oracle <= row.target);
        }
    }
  }
});

test(
  "local browser controls, keyboard, narrow layouts, CSV recovery and real pilot download",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 90000,
  },
  async () => {
    const {
      record: { data, example },
      guide,
      zip,
    } = sealedPage();
    const browser = await require("playwright").chromium.launch();
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ow-pair-"));
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(6000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      const $ = (k) => page.locator("#" + k);
      const get = async (k) => {
        const download = page.waitForEvent("download");
        await $(k).press("Enter");
        return fs.readFileSync(await (await download).path());
      };
      const set = (k, v) => $(k).selectOption(String(v));
      const fmt = (x) => x.toLocaleString("ko-KR");
      const values = () =>
        page.evaluate(() =>
          Object.fromEntries(
            ["attempts", "saved", "lost", "rate", "speed", "passes"].map(
              (k) => [k, document.getElementById(k).textContent.trim()],
            ),
          ),
        );
      function expected(row, arm, basis, fee) {
        return {
          attempts: fmt(arm.strict) + " / " + fmt(row.target) + "건",
          saved: fmt(arm.gained),
          lost: fmt(arm.lost),
          rate: ((100 * arm.strict) / row.target).toFixed(2) + "%",
          speed: (row[basis] / arm.costs[fee]).toFixed(2) + "배",
          passes: row.checks.pass95 + " / " + row.checks.count + "회",
        };
      }
      await page.goto(pathToFileURL(file).href);
      await page.evaluate(() =>
        document.querySelectorAll("details").forEach((el) => (el.open = true)),
      );
      const fits = async (width) => {
        await page.setViewportSize({ width, height: 810 });
        const n = await page.evaluate(
          () => document.documentElement.scrollWidth,
        );
        assert.ok(n <= width, "width " + width + " overflows to " + n);
      };
      for (const width of [
        320, 340, 360, 390, 420, 520, 640, 675, 820, 1120, 1440,
      ])
        await fits(width);
      assert.equal((await values()).attempts, "24,069 / 25,082건");
      await $("fuel").press("End");
      assert.equal(await $("fuel").inputValue(), "SP95");
      assert.equal((await values()).passes, "31 / 32회");
      await $("fuel").press("Home");
      assert.equal((await values()).passes, "32 / 32회");
      const { waits, market, refresh } = sealedPage().record;
      for (const [month, row] of Object.entries(market)) {
        await set("month", month);
        assert.ok(
          (await $("spotFast").textContent()).includes(
            fmt(refresh.spot[month].cost10) + "건",
          ),
        );
        assert.equal(
          await $("spotHistory").textContent(),
          ((100 * row.history) / row.target).toFixed(2) + "%",
        );
        assert.equal(
          await $("spotPrice").textContent(),
          ((100 * row.current) / row.target).toFixed(2) + "%",
        );
        assert.equal(
          await $("spotSpeed").textContent(),
          (row.hourly / row.operations).toFixed(2) + "배",
        );
      }
      const bases = ["hourly", "three", "selective"],
        fees = ["coord", "status", "lookups"];
      for (const [fuel, panels] of Object.entries(data)) {
        await set("fuel", fuel);
        for (const [y, row] of Object.entries(panels)) {
          await set("year", y);
          const selected = refresh[fuel][y];
          for (const value of [1, 5, 10]) {
            await set("width", value);
            const ops = selected["cost" + value];
            assert.equal(
              await $("refreshRatio").textContent(),
              (row.hourly / ops).toFixed(2) + "배",
            );
            assert.equal(
              await $("refreshRows").locator(".here td").last().textContent(),
              fmt(ops),
            );
            assert.ok(
              (await $("refreshPass").textContent()).includes(
                selected.pass[100][value] + "/32개입니다.",
              ),
            );
          }
          for (const [wait, d] of Object.entries(waits[fuel][y])) {
            await set("wait", wait);
            assert.equal(
              await $("scheduleRate").textContent(),
              ((100 * d.strict) / row.target).toFixed(2) + "%",
            );
            assert.equal(
              await $("publishes").textContent(),
              fmt(d.publishes) + "회",
            );
            assert.equal(await $("waitRows").locator(".here").count(), 1);
            assert.ok(
              (await $("waitRows").locator(".here").textContent()).endsWith(
                d.pass95 + " / 32회",
              ),
            );
          }
          await set("basis", "hourly");
          await set("fee", "coord");
          for (const [minutes, arms] of Object.entries(row.gaps)) {
            await set("duration", minutes);
            for (const [mode, arm] of Object.entries(arms)) {
              await set("mode", mode);
              assert.deepEqual(
                await values(),
                expected(row, arm, "hourly", "coord"),
                [fuel, y, minutes, mode].join("/"),
              );
            }
          }
          await set("mode", "independent");
          await set("duration", 360);
          const arm = row.gaps[360].independent;
          for (const basis of bases) {
            await set("basis", basis);
            for (const fee of fees) {
              await set("fee", fee);
              assert.deepEqual(
                await values(),
                expected(row, arm, basis, fee),
                [fuel, y, basis, fee].join("/"),
              );
            }
          }
        }
      }
      await fits(320);
      assert.deepEqual(await get("guide"), guide);
      assert.deepEqual(await get("sample"), Buffer.from(example));
      assert.deepEqual(JSON.parse(await get("export")), PairFit.audit(example));
      const send = (s) =>
        $("file").setInputFiles({
          name: "private.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(s),
        });
      const valid = csv(
        [
          [0, 6000],
          [6000, 12000],
        ],
        [
          [0, 3000],
          [3000, 6000],
        ],
        [[6000, 12000]],
      );
      await send(valid);
      await $("ownResult").waitFor({ state: "visible" });
      assert.ok(await $("error").isHidden());
      assert.deepEqual(JSON.parse(await get("export")), PairFit.audit(valid));
      await send(valid + "PRIVATE_KEY,0,5\n");
      await $("error").waitFor({ state: "visible" });
      assert.ok(await $("ownResult").isHidden());
      assert.ok(
        (await $("export").isHidden()) || (await $("export").isDisabled()),
      );
      assert.doesNotMatch(
        await $("error").textContent(),
        /PRIVATE_KEY|private\.csv/,
      );
      await fits(320);
      await $("restore").press("Enter");
      await $("ownResult").waitFor({ state: "visible" });
      assert.ok(await $("error").isHidden());
      assert.equal(await $("file").inputValue(), "");
      assert.deepEqual(JSON.parse(await get("export")), PairFit.audit(example));
      const raw = await get("zip");
      assert.deepEqual(raw, zip);
      fs.writeFileSync(path.join(tmp, "pilot.zip"), raw, { flag: "wx" });
      const py = (cwd, args) =>
        execFileSync("python3", ["-I", "-B", "-S", ...args], {
          cwd,
          env: { PATH: process.env.PATH, TMPDIR: tmp },
          stdio: ["ignore", "pipe", "pipe"],
          timeout: 10000,
        });
      py(tmp, ["-m", "zipfile", "-e", "pilot.zip", "."]);
      const folder = path.join(tmp, "OfferWatch-Resume");
      const run = (...args) => py(folder, ["OfferWatch-Resume.pyz", ...args]);
      assert.deepEqual(
        fs.readFileSync(path.join(folder, "START.ko.md")),
        guide,
      );
      assert.deepEqual(run("pair-example"), Buffer.from(example));
      fs.writeFileSync(path.join(folder, "custom.csv"), valid, { flag: "wx" });
      assert.deepEqual(
        JSON.parse(run("pair-fit", "custom.csv")),
        PairFit.audit(valid),
      );
      const demo = JSON.parse(run("pair-demo"));
      assert.equal(demo.sent, false);
      assert.equal(demo.local_records, 1);
      assert.deepEqual(demo.statuses, ["unavailable", "accepted", "empty"]);
      assert.deepEqual(demo.routes, [null, "backup", null]);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  },
);
