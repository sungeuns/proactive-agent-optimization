"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "..");
const file = path.join(
  root,
  "docs/lantern-latch-pulse-gap-window-priority.ko.html",
);
const reader = path.join(
  root,
  "tools/lantern_latch_pulse_gap_window_witness.cjs",
);
const w = require(reader);
const f = require("../tools/lantern_latch_pulse_gap_window_witness_feed.js");

test("all short price paths, inclusive second cutoff and every cap", () => {
  let n = 0;
  const grid = [1, 10800, 10801, 10802, 21599, 21600];
  // Enumerate every subset of four intermediate observations and every
  // assignment of prices. Derive expected answers from point predicates.
  for (let mask = 0; mask < 16; mask++) {
    const times = grid.filter((_, i) => !i || i === 5 || mask & (1 << (i - 1)));
    for (let p = 0; p < 4 ** times.length; p++) {
      const prices = times.map((_, i) => 1 + ((p >> (2 * i)) & 3));
      const row = w.summarize("A", times, prices);
      const csv = w.encode([row]);
      for (let cap = 1; cap <= 5; cap++) {
        const any = prices.slice(0, -1).some((x) => x > cap);
        const observed = prices
          .slice(0, -1)
          .some((x, j) => x > cap && times.at(-1) + 1 - times[j] <= 10800);
        const below = prices.at(-1) <= cap;
        const state = !below
          ? "above"
          : observed
            ? "recent"
            : any
              ? "age_unknown"
              : "unobserved";
        assert.deepEqual(
          w.review(csv, "A", times[0], times.at(-1), prices[0], cap),
          {
            state,
            hidden: below && any && prices[0] <= cap,
            may_display: false,
            scheduled: false,
            sent: false,
          },
        );
        n++;
      }
    }
  }
  assert.equal(n, 50000);
});

test("never infer a price increase from a lost discount column or incompatible timing", () => {
  const sale =
    "id,price,sale_price,shipping,availability\nBOOK,102000 KRW,99000 KRW,KR:::0 KRW,in_stock\n";
  const missing =
    "id,price,shipping,availability\nBOOK,102000 KRW,KR:::0 KRW,in_stock\n";
  const path = f.example().map((row) => ({ ...row, text: sale }));
  const original = f.inspect(path);
  assert.equal(w.evaluate(original.valid[0].row, 100000).state, "unobserved");
  path[2].text = missing;
  assert.throws(() => f.inspect(path), /할인가/);
  path[2].text = sale.replace("99000 KRW", "");
  assert.equal(
    w.evaluate(f.inspect(path).valid[0].row, 100000).state,
    "recent",
  );
  path[2].text = sale
    .replace("availability", "availability,sale_price_effective_date")
    .replace("in_stock", "in_stock,");
  assert.throws(() => f.inspect(path), /적용 기간/);
  path[2].text = sale
    .replace("availability", "availability,observed_at")
    .replace("in_stock", "in_stock,2025-01-01T06:10:00Z");
  assert.throws(() => f.inspect(path), /관측 시각/);
  const a = w.summarize("A", [100, 21600], [5, 5]);
  const b = w.summarize("B", [100, 20000, 21600], [5, 8, 5]);
  assert.throws(() => w.encode([a, b]));
  assert.throws(() => w.encode([{ ...b, start: 10800, peak: 9 }]));
  const records = Array.from({ length: 32 }, (_, i) => ({
    ...b,
    id: "B" + i,
    at: b.at + i,
  }));
  assert.throws(() => w.encode(records));
  assert.equal(w.parse(w.encode(records.slice(0, 31))).length, 31);
  records[1].peak = 9;
  assert.throws(() => w.encode(records.slice(0, 31)));
});

test("older absolute peak and latest quote alone each miss evidence", () => {
  const r = w.summarize(
    "A",
    [1, 500, 10801, 15000, 21599, 21600],
    [4, 9, 7, 6, 4, 4],
  );
  assert.equal(r.peak, 9);
  assert.equal(r.at, 10801);
  assert.equal(w.evaluate(r, 5).state, "recent");
  assert.equal(w.evaluate(r, 7).state, "age_unknown");
  assert.equal(w.evaluate(r, 9).state, "unobserved");
  const x = w.summarize("A", [1, 21600], [4, 4]);
  assert.equal(x.recent, 0);
  assert.equal(w.evaluate(x, 5).state, "unobserved");
});

