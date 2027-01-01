"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");

const root = join(__dirname, "..");
const file = join(root, "docs", "catch-scout.ko.html");
const html = readFileSync(file, "utf8");
const kit = JSON.parse(
  Buffer.from(html.match(/data-kit="([a-zA-Z0-9+/=]+)"/)[1], "base64"),
).source;
const shop = require("../results/measured/catch-source-shop.json");
const header =
  "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at";
const filenames = {
  app: "OfferWatch-Source.pyz",
  guide: "START-SOURCE.ko.md",
  cart: "START-SOURCE-CART.ko.md",
  example: "Store.csv",
};
const bytes = (key) => Buffer.from(kit.downloads[key][1], "base64");
const stamp = (i) =>
  new Date(1700000000000 + 1000 * i).toISOString().replace(".000Z", "Z");
function csv(i, fee = 4000, stock = "in_stock") {
  const rows = [
    "JAR,WC-85123,95000 KRW,,,KR:::" + fee + " KRW," + stock + "," + stamp(i),
    "ART,WC-81124,12000 KRW,9500 KRW," +
      stamp(1) +
      "/" +
      stamp(6) +
      ",KR:::0 KRW,in_stock," +
      stamp(i),
  ];
  if (i % 2) rows.reverse();
  return [header, ...rows, ""].join(i % 2 ? "\r\n" : "\n");
}
const batch = [
  csv(0),
  csv(1, 7000),
  csv(2),
  csv(3),
  csv(4, 5000, "out_of_stock"),
  csv(7),
];
function python(code, input) {
  return execFileSync("python3", ["-B", "-S", "-c", code], {
    cwd: root,
    input,
  });
}
function publish(ordered) {
  return python(
    `
import json, sys, tempfile
from pathlib import Path
from tools.offerwatch_catch_source import publish
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp).resolve() / "Store.jsonl"
    for record in json.load(sys.stdin):
        publish("Store", path, record.encode("utf-8"))
    sys.stdout.buffer.write(path.read_bytes())
`,
    JSON.stringify(ordered),
  );
}

test("Source embeds the exact seller and buyer kit in an offline-only page", () => {
  assert.ok(html.includes("default-src 'none'; connect-src 'none';"));
  assert.doesNotMatch(
    html,
    /\b(innerHTML|Notification|localStorage|sessionStorage|indexedDB|eval|WebSocket|sendBeacon|XMLHttpRequest)\b|\bsrc="|\bfetch\s*\(/,
  );
  assert.deepEqual(
    Object.keys(kit.downloads).sort(),
    Object.keys(filenames).sort(),
  );
  for (const [key, name] of Object.entries(filenames)) {
    assert.equal(kit.downloads[key][0], name);
    assert.match(html, new RegExp('data-source="' + key + '"'));
  }
  assert.equal(bytes("app").length, kit.size);
  assert.equal(
    createHash("sha256").update(bytes("app")).digest("hex"),
    kit.sha,
  );
  const seller = readFileSync(
    join(root, "tools", "offerwatch_catch_source.py"),
  );
  assert.equal(
    createHash("sha256").update(seller).digest("hex"),
    shop.sources["tools.offerwatch_catch_source"],
  );
  assert.ok(bytes("app").includes(seller));
  for (const [key, stem] of [
    ["guide", "source"],
    ["cart", "source-cart"],
  ])
    assert.ok(
      bytes(key).equals(
        readFileSync(join(root, "pilot", "catch-" + stem + ".ko.md")),
      ),
    );
  const example = bytes("example").toString("utf8");
  assert.equal(example.split(/\r?\n/)[0], header);
  assert.equal(kit.samples[0], kit.downloads.example[1]);
  assert.deepEqual(
    kit.samples.map((x) =>
      Buffer.from(x, "base64").toString().trim().split("\n").slice(1),
    ),
    [4000, 7000, 4000].map((fee, i) => [
      "BOOK,WC-1,95000 KRW,,,KR:::" +
        fee +
        " KRW,in_stock,2026-01-01T00:0" +
        i +
        ":00Z",
      "PEN,WC-2,2000 KRW,,,KR:::0 KRW,in_stock,2026-01-01T00:0" + i + ":00Z",
    ]),
  );
});

