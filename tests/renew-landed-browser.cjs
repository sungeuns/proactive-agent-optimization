"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const root =
  !process.argv[2] || process.argv[2] === "--data-only"
    ? path.resolve(__dirname, "..")
    : path.resolve(process.argv[2]);
const file = path.join(root, "docs/renew-landed.ko.html");
const html = fs.readFileSync(file, "utf8");
const db = JSON.parse(html.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
const api = require(path.join(root, "tools/offerwatch_renew_postage.cjs"));
const packet = api.publish(db.csv),
  w = api.read(db.watch);
assert.deepEqual(
  packet,
  require(path.join(root, "examples/renew-landed/public.json")),
);
assert.equal(api.check(packet, w).total, 99000);
assert.equal(api.check(packet, { ...w, receipt: null }).status, "ask");
assert.equal(api.check(packet, { ...w, consent: false }).status, "skip");
for (const obj of [
  { checked: packet.now[1] },
  { revision: 6 },
  { fee: 0.5 },
  { until: w.at + 1000 },
  { scope: ["shop-kr", "WX-101", "04524"] },
])
  assert.throws(() =>
    api.check(packet, { ...w, receipt: { ...w.receipt, ...obj } }),
  );
for (const text of [
  db.csv.replace("97000", "97e3"),
  db.csv.replace("97000", "097000"),
  db.csv.replace("63122", "04524"),
  db.csv + "\n",
])
  assert.throws(() => api.publish(text));
assert.throws(() => api.read('{"n":1,"n":2}'));
const long = [
  db.csv.split("\n")[0],
  ...Array.from({ length: 20000 }, (_, i) =>
    [
      "shop-kr",
      "WX-101",
      "63122",
      i + 1,
      100000 + i,
      95000 - i,
      4000,
      1,
      250000,
    ].join(","),
  ),
].join("\n");
const compact = api.publish(long);
assert.equal(compact.profile, "kr-step-1");
assert.equal(api.expand(compact).past.length, 19999);
assert.deepEqual(api.expand(compact).past[19998], [19999, 119998, 75002, 4000]);
for (const n of [19999, -1, 0, 20000, true])
  assert.throws(() =>
    api.expand({ ...compact, past: [compact.past[0], [n, 1, 1, -1, 0]] }),
  );
assert.equal(db.cases.length, 32);
assert.deepEqual(
  Object.values(db.totals).map((x) => x.hit),
  [4, 4, 4, 16, 24, 18, 10, 24, 24, 24, 24],
);
const cases = db.cases.flatMap((x) => x.by);
for (const [name, r] of Object.entries(db.totals)) {
  assert.equal(
    r.hit,
    cases.filter((x) => x.wanted && x.lanes[name].ms >= 1000).length,
  );
  assert.equal(
    r.false,
    cases.filter((x) => !x.wanted && x.lanes[name].ms > 0).length,
  );
  assert.equal(
    r.cart,
    cases.reduce((s, x) => s + x.lanes[name].cart, 0),
  );
}
if (process.argv[2] === "--data-only") {
  console.log("landed data OK");
  process.exit(0);
}
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 600, 900, 1350]) {
      const page = await browser.newPage({
        viewport: { width, height: 800 },
        offline: true,
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (e) => {
        if (!e.url().startsWith("file:")) errors.push("external request");
      });
      await page.goto(pathToFileURL(file).href);
      const l = (id) => page.locator("#" + id);
      assert.equal(await l("steps").locator("tr").count(), 5);
      assert.equal(await l("metrics").locator("tbody tr").count(), 11);
      const results = await page.evaluate(() => {
        const sel = (id, value) => {
          const el = document.getElementById(id);
          el.value = String(value);
          el.dispatchEvent(new Event("change"));
        };
        const rows = [];
        for (let j = 0; j < 32; j++)
          for (let g = 0; g < 2; g++) {
            sel("case", j % 16);
            sel("zone", g);
            sel("repeat", j < 16 ? 0 : 16);
            rows.push([
              document.querySelector("#verdict").textContent,
              Array.from(
                document.querySelectorAll("#steps tr"),
                (r) => r.lastChild.textContent,
              ),
              document.querySelector("#case").selectedOptions[0].textContent,
            ]);
          }
        return rows;
      });
      for (const [i, [v, amounts, label]] of results.entries()) {
        const x = cases[i];
        assert.equal(v.startsWith("다시 알림"), x.wanted);
        assert.deepEqual(
          amounts,
          x.rows.map((r) =>
            r.length ? r.at(-1).toLocaleString("ko-KR") : "보류",
          ),
        );
        if ([2, 3, 5, 6].includes((i >> 1) % 16))
          assert.equal(label.includes(i % 2 ? "04524" : "63122"), x.wanted);
      }
      await l("jump").click();
      assert.match(await l("answer").textContent(), /99,000/);
      await l("csv").fill(db.csv.replace("97000", "97001"));
      assert.equal(await l("packet").inputValue(), "");
      assert.equal(JSON.parse(await l("private").inputValue()).receipt, null);
      await l("publish").click();
      await l("check").click();
      assert.match(await l("answer").textContent(), /카트 확인 필요/);
      await l("private").fill(JSON.stringify({ ...w, consent: false }));
      await l("check").click();
      assert.match(await l("answer").textContent(), /생략/);
      await l("csv").fill("invalid");
      await l("publish").click();
      assert.match(await l("window").textContent(), /보류/);
      await l("reset").click();
      assert.equal(await l("packet").inputValue(), JSON.stringify(packet));
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        true,
      );
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log("landed browser OK");
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
