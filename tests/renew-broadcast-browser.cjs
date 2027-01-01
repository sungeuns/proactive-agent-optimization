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
const app = path.join(dir, "docs/renew-broadcast.ko.html");
const html = fs.readFileSync(app, "utf8"),
  csv = fs.readFileSync(
    path.join(dir, "examples/renew-broadcast/prices.csv"),
    "utf8",
  );
const lib = path.join(dir, "tools/offerwatch_renew_branches.cjs");
const { review, publish } = require(lib);
const db = JSON.parse(html.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
const read = (k) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-" + k + ".json"),
    ),
  );
const raw = read("broadcast").main,
  stats = read("deeper"),
  transfer = read("branch");
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\bfetch\(|XMLHttpRequest|localStorage|<iframe|src=|new WebSocket/,
);
assert.equal(csv, db.csv);
assert.equal(db.cases.length, 18);
const labels = Object.keys(db.totals);
for (const k of labels) {
  const valid = raw.cases.filter((c) => c.mask & c.watch && !c.revoked);
  assert.equal(valid.length, 15);
  assert.deepEqual(db.totals[k].slice(0, 2), [
    valid.filter(
      (c) =>
        c.frames[k] &&
        c.frames[k][1].at(-1)[2] - c.frames[k][1].at(-1)[1] >= 1000,
    ).length,
    15,
  ]);
  for (const c of raw.cases) {
    const scored = db.cases[c.j].scores[k],
      rows = c.trace.filter(
        (z) => z[0] === k || (k === "visit" && z[0] === "plain"),
      );
    assert.equal(scored[0], c.frames[k] ? "hit" : "hold");
    assert.equal(scored[2], rows.length);
    assert.equal(
      scored[3],
      rows.flatMap((x) => x[4]).reduce((s, v) => s + v[1], 0),
    );
    if (c.quotes[k]) assert.equal(db.cases[c.j].total, c.quotes[k].at(-1));
  }
}
for (const [key, entry] of Object.entries(db.stores)) {
  assert.deepEqual(entry.counts, stats.samples[key].counts);
  assert.deepEqual(entry.transfer, transfer.samples["1002_" + key].total.arms);
  const arms = [
    [2, "uniform", "seller"],
    [2, "common", "seller"],
    [2, "weekday", "seller"],
    [2, "direct", "local"],
    [3, "direct", "local"],
    [2, "weekday", "seller_one"],
  ];
  assert.deepEqual(
    Object.values(entry.rows),
    arms.map(([n, k, m]) => {
      let t = stats.samples[key].budgets[n].schedules[k][m];
      return [t.hit, t.timely, t.closed];
    }),
  );
}
const sheet = publish(csv);
function decision(doc, store = "SEOUL", after = 1, cap = 25000, allow = true) {
  return review(doc, store, "RICE", after, cap, allow);
}
assert.equal(decision(sheet), "quote");
assert.equal(decision(sheet, "BUSAN"), "unknown");
assert.equal(decision(sheet, "SEOUL", 2), "unknown");
assert.equal(decision(sheet, "SEOUL", 3), "old");
assert.equal(decision(sheet, "SEOUL", 1, 23999), "over");
assert.equal(decision(sheet, "SEOUL", 1, 24000, false), "revoked");
assert.equal(decision(sheet, "JEJU"), "missing");
assert.equal(
  decision(publish(csv.replace("2,SEOUL,RICE,regular,30000\n", ""))),
  "unknown",
);
assert.equal(
  decision(publish(csv.replace("regular,30000", "regular,20000"))),
  "unchanged",
);
for (const bad of [
  csv + csv,
  csv + "3,BUSAN,TEA,sale,9000\n",
  csv.replace("1,SEOUL", "3,SEOUL"),
  csv.replace("RICE", "=1+2"),
  csv.replace("24000", "24.0"),
  csv.replace("2,SEOUL", "2,서울"),
  csv.replace("regular", "r"),
])
  assert.throws(() => publish(bad));
