"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url"),
  { createHash } = require("node:crypto");
const file = path.resolve(__dirname, "../docs/renew-runner.ko.html");
const source = fs.readFileSync(file, "utf8");
const blob = Buffer.from(
  source.match(/id="binary"[^>]*>([^]*?)<\/script>/)[1].trim(),
  "base64",
);
const data = JSON.parse(source.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
assert.equal(createHash("sha256").update(blob).digest("hex"), data.sha);
assert.equal(data.cases.length, 12);
assert.equal(Object.keys(data.totals).length, 8);
let trials = 0;
for (const [mode, t] of Object.entries(data.totals)) {
  const rows = data.cases.flatMap((c) =>
    Object.values(c.zones).map((x) => x.lanes[mode]),
  );
  assert.equal(rows.length, 24);
  for (const [k, n] of Object.entries(t))
    assert.equal(
      rows.reduce((a, x) => a + x[k], 0),
      n,
    );
  assert.equal(t.wrong, 0);
  assert.equal(t.expected, 12);
  for (const r of rows)
    if (r.hit)
      assert.ok(r.span >= 1000 && r.elapsed < 8000 && r.elapsed > r.first);
  trials += rows.length;
}
assert.equal(trials, 192);
assert.equal(data.totals.csv.hit, 12);
assert.equal(data.totals.csv.incomplete, 0);
assert.equal(data.totals.offers.hit, 2);
if (process.argv[2] === "--data-only") {
  console.log("Runner · 8 modes and 192 recorded outcomes OK");
  process.exit(0);
}
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 650, 768, 1100]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 900 },
      });
      const errors = [];
      page.on("pageerror", (x) => errors.push(x.message));
      page.on("request", (r) => {
        if (!/^(file:|blob:)/.test(r.url())) errors.push("network attempt");
      });
      await page.goto(pathToFileURL(file).href);
      await page
        .locator("#lines tr")
        .first()
        .waitFor({ state: "visible", timeout: 5000 });
      const views = await page.evaluate(() => {
        const $ = (id) => document.getElementById(id);
        const db = JSON.parse($("records").textContent);
        let hits = 0,
          misses = 0,
          views = 0;
        const change = (id, value) => {
          $(id).value = value;
          $(id).onchange();
        };
        $("more").open = true;
        for (const [i, c] of db.cases.entries()) {
          change("scenario", String(i));
          for (const [button, z] of [
            ["a", "63122"],
            ["b", "04524"],
          ]) {
            $(button).click();
            if ($(button).getAttribute("aria-pressed") !== "true")
              throw Error("zone");
            for (const v of ["decision", "size"]) {
              change("view", v);
              const rows = $("lines").querySelectorAll("tr");
              if (rows.length !== 8 || $("path").children.length !== 4)
                throw Error("layout");
              if (document.documentElement.scrollWidth > innerWidth)
                throw Error("overflow " + i);
              for (const [m, k] of Object.keys(db.totals).entries()) {
                const r = c.zones[z].lanes[k];
                const line = rows[m].lastChild.textContent;
                if (v === "decision") {
                  if (
                    line !==
                    (r.hit ? "표시 확인" : r.expected ? "놓침" : "표시 안 함")
                  )
                    throw Error("decision " + i + z + k);
                  if (r.hit) hits++;
                  else if (r.expected) misses++;
                  change("pick", k);
                  if (
                    !$("trace").textContent.includes(
                      r.ack ? "첫 표시" : "기록 없음",
                    )
                  )
                    throw Error("trace");
                } else if (line !== r.bytes.toLocaleString("ko-KR") + " B")
                  throw Error("bytes");
              }
              views++;
            }
          }
        }
        return [hits, misses, views];
      });
      assert.deepEqual(views, [66, 30, 48]);
      for (const id of ["csv", "download"]) {
        const ready = page.waitForEvent("download");
        await page.locator("#" + id).click();
        const dl = await ready;
        const bytes = fs.readFileSync(await dl.path());
        if (id === "download") {
          assert.equal(dl.suggestedFilename(), "OfferWatch-Runner.zip");
          assert.deepEqual(bytes, blob);
        } else {
          assert.equal(dl.suggestedFilename(), "expensive-04524.csv");
          assert.equal(bytes.toString(), data.cases[11].zones["04524"].csv);
        }
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log(
    "Runner · five widths, 240 tables, 960 decisions and 10 offline downloads verified",
  );
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
