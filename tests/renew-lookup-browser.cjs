"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const cwd = path.resolve(__dirname, "..");
const local = pathToFileURL(path.join(cwd, "docs/renew-lookup.ko.html")).href;
const python = process.env.RENEW_PYTHON || "python3";
const header = "sku,from_ms,to_ms,regular,unit";
const methods = ["scan", "round", "changes", "index", "full", "seller"];

function replay(demos) {
  const code = String.raw`
import json,sys,random
from tools.offerwatch_renew_calendar import HEADER, pack
from tools.offerwatch_renew_lookup import compare
rng=random.Random(290121)
cases=[]
def trial(text,slots,reads):
    raw=text.encode()
    cases.append([text,slots,reads,compare(raw,slots=slots,reads=reads),pack(raw).decode()])
for example in json.load(sys.stdin):
    trial(example,4,16)
    trial(example,1,0)
    trial(example,10,5000)
for i in range(128):
    skus=["a","A","__proto__","a-","_","12","2","10","constructor","a.1","a0","A-"][:1+i%12]
    rows=[HEADER]
    for t in range(2+i%23):
        rng.shuffle(skus)
        for key in skus:
            regular=rng.choice([20,40,60,100])
            unit=rng.choice([10,10,20,regular])
            rows.append(f"{key},{t*3+1},{t*3+2},{regular},{unit}")
    trial("\n".join(rows),rng.randint(1,10),rng.randint(0,36))
for n in [1,100]:
    rows=[HEADER]
    for t in range(1,5000//n+1):
        for i in range(n):
            rows.append(f"{i:03d},{t},{t},100,50")
    trial("\n".join(rows),1,5000)
print(json.dumps(cases))
`;
  return JSON.parse(
    execFileSync(python, ["-B", "-c", code], {
      cwd,
      input: JSON.stringify(demos),
      maxBuffer: 8 * 1024 * 1024,
    }),
  );
}
async function download(page, id, expected) {
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#" + id).click(),
  ]);
  assert.equal(file.suggestedFilename(), expected);
  return fs.readFileSync(await file.path(), "utf8");
}
async function compare(page, cases) {
  for (const [csv, slots, reads, result, expected] of cases) {
    const actual = await page.evaluate(
      async ({ csv, slots, reads, methods }) => {
        const by = (id) => document.getElementById(id);
        by("slots").value = slots;
        by("reads").value = reads;
        by("csv").value = csv;
        by("form").requestSubmit();
        if (by("data").hidden || by("detail").hidden)
          throw Error(by("message").textContent + by("invalid").textContent);
        const nums = (id) =>
          by(id)
            .textContent.replaceAll(",", "")
            .match(/[0-9]+/g)
            .map(Number);
        const answer = {
          products: nums("stats")[0],
          active: nums("pool")[0],
          eligible: nums("pool")[1],
        };
        for (const mode of methods) {
          const tr = by(mode);
          tr.querySelector("input").click();
          const list = (id) =>
            by(id).textContent === "없음" ? [] : by(id).textContent.split(", ");
          let keys = [];
          let sum = 0;
          for (;;) {
            for (const row of by("log").tBodies[0].rows) {
              if (row.classList.contains("good"))
                keys.push(row.cells[0].textContent);
              sum += Number(row.cells[2].textContent.replaceAll(",", ""));
            }
            if (by("paging").hidden || by("next").disabled) break;
            by("next").click();
          }
          answer[mode] = {
            check: list("chosen"),
            missing: list("missing"),
            added: list("added"),
            sum,
            count: tr.querySelector("strong").textContent,
            keys,
            reads: parseInt(tr.cells[2].textContent.replaceAll(",", "")),
            misses: parseInt(tr.cells[3].textContent),
          };
        }
        // Collect the exact blob without initiating hundreds of browser downloads.
        const previous = URL.createObjectURL,
          click = HTMLAnchorElement.prototype.click;
        let content;
        try {
          URL.createObjectURL = (blob) => {
            content = blob;
            return previous(blob);
          };
          HTMLAnchorElement.prototype.click = () => {};
          by("pack").click();
          answer.packet = await content.text();
        } finally {
          URL.createObjectURL = previous;
          HTMLAnchorElement.prototype.click = click;
        }
        return answer;
      },
      { csv, slots, reads, methods },
    );
    assert.equal(actual.packet, expected);
    for (const key of ["products", "active", "eligible"])
      assert.equal(actual[key], result[key]);
    for (const method of methods) {
      const { check, reads: spent } = result[method];
      const missing = result.full.check.filter((k) => !check.includes(k));
      const added = check.filter((k) => !result.full.check.includes(k));
      assert.deepEqual(actual[method], {
        check,
        missing,
        added,
        sum: spent,
        count: check.length + " / " + slots,
        keys: check,
        reads: spent,
        misses: missing.length,
      });
    }
  }
}
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    const requests = [],
      errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (q) => requests.push(q.url()));
    page.setDefaultTimeout(4000);
    await page.goto(local);
    const id = (k) => page.locator("#" + k);
    const content = (k) => id(k).textContent();
    const fit = async (width) => {
      await page.setViewportSize({ width, height: 1080 });
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
    };
    const demos = [],
      packets = [];
    for (const key of ["long", "wide", "change"]) {
      await id(key).click();
      assert.equal(await id(key).getAttribute("aria-pressed"), "true");
      const csv = await download(page, "downloadCsv", "OfferWatch-history.csv");
      assert.equal(csv, await id("csv").inputValue());
      demos.push(csv);
      packets.push(
        await download(page, "pack", "OfferWatch-public-prices.json"),
      );
      if (process.argv[2]) {
        const call = (input, ...args) =>
          execFileSync(
            python,
            ["-I", "-B", "-S", path.resolve(process.argv[2]), ...args],
            {
              input,
              timeout: 6000,
              encoding: "utf8",
            },
          );
        const packet = packets.at(-1);
        assert.equal(call(csv, "pack"), packet);
        const selected = JSON.parse(
          call(
            packet,
            "--since-ms",
            "1767225600100",
            "--watch",
            "B",
            "--watch",
            "C",
          ),
        );
        assert.deepEqual(selected.check, ["B", "C"]);
        const report = JSON.parse(call(csv));
        assert.deepEqual(
          report.seller.check,
          key === "wide" ? ["A", "B", "C", "D"] : ["B", "C", "D", "E"],
        );
        assert.deepEqual(report.full.check, report.seller.check);
      }
    }
    assert.equal(await content("chosen"), "B, C, D, E");
    assert.match(
      await id("log").locator("tbody tr").first().textContent(),
      /2,500인하 아님/,
    );
    const focused = page.locator("#scan input");
    await focused.focus();
    await page.keyboard.press("ArrowDown");
    assert.ok(await page.locator("#round input").isChecked());
    assert.equal(await content("missing"), "B");
    assert.equal(await content("added"), "F");
    assert.equal(await content("chosen"), "C, D, E, F");
    await id("wide").click();
    assert.equal(await content("chosen"), "없음");
    await id("next").click();
    assert.equal(await content("page"), "2 / 3");
    await id("prev").click();
    assert.equal(await content("page"), "1 / 3");
    await page.locator("#scan td").first().click();
    assert.equal(await content("chosen"), "A, B, C, D");
    await id("long").click();
    assert.equal(await content("missing"), "B, C, D, E");
    const widths = [
      320, 360, 390, 425, 550, 600, 601, 760, 761, 900, 945, 946, 1010, 1180,
      1400,
    ];
    for (const width of widths) {
      await fit(width);
      if (process.env.RENEW_SCREEN && [320, 390, 1180].includes(width))
        await page.screenshot({
          path: process.env.RENEW_SCREEN + width + ".png",
          fullPage: true,
        });
    }
    await id("match").click();
    assert.equal(await id("reads").inputValue(), "20");
    assert.equal(await content("chosen"), "B, C, D, E");
    await page.getByRole("button", { name: "16회", exact: true }).click();
    await page.getByRole("button", { name: "조회 한도 늘리기" }).click();
    assert.equal(await content("chosen"), "B");
    await page.getByRole("button", { name: "후보 수 줄이기" }).click();
    assert.equal(await id("slots").inputValue(), "3");
    await page.getByRole("button", { name: "0회", exact: true }).click();
    assert.equal(await content("chosen"), "없음");
    await page.locator("#seller label").click();
    assert.equal(await content("chosen"), "B, C, D");
    assert.equal(
      await download(page, "pack", "OfferWatch-public-prices.json"),
      packets[0],
    );
    for (const [k, value] of [
      ["slots", "0"],
      ["slots", "11"],
      ["slots", ""],
      ["reads", "-1"],
      ["reads", "5001"],
      ["reads", "1.5"],
    ]) {
      await id(k).fill(value);
      assert.ok(await id("comparison").isHidden());
      assert.ok((await content("invalid")).length > 0);
      await id(k).fill(k === "slots" ? "4" : "16");
      assert.ok(await id("comparison").isVisible());
    }
    const cases = replay(demos);
    for (let i = 0; i < 3; i++) assert.equal(packets[i], cases[3 * i][4]);
    assert.deepEqual(
      [0, 3, 6].map((i) => methods.map((key) => cases[i][3][key].reads)),
      [
        [16, 5, 5, 5, 20, 0],
        [8, 16, 8, 4, 8, 0],
        [8, 6, 6, 5, 8, 0],
      ],
    );
    await compare(page, cases);
    await id("input").locator("summary").click();
    const setFile = (buffer) =>
      id("file").setInputFiles({
        name: "data.csv",
        mimeType: "text/csv",
        buffer,
      });
    const bom = "\uFEFF" + demos[0].replaceAll("\n", "\r\n");
    await setFile(Buffer.from(bom));
    await id("data").waitFor({ state: "visible" });
    assert.equal(
      await download(page, "pack", "OfferWatch-public-prices.json"),
      packets[0],
    );
    assert.equal(
      await download(page, "downloadCsv", "OfferWatch-history.csv"),
      bom,
    );
    for (const buffer of [Buffer.from([255, 254]), Buffer.alloc(524289)]) {
      await setFile(buffer);
      await id("message").waitFor({ state: "visible" });
      assert.ok(await id("data").isHidden());
    }
    const sample = (...rows) => [header, ...rows].join("\n");
    const line = "A,1,2,20,10",
      last = "A,3,4,20,10";
    const invalid = [
      "",
      header,
      sample(line),
      sample(line, line, last),
      sample(line, "A,2,5,20,10"),
      sample(last, line),
      sample(line, "A,3,4,1,5"),
      sample(line, "B,3,4,20,10"),
      sample(line, "B,1,2,20,10", last),
      sample(line, "A,3,4,20,0"),
      sample(line, "A,3,4,20,010"),
      sample(line, last + "\n\n"),
      sample(line, "A,3,4,20,10,0"),
      sample(line, "A,3,4,4102444800001,10"),
      sample(line, "<img>,3,4,20,10"),
      sample(line, "x".repeat(65) + ",3,4,20,10"),
      sample(
        ...Array.from({ length: 101 }, (_, i) => i + ",1,2,20,10"),
        "0,3,4,20,10",
      ),
      sample(...Array(5001).fill(line)),
      "x".repeat(524289),
    ];
    for (const text of invalid) {
      await page.evaluate((csv) => {
        document.getElementById("csv").value = csv;
        document.getElementById("form").requestSubmit();
      }, text);
      assert.ok(await id("data").isHidden());
      assert.ok((await content("message")).length > 0);
    }
    const sku = "x".repeat(64);
    const max = sample(
      ...[1, 2, 3].map((i) =>
        [
          sku,
          i,
          i,
          4102444800000,
          i === 2 ? 4102444800000 : 4102444799999,
        ].join(","),
      ),
    );
    await id("csv").fill(max);
    await id("run").click();
    assert.equal(await content("chosen"), sku);
    for (const width of widths) await fit(width);
    await id("clear").click();
    assert.ok(await id("data").isHidden());
    assert.equal(await id("csv").inputValue(), "");
    assert.equal(await content("chosen"), "");
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [local]);
    for (const key of ["wide", "change"]) {
      const tab = await browser.newPage({ offline: true, locale: "ko-KR" });
      await tab.goto(local + "#" + key);
      assert.equal(
        await tab.locator("#" + key).getAttribute("aria-pressed"),
        "true",
      );
      await tab.close();
    }
    console.log(
      "PASS",
      cases.length,
      "histories × 6 methods, SKU order, reads, substitutions, complete public exports,",
      widths.length,
      "widths, keyboard,",
      invalid.length + 2,
      "invalid inputs, local HTML only",
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