test("never accept invalid times, prices, mismatched store cursors or duplicate rows", () => {
  const r = w.summarize("A", [11, 20000, 21600], [5, 8, 5]);
  const csv = w.encode([r]);
  for (const ts of [
    [1, 3, 3],
    [1, 3, 2],
    [1, 6, 5, 6],
    [1, 4, 4, 5],
    [0, 2],
    [-1, 5],
    [1, 2.1],
    [],
    [1],
    Array.from({ length: 34 }, (_, i) => i + 1),
  ])
    assert.throws(() =>
      w.summarize(
        "A",
        ts,
        ts.map(() => 2),
      ),
    );
  for (const bad of [1e12, 0, -0, NaN, false, 1.2, "5", Infinity]) {
    assert.throws(() => w.evaluate(r, bad));
    assert.throws(() => w.summarize("A", [1, 2], [1, bad]));
  }
  for (const changes of [
    { id: "=bad" },
    { id: "a\tb" },
    { peak: 4 },
    { peak: 7 },
    { recent: 0 },
    { at: 10800 },
    { at: 21600 },
    { at: 1 },
    { last: null },
    { start: 21600 },
  ])
    assert.throws(() => w.encode([{ ...r, ...changes }]));
  for (const other of [
    { id: "a" },
    { id: "B", start: 10 },
    { id: "B", end: 21601 },
  ])
    assert.throws(() => w.encode([r, { ...r, ...other }]));
  for (const data of [
    csv.slice(0, -1),
    csv.replace("11", "011"),
    csv.replace("20000", "2e4"),
    csv.replace("first", "FIRST"),
    csv + csv.split("\n")[1] + "\n",
    "\0" + csv,
    "Z".repeat(524289),
  ])
    assert.throws(() => w.parse(data));
  for (const args of [
    ["a", 11, 21600, 5],
    ["A", 1, 21600, 5],
    ["A", 11, 21601, 5],
    ["A", 11, 21600, 4],
  ])
    assert.throws(() => w.review(csv, ...args, 5));
});

test("actual times drive ordering, never file metadata or a sale schedule", () => {
  const [a, b, c, d] = f.example();
  const demo = f.inspect([c, a, d, b]);
  assert.deepEqual(demo, f.inspect([a, b, c, d]));
  assert.deepEqual(
    demo.valid.map((p) => w.evaluate(p.row, 100000).state),
    ["recent", "age_unknown", "unobserved"],
  );
  const timed = (stamp, name = "a.tsv", extra = "") => ({
    name,
    text:
      "\uFEFFid\tprice\tshipping\tavailability\tobserved_at\ttitle\nA\t9000 KRW\tKR:::0 KRW\tin_stock\t" +
      stamp +
      '\t"가\n나"\n' +
      extra,
  });
  const t = timed("2025-01-01T12:00:00+09:00");
  const u = timed("2025-01-01T09:00:00Z");
  assert.deepEqual(f.inspect([u, t]).times, [1735700400, 1735722000]);
  assert.throws(() => f.inspect([t, t]));
  assert.throws(() => f.inspect([t, timed("2025-01-01T03:00:00Z")]));
  assert.throws(() => f.inspect([t, { ...u, name: a.name }]));
  assert.throws(() =>
    f.inspect([
      t,
      timed(
        "2025-01-01T03:05:00Z",
        "z.tsv",
        "B\t10000 KRW\tKR:::0 KRW\tin_stock\t2025-01-01T15:00:00Z\tC",
      ),
    ]),
  );
  assert.throws(() => f.inspect([u, t], 1735721999));
  assert.throws(() => f.inspect([a, { ...b, name: "20250230T000000Z.csv" }]));
  assert.throws(() => f.inspect([a, { ...b, name: "other.csv" }]));
  assert.throws(() => f.inspect([a]));
  assert.throws(() => f.inspect(Array(34).fill(a)));
  assert.throws(() =>
    f.inspect([a, { name: b.name, text: " ".repeat(4194305) }]),
  );
  for (const book of [
    (t) => t.replace("in_stock", "out_of_stock"),
    (t) => t.replace("3000 KRW", "3001 KRW"),
    (t) => t.replace("BOOK", "book"),
    (t) => t.replace(/BOOK[^\n]*\n/, ""),
    (t) => t + "book,96000 KRW,KR:::3000 KRW,in_stock\n",
  ]) {
    const result = f.inspect([a, { ...c, text: book(c.text) }, d]);
    assert.equal(result.held.length, 1);
    assert.deepEqual(
      result.valid.map((p) => p.row.id),
      ["MUG", "TEA"],
    );
  }
});

