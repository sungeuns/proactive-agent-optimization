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
const app = path.join(dir, "docs/renew-headroom.ko.html");
const html = fs.readFileSync(app, "utf8"),
  csv = fs.readFileSync(
    path.join(dir, "examples/renew-headroom/stock.csv"),
    "utf8",
  );
const lib = path.join(dir, "tools/offerwatch_renew_stock.cjs");

const { publish, review, compare } = require(lib);
const db = JSON.parse(html.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
const read = (k) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-" + k + ".json"),
    ),
  );
assert.equal(db.csv, csv);
assert.deepEqual(db.cost, read("headroom-cost"));
assert.deepEqual(db.extension, read("extend").summary);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\bfetch\(|XMLHttpRequest|localStorage|<iframe|src=|new WebSocket/,
);
const raw = read("headroom").main;
assert.equal(db.cases.length, 26);
for (const c of raw.cases) {
  const record = db.cases[c.j];
  assert.deepEqual(
    record.carts,
    c.verify.map((v) => v[5][2]),
  );
  assert.deepEqual(
    record.before,
    c.first[3].filter((r) => r[5]).map((r) => r[0]),
  );
  assert.deepEqual(
    record.after,
    c.second[3].filter((r) => r[5]).map((r) => r[0]),
  );
  for (const k of db.lanes) {
    assert.deepEqual(
      record.totals[k],
      c.traces[k].map((r) => r[0]),
    );
    assert.equal(record.arms[k][0], c.frames[k] ? "hit" : "hold");
  }
}
const sheet = publish(csv, "SEOUL", 100, 160);
const args = ["SEOUL", "TEA-100,TEA-200", 102, 12000, true];
const sample = ["SEOUL", "TEA-200", 102, 1, 8900, 2500, 11400, "KRW", false];
assert.equal(review(sheet, ...args).total, 11400);
assert.equal(compare(sheet, ...args, sample).status, "matched");
for (const [i, v] of [
  "OTHER",
  "TEA-100",
  103,
  2,
  8901,
  2501,
  11401,
  "USD",
  null,
].entries()) {
  assert.equal(compare(sheet, ...args, sample.with(i, v)).status, "hold");
}
for (const bad of [
  csv.replace("8100", "810.0"),
  csv.replace("1,1", "1,2"),
  csv.replace("TEA-200", "TEA-100"),
  csv.replace("TEA", "=TEA"),
  "a".repeat(65537),
  csv.replace("2500", "-1"),
  csv.replace("8100", "0"),
])
  assert.throws(() => publish(bad, "SEOUL", 100, 160));
for (const [i, x] of ["BUSAN", "TEA-100,TEA-100", 99, "12000", 1].entries())
  assert.throws(() => review(sheet, ...args.with(i, x)));
assert.throws(() => review(sheet.with(4, [sheet[4][0].with(4, 1)]), ...args));
assert.equal(review(sheet, ...args.with(2, 105)).status, "check");
assert.equal(review(sheet, ...args.with(2, 106)).status, "refresh");
assert.equal(review(sheet, ...args.with(2, 159)).status, "late");
assert.equal(review(sheet, ...args.with(4, false)).status, "revoked");
assert.equal(review(sheet, ...args.with(3, 11399)).status, "hold");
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

const printed = cli(["publish", "SEOUL", "100", "160"], csv);
assert.equal(printed.stdout.trim(), JSON.stringify(sheet));
const flags = ["review", ...args.slice(0, 4).map(String), "allow"];
assert.equal(JSON.parse(cli(flags, printed.stdout).stdout).sku, "TEA-200");
assert.equal(
  JSON.parse(
    cli(flags.with(0, "compare"), JSON.stringify([sheet, sample])).stdout,
  ).status,
  "matched",
);
assert.equal(cli(flags, " " + printed.stdout).status, 2);
assert.equal(cli(flags, "a".repeat(65537)).status, 2);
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
          path: path.join(process.env.OW_SHOT, "headroom-" + width + ".png"),
          fullPage: true,
        });

      const all = await page.evaluate(() => {
        const el = (id) => document.getElementById(id);
        const change = (id, v) => {
          el(id).value = String(v);
          el(id).dispatchEvent(new Event("change"));
        };
        const receipts = [],
          checks = [];
        let overflow = 0;
        for (const group of ["single", "mixed", "race", "all"]) {
          change("group", group);
          for (let i = 1; i <= 16; i++) {
            change("width", i);
            for (let cap = 1; cap <= 16; cap++) {
              change("budget", cap);
              checks.push([group, i, cap, el("frontier").textContent]);
            }
          }
          for (const opt of el("scenario").options) {
            change("scenario", opt.value);
            for (const method of el("method").options) {
              change("method", method.value);
              for (const phase of ["before", "after"]) {
                change("phase", phase);
                overflow = Math.max(
                  overflow,
                  document.documentElement.scrollWidth - innerWidth,
                );
                receipts.push([
                  Number(opt.value),
                  method.value,
                  phase,
                  el("trace").textContent,
                  el("items").querySelectorAll(".yes").length,
                ]);
              }
            }
          }
        }
        return { receipts, checks, overflow };
      });
      assert.equal(all.receipts.length, 728);
      assert.equal(all.overflow, 0);
      for (const [i, k, phase, msg, n] of all.receipts) {
        const c = db.cases[i];
        assert.equal(n, i === 25 && phase === "after" ? 0 : c[phase].length);
        if (c.arms[k][0] === "hit")
          assert.ok(msg.includes(c.goal) && msg.includes("원"));
      }
      for (const [g, i, cap, msg] of all.checks)
        for (const v of db.cost.budgets[g][i].limits[cap - 1])
          assert.ok(msg.includes(v.toLocaleString("ko-KR")));
      for (const [k, v] of Object.entries(db.extension.metrics)) {
        await page.selectOption("#endpoint", k);
        assert.ok(
          (await page.textContent("#endpointResult")).includes(
            v.wire.toLocaleString("ko-KR"),
          ),
        );
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
      }
      const check = async (state) =>
        assert.equal(await page.getAttribute("#decision", "data-state"), state);
      await check("check");
      assert.match(await page.textContent("#decision"), /TEA-200/);
      await page.click("#release");
      assert.match(await page.textContent("#decision"), /TEA-100/);
      const body = await page.textContent("#payload");
      await page.fill("#cap", "1000");
      await check("hold");
      await page.fill("#age", "6");
      await check("refresh");
      await page.fill("#age", "59");
      await check("late");
      await page.uncheck("#allow");
      await page.click("#reset");
      await check("revoked");
      await page.click("#release");
      await check("revoked");
      assert.equal(body, await page.textContent("#payload"));
      await page.locator("summary").last().click();
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        page.click("#save"),
      ]);
      assert.equal(fs.readFileSync(await file.path(), "utf8"), body);
      await page.fill("#csv", "<script>");
      await check("error");
      assert.ok(await page.isDisabled("#save"));
      await page.click("#clear");
      assert.equal(await page.textContent("#payload"), "");
      assert.equal(await page.isChecked("#allow"), false);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("5 widths, 3640 traces, 5120 budgets");
  } finally {
    await browser.close();
  }
}
run()
  .then(() => console.log("PASS stock kit and CLI"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