for (const bad of [
  [...sheet.rows, ...sheet.rows],
  sheet.rows.toReversed(),
  [["SEOUL", "RICE", "sale", 5, [3, 6]]],
  [["SEOUL", "RICE", "sale", 5, [2, "6"]]],
])
  assert.throws(() => decision({ ...sheet, rows: bad }));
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
const printed = cli(["publish"], csv);
assert.equal(printed.stdout.trim(), JSON.stringify(sheet));
const flags = ["review", "SEOUL", "RICE", "1", "25000", "allow"];
assert.deepEqual(JSON.parse(cli(flags, printed.stdout).stdout), {
  status: "quote",
  sent: 0,
  orders: 0,
});
assert.equal(
  cli(flags, printed.stdout.replace('"version":1', '"version":2,"version":1'))
    .status,
  2,
);
assert.equal(cli(["publish"], "x".repeat(300000)).status, 2);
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
          path: path.join(process.env.OW_SHOT, "reconnect-" + width + ".png"),
          fullPage: true,
        });
      const all = await page.evaluate(() => {
        const change = (k, v) => {
          const x = document.getElementById(k);
          x.value = v;
          x.dispatchEvent(new Event("change"));
        };
        let receipts = [],
          extra = [],
          overflow = 0;
        const size = () => {
          overflow = Math.max(
            overflow,
            document.documentElement.scrollWidth - innerWidth,
          );
        };
        for (let i = 0; i < 18; i++) {
          change("scenario", String(i));
          for (const option of document.getElementById("method").options) {
            change("method", option.value);
            size();
            receipts.push([
              i,
              option.value,
              document.getElementById("trace").textContent,
            ]);
          }
        }
        for (const option of document.getElementById("branch").options) {
          change("branch", option.value);
          size();
          extra.push([
            option.value,
            document.getElementById("wrong").textContent,
            document.querySelector("#data tr td:nth-child(2)").textContent,
          ]);
        }
        return { overflow, receipts, extra };
      });
      assert.equal(all.overflow, 0);
      assert.equal(all.receipts.length, 144);
      for (const [j, key, txt] of all.receipts) {
        const c = db.cases[j],
          s = c.scores[key];
        assert.ok(txt.includes(s[0] === "hit" ? c.goal : "표시 보류"));
        assert.ok(txt.includes(s[3].toLocaleString("ko-KR") + "바이트"));
      }
      for (const [k, msg, n] of all.extra) {
        assert.ok(
          msg.includes(
            db.stores[k].transfer.away.wrong_price.toLocaleString("ko-KR"),
          ),
        );
        assert.equal(
          n,
          Object.values(db.stores[k].rows)[0][0].toLocaleString("ko-KR"),
        );
      }
      const check = async (s) =>
        assert.equal(await page.getAttribute("#decision", "data-state"), s);
      await check("quote");
      const before = await page.textContent("#payload");
      await page.click("#toggle");
      await check("unknown");
      await page.click("#toggle");
      await page.fill("#limit", "100");
      await check("over");
      await page.uncheck("#consent");
      await check("revoked");
      assert.equal(await page.textContent("#payload"), before);
      await page.locator("summary").last().click();
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        page.click("#save"),
      ]);
      assert.equal(fs.readFileSync(await file.path(), "utf8"), before);
      await page.click("#gap");
      await check("revoked");
      await page.check("#consent");
      await check("unknown");
      await page.fill("#csv", "bad");
      await check("error");
      assert.ok(await page.isDisabled("#save"));
      await page.click("#example");
      await check("quote");
      await page.click("#clear");
      assert.equal(await page.textContent("#payload"), "");
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "5 widths, 720 decisions, 15 branch views and 5 private-input checks",
    );
  } finally {
    await browser.close();
  }
}
run()
  .then(() => console.log("PASS local and CLI, 18 x 8, three store samples"))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