// The table diagnoses final price eligibility only, before consent or checkout.
// Derive its reference independently from actual one-item carts, not the CSV.
function expected(steps) {
  const totals = Array.from({ length: 4 }, () => [0, 0, 0]);
  for (const sku of ["SKU0000", "SKU0001"]) {
    const carts = steps.map((s) => s.carts[sku][1]);
    const views = ["unit", "total"].flatMap((key) => {
      const [a, b, c] = carts.map((row) => row[key]);
      return [
        c <= 100000 && a > 100000,
        c <= 100000 && Math.max(a, b) > 100000,
      ];
    });
    const eligible = views[3];
    for (const [i, hit] of views.entries()) {
      if (hit || eligible) totals[i][eligible ? (hit ? 0 : 1) : 2]++;
    }
  }
  return totals;
}
test("Sixteen Woo cart traces distinguish matches, missed candidates and excess candidates", () => {
  const cases = Object.values(shop.cases);
  assert.equal(cases.length, 16);
  const sums = Array.from({ length: 4 }, () => [0, 0, 0]);
  for (const { steps } of cases) {
    assert.equal(steps.length, 3);
    for (const [i, row] of expected(steps).entries())
      for (const [j, num] of row.entries()) sums[i][j] += num;
  }
  assert.deepEqual(sums, [
    [8, 4, 2],
    [9, 3, 2],
    [9, 3, 0],
    [12, 0, 0],
  ]);
});

async function matrix(page) {
  assert.ok(await page.isVisible("#sourceComparison"));
  return page.locator("#sourceRows tr").evaluateAll((rows) =>
    rows.map((row) =>
      Array.from(row.cells)
        .slice(1)
        .map((cell) => Number(cell.textContent)),
    ),
  );
}

test(
  "Source fixture covers shipping, sale boundaries, unchanged confirmation and restock",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1" },
  () => {
    assert.ok(
      bytes("app").equals(
        python(
          "import sys; from optional.catch_kit import source_app; sys.stdout.buffer.write(source_app())",
        ),
      ),
    );

    const rows = publish(batch)
      .toString()
      .trimEnd()
      .split("\n")
      .map((row) => JSON.parse(row));
    assert.deepEqual(
      rows.map((row) => row[3]),
      [0, 1, 2, 3, 4, 7].map((i) => Date.parse(stamp(i)) / 1000),
    );
    assert.deepEqual(
      rows.map((row) => row[4][0]?.[1] ?? []),
      [
        [
          ["ART", 12000],
          ["JAR", 99000],
        ],
        [
          ["ART", 9500],
          ["JAR", 102000],
        ],
        [["JAR", 99000]],
        [],
        [["JAR", null]],
        [
          ["ART", 12000],
          ["JAR", 99000],
        ],
      ],
    );
  },
);

const upload = (data, i) => ({
  name: "private-merchant-" + i + ".csv",
  mimeType: "text/csv",
  buffer: Buffer.from(data),
});
const local = pathToFileURL(file).href;
async function download(page, selector, filename = "Store.jsonl") {
  const [item] = await Promise.all([
    page.waitForEvent("download"),
    page.locator(selector).first().click(),
  ]);
  assert.match(item.url(), /^blob:/);
  assert.equal(item.suggestedFilename(), filename);
  return readFileSync(await item.path());
}
async function give(page, items) {
  await page.setInputFiles("#inputs", items.map(upload));
}
async function compare(page, items, save = true) {
  // The browser receives files in reverse order with misleading filenames.
  await give(page, [...items].reverse());
  const got = publish(items);
  await page.waitForFunction(
    () =>
      !document.querySelector("#exportSource").disabled ||
      document.querySelector("#sourceSummary").className === "no",
  );
  assert.ok(
    await page.isEnabled("#exportSource"),
    await page.innerText("#sourceSummary"),
  );
  if (save) assert.deepEqual(await download(page, "#exportSource"), got);

  assert.equal(
    await page.textContent("#sourceHash"),
    "Store.jsonl · SHA-256 " + createHash("sha256").update(got).digest("hex"),
  );
  const format = new Intl.NumberFormat("ko-KR").format;
  const products = items[0].trim().split("\n").length - 1;
  assert.equal(
    await page.textContent("#sourceSummary b"),
    "내 파일 · 관측 " +
      items.length +
      "번 · 상품 " +
      format(products) +
      "개 · " +
      format(got.length) +
      " B",
  );
  assert.doesNotMatch(
    got.toString(),
    /WC-|private-merchant|KRW|observed_at|sourceCap|138415/,
  );
  return got;
}

