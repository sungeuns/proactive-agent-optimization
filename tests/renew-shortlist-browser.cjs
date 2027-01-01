"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { spawnSync } = require("node:child_process");
const root = path.resolve(__dirname, "..");
const dir =
  process.argv[2] && process.argv[2] !== "--data-only"
    ? path.resolve(process.argv[2])
    : root;
const app = path.join(dir, "docs/renew-shortlist.ko.html");
const html = fs.readFileSync(app, "utf8"),
  fixture = fs.readFileSync(
    path.join(dir, "examples/renew-shortlist/replay.json"),
    "utf8",
  );
const lib = path.join(dir, "tools/offerwatch_renew_shortlist.cjs");

const { replay, example } = require(lib);
const db = JSON.parse(html.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
const load = (k) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-" + k + ".json"),
    ),
  );
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\bfetch\(|XMLHttpRequest|localStorage|<iframe|src=|new WebSocket/,
);
const d = load("shortlist").main,
  last = load("lastcall").main;
assert.equal(db.cases.length, 20);
assert.equal(db.arms.length, 9);
for (const c of d.cases) {
  const b = db.cases[c.j];
  for (const [key, rows] of Object.entries(c.q)) {
    const [g, k] = key.split("-"),
      score = b.users[g].arms[k];
    assert.deepEqual(
      score.trace,
      rows.map((group) => group.map((r) => r[0])),
    );
    assert.equal(
      score.private[0],
      rows
        .flat()
        .flatMap((r) => r[7])
        .reduce((a, b) => a + b, 0),
    );
    assert.equal(score.quotes, rows.flat().length);
    assert.equal(!!score.sku, !!c.frames[key]);
    if (score.sku)
      assert.equal(c.frames[key][1].at(-1)[0], d.references[score.sku][0]);
  }
}
for (const [key, m] of Object.entries(db.late)) {
  const requests = last.cases.flatMap((c) => [
    ...c.q["0-" + key],
    ...c.q["1-" + key],
  ]);
  assert.equal(requests.length, m.quotes);
  assert.equal(requests.flatMap((r) => r[0]).length, m.listed);
  assert.equal(
    m.wire,
    requests.flatMap((r) => r[7]).reduce((a, b) => a + b, 0),
  );
}
const demo = example("delay");
assert.deepEqual(JSON.parse(fixture), demo);
assert.deepEqual(replay(demo).candidate, [3, "TEA-100", 10600]);
assert.equal(replay(demo).history[3], "unmatched");
assert.deepEqual(replay(example("stable")).candidate, [3, "TEA-200", 11400]);
assert.equal(replay(example("revoked")).candidate, null);
assert.deepEqual(replay(example("release", 12000, false)).requests, []);
for (const scenario of [
  example("held"),
  example("release", 10599),
  example("delay", 12000, true, 4),
  example("delay", 12000, true, 65),
])
  assert.equal(replay(scenario).candidate, null);
for (const [i, bad] of [
  "BUSAN",
  "TEA-200",
  112,
  3,
  1,
  20,
  7777,
  "USD",
  true,
].entries()) {
  const v = example("delay");
  v[5][4][3][i] = bad;
  assert.equal(replay(v).candidate, null);
}
for (const bad of [
  demo.with(4, 1),
  demo.with(1, ["TEA-100", "TEA-100"]),
  demo.with(2, -1),
  demo.with(0, "BUSAN"),
  demo.with(5, Array(257).fill(["clock", 110])),
])
  assert.throws(() => replay(bad));
const clash = example("delay");
clash[5][2][2] = 2;
assert.throws(() => replay(clash));
const dup = example("delay");
dup[5].splice(5, 0, dup[5][4]);
assert.equal(replay(dup).history[5], "unmatched");
const missing = example("release");
missing[5].shift();
assert.equal(replay(missing).candidate, null);
const past = example("delay");
past[5][2][1] = 114;
past[5][4][3][2] = 113;
assert.equal(replay(past).candidate, null);
const old = example("release");
old[5].push(["snapshot", 116, 2, old[5][1][3]]);
assert.equal(replay(old).history.at(-1), "old");
assert.deepEqual(replay(old).candidate, [3, "TEA-100", 10600]);
function cli(args, input) {
  const temp = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "ow-review-"),
  );
  const file = path.join(temp, "data");
  fs.writeFileSync(file, input);
  const fd = fs.openSync(file, "r");
  const output = path.join(temp, "output");
  const out = fs.openSync(output, "wx");
  try {
    const result = spawnSync(process.execPath, [lib, ...args], {
      stdio: [fd, out, "ignore"],
      encoding: "utf8",
      timeout: 6000,
    });
    return { status: result.status, stdout: fs.readFileSync(output, "utf8") };
  } finally {
    fs.closeSync(fd);
    fs.closeSync(out);
    fs.unlinkSync(output);
    fs.unlinkSync(file);
    fs.rmdirSync(temp);
  }
}

