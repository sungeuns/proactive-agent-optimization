"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const uri = require("node:url").pathToFileURL(
  path.join(__dirname, "..", "docs", "renew-calendar.ko.html"),
).href;
const D = 86400000,
  start = 1767225600000,
  header = "sku,from_ms,to_ms,regular,unit";
const at = (day) => start + day * D;
const record = (day, price, sku = "PEN", normal = 120000) =>
  [sku, at(day), at(day) + 100, normal, price].join(",");
const text = (...rows) => [header, ...rows].join("\n");
const number = (s) => Number(s.replaceAll(",", ""));
async function packet(page) {
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#pack").click(),
  ]);
  assert.equal(file.suggestedFilename(), "OfferWatch-public-prices.json");
  return require("node:fs").readFileSync(await file.path());
}

// Keep the page standalone. The repository can also compare it to the agent's replay.
async function comparePython(page, python) {
  const fixture = String.raw`
import json
import random
from tools.offerwatch_renew_calendar import compare, pack, DAY, HEADER

rng = random.Random(820236)
cases = []
for i in range(128):
    start = 1767225600000
    review = start + rng.choice([1, 2, 3, 15, 60]) * DAY + rng.choice([-1, 0, 1])
    end = rng.randrange(start + 101, review)
    middle = {rng.randrange(start + 101, review - 100) for _ in range(i % 22)}
    skus = ["test." + str(j) for j in range(rng.randint(1, 12))]
    rows = [HEADER]
    for t in [start, *sorted(middle), review]:
        rng.shuffle(skus)
        for sku in skus:
            regular = rng.choice([500, 750, 1500])
            unit = regular if rng.random() < 0.3 else rng.randrange(50, regular)
            rows.append(f"{sku},{t},{t + 100},{regular},{unit}")
    csv = "\n".join(rows)
    methods = compare(csv.encode(), end, review)["methods"]
    keys = {"pair": "two", "current": "current", "thirds": "thirds", "full": "all"}
    metrics = ("hit", "missed", "outside", "total_reads")
    expected = {k: [methods[name][m] for m in metrics] for k, name in keys.items()}
    cases.append(dict(csv=csv, end=end, review=review, expected=expected, payload=pack(csv.encode()).decode()))
print(json.dumps(cases))
`;
  const cases = JSON.parse(
    require("node:child_process").execFileSync(python, ["-B", "-c", fixture], {
      cwd: path.resolve(__dirname, ".."),
      maxBuffer: 8 * 1024 * 1024,
    }),
  );
  assert.equal(cases.length, 128);
  for (const data of cases) {
    const actual = await page.evaluate(({ csv, end, review, expected }) => {
      const byID = (id) => document.getElementById(id);
      byID("end_ms").value = end;
      byID("review_ms").value = review;
      byID("csv").value = csv;
      byID("form").requestSubmit();
      if (byID("results").hidden) throw Error(byID("message").textContent);
      return Object.fromEntries(
        Object.keys(expected).map((id) => [
          id,
          Array.from(byID(id).querySelectorAll("td"), (td) =>
            Number(td.textContent.replaceAll(",", "")),
          ),
        ]),
      );
    }, data);
    assert.deepEqual(actual, data.expected);
    // Inspect the exact Blob in memory for bulk parity, avoiding a burst of 128 downloads.
    // Separate live downloads above and below test the browser's file handoff.
    const text = await page.evaluate(async () => {
      const create = URL.createObjectURL,
        activate = HTMLAnchorElement.prototype.click;
      let content;
      try {
        URL.createObjectURL = (blob) => {
          content = blob;
          return create(blob);
        };
        HTMLAnchorElement.prototype.click = () => {};
        document.getElementById("pack").click();
        return await content.text();
      } finally {
        URL.createObjectURL = create;
        HTMLAnchorElement.prototype.click = activate;
      }
    });
    assert.equal(text, data.payload);
  }
  console.log(
    "PASS Python and browser agree on 128 seeded histories, 4 methods, 4 metrics and 128 public JSON blobs",
  );
}

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (q) => requests.push(q.url()));
    page.setDefaultTimeout(4000);
    await page.goto(uri);
    const id = (k) => page.locator("#" + k),
      values = async (k) =>
        (await id(k).locator("td").allTextContents()).map(number);
    const sampleA = await id("csv").inputValue();
    assert.equal(await id("end_ms").inputValue(), String(at(2)));
    assert.equal(await id("review_ms").inputValue(), String(at(10)));
    assert.deepEqual(await values("pair"), [2, 1, 0, 16]);
    assert.match(await id("insight").innerText(), /CUP.*95,000.*120,000/);
    assert.deepEqual(await values("thirds"), [1, 2, 0, 16]);
    assert.deepEqual(await values("current"), [3, 0, 1, 8]);
    assert.deepEqual(await values("full"), [3, 0, 0, 32]);
    const fits = async (width) => {
      await page.setViewportSize({ width, height: 1080 });
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
    };
    for (const width of [
      320, 360, 390, 425, 570, 640, 641, 780, 920, 1010, 1390,
    ]) {
      await fits(width);
      if (process.env.RENEW_SCREEN && [320, 390, 1010].includes(width))
        await page.screenshot({
          path: process.env.RENEW_SCREEN + width + ".png",
          fullPage: true,
        });
    }
    await id("seller").locator("summary").click();
    for (const width of [320, 390, 1010]) await fits(width);
    const expectedA = [
      at(10),
      at(10) + 100,
      [
        ["BAG", 120000, 95000],
        ["BOX", 120000, 95000, at(9), at(9) + 100, 120000],
        ["CUP", 120000, 95000, at(5), at(5) + 100, 120000],
        ["PEN", 120000, 95000, at(3), at(3) + 100, 120000],
      ],
    ];
    assert.deepEqual(
      await packet(page),
      Buffer.from(JSON.stringify(expectedA)),
    );
    assert.match(await id("packed").innerText(), /상품 4개/);
    await id("shift").click();
    assert.equal(await id("packed").textContent(), "");
    assert.deepEqual(JSON.parse(await packet(page))[2][2], [
      "CUP",
      110000,
      95000,
      at(8),
      at(8) + 100,
      90000,
    ]);
    assert.deepEqual(await values("pair"), [2, 1, 1, 16]);
    assert.match(
      await id("insight").innerText(),
      /CUP.*95,000.*120,000.*90,000/,
    );
    assert.deepEqual(await values("full"), [3, 0, 0, 32]);
    assert.equal(await id("shift").getAttribute("aria-pressed"), "true");
    await id("current").locator("td").first().click();
    assert.match(await id("verdict").innerText(), /현재 할인 전부/);
    await id("current").locator("input").focus();
    await page.keyboard.press("ArrowDown");
    assert.match(await id("verdict").innerText(), /모든 가격표/);
    assert.equal(await id("grid").locator("tbody .read").count(), 32);
    await id("brief").click();
    assert.equal(await id("csv").inputValue(), sampleA);
    await id("input").locator("summary").click();
    assert.equal(await id("end_date").inputValue(), "2026-01-03T00:00");
    for (const width of [320, 390, 640, 641, 1010]) {
      await fits(width);
      if (process.env.RENEW_SCREEN && [390, 1010].includes(width))
        await page.screenshot({
          path: process.env.RENEW_SCREEN + "input" + width + ".png",
          fullPage: true,
        });
    }
    const fill = async (data, end = at(2), review = at(10)) => {
      await id("end_ms").fill(String(end));
      await id("review_ms").fill(String(review));
      // Assign oversized fixtures through the same input event without typing thousands of rows.
      if (data.length > 10000) {
        await id("csv").evaluate((node, value) => {
          node.value = value;
          node.dispatchEvent(new Event("input"));
        }, data);
      } else await id("csv").fill(data);
      assert.equal(await id("results").isVisible(), false);
      await id("run").click();
    };
    await id("end_date").fill("2026-01-03T00:00:00.001");
    assert.equal(await id("end_ms").inputValue(), String(at(2) + 1));
    await id("run").click();
    assert.deepEqual(await values("pair"), [2, 1, 0, 16]);
    // Exact-threshold reads, missing probes, duplicate slots and changing reference prices.
    const begin = record(0, 95000),
      final = record(10, 95000),
      middle = record(3, 120000);
    await fill(text(begin, final));
    assert.deepEqual(await values("pair"), [0, 0, 0, 2]);
    assert.deepEqual(await values("current"), [0, 0, 1, 2]);
    for (const day of [0.75, 1]) {
      await fill(
        text(begin, record(0.5, 120000), record(day, 95000)),
        at(0.25),
        at(day),
      );
      assert.deepEqual(await values("pair"), [0, 1, 0, 2]);
      assert.deepEqual(await values("thirds"), [1, 0, 0, 3]);
    }
    await fill(text(begin, middle, final));
    assert.deepEqual(await values("pair"), [1, 0, 0, 3]);
    assert.deepEqual(await values("thirds"), [0, 1, 0, 2]);
    await fill(text(begin, record(9, 120000), final));
    assert.deepEqual(await values("pair"), [1, 0, 0, 3]);
    assert.deepEqual(await values("thirds"), [1, 0, 0, 3]);
    await fill(text(begin, middle, record(9, 90000, "PEN", 90000), final));
    assert.deepEqual(await values("pair"), [0, 0, 0, 4]);
    await fill(text(begin, middle, record(8, 90000, "PEN", 90000), final));
    assert.deepEqual(await values("pair"), [0, 0, 1, 3]);
    await fill(text(record(0, 120000), middle, final));
    assert.deepEqual(await values("pair"), [0, 0, 0, 0]);
    assert.match(await id("verdict").innerText(), /등록한 상품이 없습니다/);
    await fill(text(begin, middle, record(10, 120000)));
    assert.deepEqual(await values("pair"), [0, 0, 0, 3]);
    // Read the same valid rectangular price histories in two orders per snapshot.
    const many = Array.from(
      { length: 25 },
      (_, i) => "A".repeat(57) + String(i).padStart(7, "0"),
    );
    const rows = Array.from({ length: 11 }, (_, i) =>
      many.map((k) => record(i, i === 7 ? 120000 : 90000, k)),
    );
    rows[3].reverse();
    await fill(text(...rows.flat()));
    assert.deepEqual(await values("pair"), [0, 25, 0, 100]);
    assert.deepEqual(await values("thirds"), [25, 0, 0, 100]);
    assert.deepEqual(await values("full"), [25, 0, 0, 275]);
    await fits(320);
    await id("next").click();
    assert.match(await id("page").innerText(), /9–11/);
    await id("prev").click();
    assert.match(await id("page").innerText(), /1–8/);
    await fits(1010);
    const bad = [
      [""],
      ["sku,from_ms,to_ms,regular"],
      [text(begin)],
      [text(begin, begin, final)],
      [text(begin, middle, record(2, 120000), final)],
      [text(begin, record(0, 95000, "CUP"), final)],
      [text(begin, record(10, 95000, "BAG"))],
      [
        text(
          begin,
          "PEN," + (start + 100) + "," + (start + 101) + ",1,1",
          final,
        ),
      ],
      [text(begin, record(11, 120000), record(12, 95000))],
      [
        text(
          begin,
          "PEN," + (at(10) - 1) + "," + at(10) + ",1,1",
          record(11, 95000),
        ),
      ],
      [text(begin, record(9, 95000))],
      [text(begin, record(3, 150000), final)],
      [text(begin, record(3, 0), final)],
      [text(begin, record(3, "01"), final)],
      [text(begin, record(3, 95000, "<svg>"), final)],
      [text(begin, record(3, 95000, "A".repeat(65)), final)],
      [text(begin, record(3, 95000, "PEN", 4102444800001), final)],
      [text(begin, final), start + 100],
      [text(begin, final), at(10)],
      [text(begin, final), "1e3"],
      [text(begin, final), at(2), "4102444800001"],
      [text(begin, final), at(2), "17680896000000"],
      [
        text(
          ...Array.from({ length: 101 }, (_, i) => record(0, 1, String(i))),
          final,
        ),
      ],
      [text(...Array.from({ length: 5001 }, (_, i) => record(i, 1)))],
    ];
    for (const args of bad) {
      await fill(...args);
      assert(await id("results").isHidden());
      assert.notEqual(await id("message").innerText(), "");
    }
    const upload = async (buffer) => {
      await id("file").setInputFiles({
        name: "sample.csv",
        mimeType: "text/csv",
        buffer,
      });
      await page.waitForFunction(
        () => !document.querySelector("#run").disabled,
      );
    };
    await upload(
      Buffer.from("\uFEFF" + sampleA.replaceAll("\n", "\r\n") + "\r\n"),
    );
    await id("run").click();
    assert.deepEqual(await values("pair"), [2, 1, 0, 16]);
    await upload(Buffer.from([0xff]));
    assert.match(await id("message").innerText(), /UTF-8/);
    assert(await id("results").isHidden());
    await upload(Buffer.alloc(512 * 1024 + 1));
    assert.match(await id("message").innerText(), /512 KiB/);
    await upload(Buffer.from(sampleA.replaceAll("\n", "\r")));
    assert.match(await id("message").innerText(), /CRLF/);
    await page.evaluate(() => {
      File.prototype.arrayBuffer = () =>
        new Promise((resolve) => {
          window.resolveUpload = resolve;
        });
    });
    await id("file").setInputFiles({
      name: "slow.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(sampleA),
    });
    assert(await id("run").isDisabled());
    assert(await id("pack").isDisabled());
    await id("clear").click();
    await page.evaluate(() =>
      window.resolveUpload(new TextEncoder().encode("stale").buffer),
    );
    assert.equal(await id("grid").textContent(), "");
    assert.equal(await id("insight").textContent(), "");
    for (const k of [
      "csv",
      "file",
      "review_ms",
      "end_ms",
      "end_date",
      "review_date",
    ])
      assert.equal(await id(k).inputValue(), "");
    // No schedule or enrollment is required to export all items, even those now at regular price.
    const names = ["b", "_", "A", "a", "X", "9", ".", "-"];
    const raw = text(
      ...names.map((k) => record(0, 120000, k)),
      ...names.map((k) => record(1, k === "a" ? 120000 : 95000, k)),
    );
    await id("csv").fill(raw);
    const exported = JSON.parse(await packet(page));
    assert.deepEqual(
      exported[2].map((r) => r[0]),
      ["-", ".", "9", "A", "X", "_", "a", "b"],
    );
    assert.deepEqual(exported[2][6], ["a", 120000, 120000]);
    assert.deepEqual(exported[2][7], [
      "b",
      120000,
      95000,
      at(0),
      at(0) + 100,
      120000,
    ]);
    await id("csv").fill(text(begin, begin, final));
    assert.equal(await id("packed").textContent(), "");
    await id("pack").click();
    assert.match(await id("packed").innerText(), /두 번/);
    await id("brief").click();
    assert.deepEqual(await values("pair"), [2, 1, 0, 16]);
    if (process.env.RENEW_PYTHON)
      await comparePython(page, process.env.RENEW_PYTHON);
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [uri]);
    console.log(
      "PASS offline renewal calendar, 11 widths, keyboard, examples, clock boundaries, complete panels, CSV upload and " +
        bad.length +
        " invalid inputs",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