test(
  "offline browser, real downloads and independent agent review",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 60000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(5000);
      const errors = [];
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      const $ = (id) => page.locator("#snap" + id);
      await page.goto(pathToFileURL(file).href + "#snapshots");
      assert.match(await $("Verdict").textContent(), /재진입/);
      await $("Item").selectOption("MUG");
      assert.match(await $("Verdict").textContent(), /불확실/);
      await $("Item").selectOption("TEA");
      assert.match(await $("Verdict").textContent(), /부족/);
      await $("Cap").fill("9900");
      assert.match(await $("Verdict").textContent(), /넘었습니다/);
      await $("Cap").fill("0");
      assert.equal(await $("Verdict").textContent(), "");
      const download = async (id, name) => {
        const wait = page.waitForEvent("download");
        await $(id).press("Enter");
        const file = await wait;
        assert.equal(file.suggestedFilename(), name);
        const bytes = fs.readFileSync(await file.path());
        await file.delete();
        return bytes;
      };
      const load = (sheets) =>
        $("Files").setInputFiles(
          sheets.map(({ name, text }) => ({
            name,
            buffer: Buffer.from(text),
            mimeType: "text/csv",
          })),
        );
      const sample = f.example();
      const snap = await download("Examples", "price-sheets.zip");
      const extracted = JSON.parse(
        execFileSync(
          "python3",
          [
            "-B",
            "-c",
            "import sys,zipfile,io,json; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()));print(json.dumps([dict(name=k,text=z.read(k).decode()) for k in z.namelist()]))",
          ],
          { input: snap },
        ),
      );
      assert.deepEqual(extracted, sample);
      await load(extracted.reverse());
      await $("Result").waitFor({ state: "visible" });
      assert.equal(await $("Cap").inputValue(), "99000");
      assert.match(await $("Verdict").textContent(), /재진입/);
      const receipt = await download("Export", "observations.csv");
      await $("Cap").fill("100123");
      await $("Item").selectOption("TEA");
      assert.deepEqual(await download("Export", "observations.csv"), receipt);
      assert.ok(!receipt.includes("100123"));
      assert.deepEqual(
        await download("Reader", "witness.cjs"),
        fs.readFileSync(reader),
      );
      assert.equal(
        w.review(
          receipt.toString(),
          "BOOK",
          1735700400,
          1735722000,
          99000,
          100000,
        ).state,
        "recent",
      );
      await load([sample[0], sample[0]]);
      await $("Status").filter({ hasText: "같은 시각" }).waitFor();
      assert.ok(await $("Result").isHidden());
      assert.ok(await $("Export").isDisabled());
      await page.evaluate(() => {
        const input = document.querySelector("#snapFiles");
        input.files[0].arrayBuffer = () =>
          new Promise((resolve) => {
            window.finishRead = resolve;
          });
        input.dispatchEvent(new Event("change"));
        document.querySelector("#snapDemo").click();
        window.finishRead(new ArrayBuffer(0));
      });
      await page
        .locator("details")
        .evaluateAll((nodes) => nodes.forEach((n) => (n.open = true)));
      assert.match(await $("Status").textContent(), /^예시/);
      assert.match(await $("Evidence").textContent(), /7,614/);
      const bundle = await download("Convert", "Band-to-Priority.zip");
      const pair = JSON.parse(
        execFileSync(
          "python3",
          [
            "-B",
            "-c",
            [
              "import sys,tempfile,zipfile,io,json,subprocess",
              "with tempfile.TemporaryDirectory() as tmp:",
              " z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))",
              " assert set(z.namelist())=={'Band-to-Priority.pyz','opening.csv','closing.csv','changes.csv'}",
              " z.extractall(tmp)",
              " out=subprocess.check_output([sys.executable,'-I','-B','-S','Band-to-Priority.pyz','14','opening.csv','changes.csv','closing.csv'],cwd=tmp)",
              " pair=zipfile.ZipFile(io.BytesIO(out))",
              " print(json.dumps([pair.read(k+'.csv').decode() for k in ['catalog','applied']]))",
            ].join("\n"),
          ],
          { input: bundle },
        ),
      );
      for (const [i, id] of ["catalog", "applied"].entries())
        await page.locator("#" + id).setInputFiles({
          name: id + ".csv",
          mimeType: "text/csv",
          buffer: Buffer.from(pair[i]),
        });
      await page.locator("#load").press("Enter");
      await page.locator("#results").waitFor({ state: "visible" });
      assert.equal(await page.locator("#sku").inputValue(), "P0000");
      assert.equal(await page.locator("#extra").textContent(), "0");
      for (const width of [320, 375, 600, 768, 1280]) {
        await page.setViewportSize({ width, height: 860 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