test(
  "Source reads local Woo CSVs by observation time, keeps preferences private and clears failed uploads",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 50000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        acceptDownloads: true,
        locale: "ko-KR",
        timezoneId: "Asia/Seoul",
      });
      page.setDefaultTimeout(4500);
      const errors = [];
      page.on("request", (req) => {
        if (req.url() !== local && !req.url().startsWith("blob:"))
          errors.push(req.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (
          m.type() === "error" ||
          /private-merchant|WC-85123|138415/.test(m.text())
        )
          errors.push(m.text());
      });
      // Archive labels have second precision. Avoid dependence on the host's date.
      await page.clock.setFixedTime(new Date("2027-01-01T00:00:00Z"));
      await page.goto(local + "#source");
      assert.ok(await page.locator("#source").isVisible());
      assert.ok((await page.textContent("#appHash")).includes(kit.sha));
      for (const node of ["#sourceSummary", "#sourceDetail"])
        assert.equal(await page.getAttribute(node, "aria-live"), "polite");
      assert.equal(
        await page.locator("#inputs").evaluate((e) => e.multiple),
        true,
      );
      for (const [key, name] of Object.entries(filenames)) {
        const raw = await download(page, '[data-source="' + key + '"]', name);
        assert.ok(raw.equals(bytes(key)), key);
      }
      await page.click("#sampleSource");
      const sample = await download(page, "#exportSource");
      assert.deepEqual(
        sample,
        publish(kit.samples.map((x) => Buffer.from(x, "base64").toString())),
      );
      const initial = await page.innerText("#sourceSummary");
      assert.match(initial, /예시 · 관측 3번 · 상품 2개/);
      assert.deepEqual(await matrix(page), [
        [0, 1, 0],
        [0, 1, 0],
        [0, 1, 0],
        [1, 0, 0],
      ]);
      await compare(page, [bytes("example").toString()]);
      assert.ok(await page.isHidden("#sourceComparison"));
      for (const [name, { steps }] of Object.entries(shop.cases)) {
        await give(page, steps.map((s) => s.csv[1]).reverse());
        await page.waitForFunction(
          () => !document.querySelector("#exportSource").disabled,
        );
        assert.deepEqual(await matrix(page), expected(steps), name);
      }
      const raw = await compare(page, batch);
      const options = () =>
        page
          .locator("#sourceSku option")
          .evaluateAll((nodes) => nodes.map((n) => n.value).sort());
      assert.deepEqual(await options(), ["ART", "JAR"]);
      await page.selectOption("#sourceSku", "JAR");
      await page.fill("#sourceCap", "100000");
      const detail = await page.innerText("#sourceDetail");
      assert.match(
        detail,
        /99,000원 → 102,000원 → 99,000원 → 99,000원 → 품절 → 99,000원/,
      );
      assert.match(detail, /한도 진입 1회/);
      assert.doesNotMatch(detail, /WC-85123|private-merchant/);
      await page.fill("#sourceCap", "138415");
      assert.match(await page.innerText("#sourceDetail"), /한도 진입 0회/);
      await page.selectOption("#sourceSku", "ART");
      assert.match(await page.innerText("#sourceDetail"), /9,500/);
      assert.deepEqual(await download(page, "#exportSource"), raw);
      await page.fill("#sourceCap", "0");
      assert.match(await page.innerText("#sourceDetail"), /양의 정수/);
      assert.ok(await page.isHidden("#sourceComparison"));
      await page.fill("#sourceCap", "99000");
      for (const [list, hits] of [
        [[csv(0, 7000), csv(10800)], 1],
        [[csv(0, 7000), csv(10801)], 0],
        [[csv(0, 7000), csv(2, 4000, "out_of_stock"), csv(3)], 0],
      ]) {
        await compare(page, list, false);
        await page.selectOption("#sourceSku", "JAR");
        assert.ok(
          (await page.innerText("#sourceDetail")).includes(
            "한도 진입 " + hits + "회",
          ),
        );
        const values = await matrix(page);
        assert.deepEqual(
          values[2],
          list.length === 3 ? [0, 0, 1] : [hits, 0, 0],
        );
        assert.deepEqual(values[3], [hits, 0, 0]);
      }
      const roster = (count) =>
        [
          header,
          ...Array.from(
            { length: count },
            (_, i) =>
              "SKU" +
              i +
              ",WC-" +
              (i + 1) +
              ",1 KRW,,,KR:::0 KRW,in_stock," +
              stamp(0),
          ),
          "",
        ].join("\n");
      await compare(page, [roster(2000)], false);
      await compare(
        page,
        Array.from({ length: 32 }, (_, i) => csv(i + 8)),
      );
      for (const width of [320, 390, 768, 980, 1440]) {
        await page.setViewportSize({ width, height: 840 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      const base = csv(0);
      for (const [label, invalid] of Object.entries({
        empty: [""],
        rows: [roster(2001)],
        emptyRoster: [header + "\n"],
        malformed: [Buffer.from([0xff, 0xfe])],
        header: [base.replace("mpn", "other")],
        missing: [base, csv(2).split("\n").slice(0, 2).join("\n") + "\n"],
        changedIdentity: [base, csv(2).replace("WC-85123", "WC-85124")],
        badMpn: [base.replace("WC-85123", "WC-0")],
        duplicateMpn: [base.replace("WC-85123", "WC-81124")],
        lower: [base.replace("JAR", "Jar")],
        duplicate: [base.replace("ART", "JAR")],
        conflict: [base, csv(0, 6000)],
        identicalSecond: [base, base],
        mixedTimes: [base.replace(stamp(0), stamp(9))],
        invalidDate: [base.replaceAll(stamp(0), "2023-02-29T00:00:00Z")],
        future: [base.replaceAll(stamp(0), "2099-01-01T00:00:00Z")],
        missingUtc: [base.replaceAll(stamp(0), stamp(0).slice(0, -1))],
        missingPrice: [base.replace("95000 KRW", "")],
        invalidShipping: [base.replace("KR:::4000", "US:::4000")],
        fractional: [base.replace("4000 KRW", "4000.50 KRW")],
        overflow: [base.replace("95000 KRW", "999999999999 KRW")],
        invalidSale: [base.replace(",9500 KRW", ",12000 KRW")],
        saleEnd: [csv(6)],
        stock: [base.replace("in_stock", "unknown")],
        tooMany: Array.from({ length: 33 }, (_, i) => csv(i + 8)),
      })) {
        await page.click("#sampleSource");
        await page.waitForFunction(
          () => !document.querySelector("#exportSource").disabled,
        );
        await give(page, invalid);
        await page.waitForFunction(() =>
          document.querySelector("#sourceSummary").textContent.includes("보류"),
        );
        assert.ok(await page.isDisabled("#exportSource"), label);
        assert.ok(await page.isHidden("#sourceComparison"), label);
        assert.equal(await page.textContent("#sourceHash"), "", label);
        assert.deepEqual(await options(), [], label);
        const summary = await page.innerText("#sourceSummary");
        assert.notEqual(summary, initial, label);
        assert.doesNotMatch(
          summary,
          /WC-|private-merchant|JAR|<script/i,
          label,
        );
        assert.equal(await page.textContent("#sourceDetail"), "", label);
      }
      // Finish an older file read only after the user has returned to the demo.
      await page.evaluate(() => {
        const original = File.prototype.arrayBuffer;
        File.prototype.arrayBuffer = function () {
          File.prototype.arrayBuffer = original;
          return new Promise((resolve) => {
            window.resumeOlderFile = async () =>
              resolve(await original.call(this));
          });
        };
      });
      await give(page, [base]);
      await page.waitForFunction(() => !!window.resumeOlderFile);
      assert.ok(await page.isDisabled("#exportSource"));
      await page.click("#sampleSource");
      await page.waitForFunction(
        () => !document.querySelector("#exportSource").disabled,
      );
      await page.evaluate(() => window.resumeOlderFile());
      assert.equal(await page.inputValue("#inputs"), "");
      assert.equal(await page.innerText("#sourceSummary"), initial);
      assert.deepEqual(await download(page, "#exportSource"), sample);
      assert.deepEqual(
        await page.evaluate(() => [localStorage.length, sessionStorage.length]),
        [0, 0],
      );
      assert.deepEqual(await page.context().cookies(), []);
      assert.equal(page.url(), local + "#source");
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