assert.deepEqual(JSON.parse(cli([], fixture).stdout), replay(demo));
for (const raw of [" " + fixture, "a".repeat(262145), JSON.stringify(clash)])
  assert.equal(cli([], raw).status, 2);
async function run() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1024, 1440]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 960 },
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      await page.goto(pathToFileURL(app).href);
      assert.deepEqual(errors, []);
      if (process.env.OW_SHOT)
        await page.screenshot({
          path: path.join(process.env.OW_SHOT, "shortlist-" + width + ".png"),
          fullPage: true,
        });

      const all = await page.evaluate(() => {
        const el = (id) => document.getElementById(id);
        const change = (id, v) => {
          el(id).value = String(v);
          el(id).dispatchEvent(new Event("change"));
        };

        const checks = [],
          metrics = [],
          costs = [];
        let overflow = 0;
        const size = () => {
          overflow = Math.max(
            overflow,
            document.documentElement.scrollWidth - innerWidth,
          );
        };
        for (let j = 0; j < 20; j++) {
          change("scenario", j);
          for (const g of ["0", "1"]) {
            change("person", g);
            for (const k of el("method").options) {
              change("method", k.value);
              checks.push([
                j,
                g,
                k.value,
                el("decision").dataset.grade,
                el("decision").textContent,
              ]);
              size();
            }
          }
        }
        for (const g of ["all", "stable", "before", "after", "empty"]) {
          change("group", g);
          for (const shared of [false, true]) {
            el("shared").checked = shared;
            for (const option of el("metric").options) {
              change("metric", option.value);
              size();
              if (g === "all")
                metrics.push([
                  shared,
                  option.value,
                  Array.from(el("rows").rows).map(
                    (r) => r.cells[3].textContent,
                  ),
                ]);
            }
          }
        }
        for (const unit of ["wire", "sql", "cpu"]) {
          change("unit", unit);
          for (let n = 2; n <= 128; n += 2) {
            change("agents", n);
            size();
            costs.push([
              n / 2,
              unit,
              Array.from(el("late").rows).map((r) => r.cells[3].textContent),
            ]);
          }
        }
        return { checks, metrics, costs, overflow };
      });
      assert.equal(all.checks.length, 360);
      assert.equal(all.overflow, 0);
      for (const [j, g, k, out, msg] of all.checks) {
        const z = db.cases[j].users[g].arms[k];
        assert.equal(out, z.grade);
        if (z.sku) assert.ok(msg.includes(z.sku));
      }
      const fmt = (n) => n.toLocaleString("ko-KR");
      for (const [shared, metric, values] of all.metrics)
        assert.deepEqual(
          values,
          db.arms.map((k) =>
            fmt(db[shared ? "shared" : "separate"][k][metric] || 0),
          ),
        );
      for (const [n, unit, values] of all.costs)
        assert.deepEqual(
          values,
          Object.values(db.late).map((r) => {
            const v = n * r[unit] + r["common_" + unit];
            return fmt(unit === "cpu" ? Math.round(v / 1000) : v);
          }),
        );
      const check = async (re) =>
        assert.match(await page.textContent("#status"), re);
      await check(/TEA-100/);
      await page.locator("summary").last().click();
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        page.click("#save"),
      ]);
      assert.deepEqual(
        JSON.parse(fs.readFileSync(await file.path(), "utf8")),
        demo,
      );
      await page.selectOption("#change", "stable");
      await check(/TEA-200/);
      await page.selectOption("#change", "held");
      await check(/보류/);
      await page.selectOption("#change", "revoked");
      await check(/철회/);
      await page.selectOption("#change", "release");
      await page.selectOption("#wait", "4");
      await check(/갱신/);
      await page.selectOption("#wait", "65");
      await check(/마감/);
      await page.uncheck("#consent");
      await check(/철회/);
      await page.fill("#cap", "-1");
      assert.ok(await page.isDisabled("#save"));
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "5 widths, 1800 outcomes, 960 sharing estimates and event replay OK",
    );
  } finally {
    await browser.close();
  }
}
run()
  .then(() => console.log("PASS offline browser data + CLI"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
