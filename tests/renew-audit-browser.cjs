"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const url = pathToFileURL(path.join(root, "docs/renew-audit.ko.html")).href;
const read = (name) => fs.readFileSync(path.join(root, "pilot", name), "utf8");
const head = read("observations.csv").split(/\r?\n/)[0];
const samples = { AB: read("sample-ab.csv"), BC: read("sample-pairs.csv") };
const make = (name, data) => ({
  name,
  mimeType: "text/csv",
  buffer: Buffer.from(data),
});
function change(csv, line, key, value) {
  const rows = csv.trim().split(/\r?\n/),
    r = rows[line].split(",");
  const column = rows[0].split(",").indexOf(key);
  assert(column >= 0);
  r[column] = value;
  rows[line] = r.join(",");
  return rows.join("\n");
}
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      locale: "ko-KR",
      acceptDownloads: true,
    });
    const requests = [],
      errors = [];
    page.on("request", (r) => requests.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(6000);
    await page.goto(url);
    const id = (k) => page.locator("#" + k);
    const report = async () => JSON.parse(await id("preview").textContent());
    async function upload(body) {
      await id("file").setInputFiles(make("private-file-X.csv", body));
      await page.waitForFunction(
        () =>
          !document.getElementById("source").textContent.includes("검사 중"),
      );
    }
    async function download(k) {
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        id(k).click(),
      ]);
      assert(!file.suggestedFilename().includes("private"));
      return fs.readFileSync(await file.path(), "utf8");
    }
    const screens = fs.readFileSync(
      path.join(root, "examples/renew-relay/screens.csv"),
      "utf8",
    );
    const measured = await report();
    assert.equal(measured.source, "screens");
    assert.equal(measured.pairs, 24);
    assert.equal(measured.eligible_pairs, 12);
    assert.equal(measured.negative_pairs, 12);
    assert.equal(measured.control.hits, 6);
    assert.equal(measured.treatment.hits, 11);
    assert.equal(measured.control.outside, 6);
    assert.equal(measured.treatment.outside, 0);
    assert.equal(measured.one_valid_only.delta_pp, 41.667);
    assert.equal(measured.before_expiry.delta_pp, 41.667);
    assert.equal(await download("download"), screens);
    await upload(screens);
    assert.deepEqual(await report(), { ...measured, source: "local" });
    await id("sample").click();
    const sample = await report();
    assert.equal(sample.source, "demo");
    assert.deepEqual(
      [
        sample.pairs,
        sample.eligible_pairs,
        sample.negative_pairs,
        sample.unsupported_pairs,
      ],
      [11, 7, 3, 1],
    );
    assert.deepEqual(sample.before_expiry, {
      both: 2,
      neither: 1,
      control_only: 1,
      treatment_only: 2,
      complete_pairs: 6,
      delta_pp: 16.667,
      missingness_bounds_pp: [14.286, 28.571],
    });
    assert.equal(sample.one_valid_only.delta_pp, 0);
    assert.equal(sample.under_15_minutes.delta_pp, 33.333);
    assert.equal(sample.treatment.expired, 1);
    assert.equal(sample.treatment.revoked, 1);
    assert.equal(sample.control.outside, 1);
    assert.equal(sample.control.wrong_price, 1);
    assert.equal(sample.treatment.wrong_sku, 1);
    assert.equal(sample.treatment.duplicate, 1);
    assert.deepEqual(sample.effort.bytes, {
      pairs: 6,
      control: 4200,
      treatment: 3500,
    });
    assert.deepEqual(sample.effort.first_valid_ms, {
      pairs: 2,
      control: 630000,
      treatment: 150000,
    });
    const demo = await download("download");
    assert.equal(demo.split(/\r?\n/)[0], head + ",bytes_total");
    await upload(demo);
    assert.deepEqual(await report(), { ...sample, source: "local" });
    for (const endpoint of [
      "before_expiry",
      "under_15_minutes",
      "one_valid_only",
    ]) {
      await id(endpoint).click();
      assert.equal(
        await id("delta").textContent(),
        (sample[endpoint].delta_pp > 0 ? "+" : "") +
          sample[endpoint].delta_pp +
          "%p",
      );
    }
    for (const [mode, text] of Object.entries(samples)) {
      await id("contrast").selectOption(mode);
      await upload("\uFEFF" + text);
      const doc = await report();
      assert.equal(doc.contrast, mode);
      assert.equal(doc.eligible_pairs, 4);
      assert.equal(doc.before_expiry.complete_pairs, 3);
      assert.equal(doc.effort.bytes.pairs, 0);
      assert.equal(doc.effort.bytes.control, null);
      if (mode === "AB") {
        assert.equal(doc.treatment.duplicate, 1);
        assert.equal(doc.before_expiry.delta_pp, 33.333);
        assert.equal(doc.under_15_minutes.delta_pp, 0);
        assert.deepEqual(doc.one_valid_only.missingness_bounds_pp, [0, 25]);
      } else {
        assert.equal(doc.unsupported_pairs, 1);
        assert.equal(doc.treatment.false_windows, 1);
        assert.deepEqual(doc.before_expiry.missingness_bounds_pp, [0, 25]);
        assert.equal(doc.under_15_minutes.delta_pp, 33.333);
      }
    }
    await id("contrast").selectOption("history");
    assert(!(await id("results").isVisible()));
    const simple = demo.split(/\r?\n/).slice(0, 3).join("\n");
    const secret = simple
      .replaceAll("WX-101", "private-sku-X")
      .replaceAll("99000", "777991")
      .replaceAll("synthetic", '"private-note-X, ""<img>"""')
      .replaceAll(",demo,", ",private-platform,");
    await upload(secret);
    const exported = await download("export");
    assert.deepEqual(JSON.parse(exported), await report());
    for (const value of ["private", "2030-04", "777991", "r0A", "<img>"]) {
      assert(!exported.includes(value));
      assert(!(await page.locator("body").innerText()).includes(value));
    }
    const short = simple
      .replaceAll("03:30:00Z", "03:00:10Z")
      .replace("03:03:00Z", "03:00:09.999999Z");
    await upload(short);
    assert.equal((await report()).before_expiry.delta_pp, 100);
    assert.equal((await report()).effort.first_valid_ms.pairs, 0);
    const late = short.replace("09.999999Z", "10.000000+00:00");
    await upload(late);
    assert.equal((await report()).treatment.expired, 1);
    const unknown = change(short, 1, "evidence_status", "unknown");
    await upload(unknown);
    assert.equal((await report()).before_expiry.delta_pp, null);
    assert.deepEqual(
      (await report()).before_expiry.missingness_bounds_pp,
      [0, 100],
    );
    assert.equal(await id("delta").textContent(), "비교 보류");
    const sparse = change(
      change(short, 1, "bytes_total", ""),
      2,
      "read_count",
      "0",
    );
    await upload(sparse);
    assert.equal((await report()).effort.bytes.pairs, 0);
    assert.equal((await report()).effort.unequal_read_pairs, 1);
    const duplicate = short + "\n" + short.split("\n")[2];
    const bad = [
      "",
      head,
      "bogus\nrow",
      duplicate,
      short.split("\n").slice(0, 2).join("\n"),
      short + "\n\n",
      short.replace("synthetic", '"missing'),
      change(short, 1, "intent", "browse"),
      change(short, 1, "run_id", ""),
      change(short, 1, "stock", "false"),
      change(short, 2, "expected_total_krw", "8888"),
      change(short, 1, "read_count", "-1"),
      change(short, 1, "bytes_total", "0.5"),
      change(short, 2, "received_at_utc", "2030-02-30T03:00:00Z"),
      change(short, 2, "received_at_utc", "2030-04-01T03:00:05+01:00"),
      change(short, 2, "sent_at_utc", "2030-04-01T03:00:11Z"),
      change(short, 1, "revoked_at_utc", "2030-04-01T03:00:05Z"),
      change(short, 2, "region", "US"),
      change(short, 2, "platform", "private-X"),
      change(short, 2, "observed_total_krw", ""),
      change(short, 2, "evidence_status", "silent"),
      change(short, 1, "arm", "C"),
      change(short, 2, "sku", "private-Z"),
      change(short, 2, "truth_end_utc", "2030-04-01T03:00:20Z"),
      change(short, 2, "observed_total_krw", "9007199254740992"),
      change(demo, 9, "bytes_total", "37"),
    ];
    const failed = await page.evaluate(
      (inputs) =>
        inputs.map((text) => {
          try {
            window.auditLedger(text, "history");
            return false;
          } catch (err) {
            return (
              err instanceof RangeError && !err.message.includes("private")
            );
          }
        }),
      bad,
    );
    assert(
      failed.every(Boolean),
      "Unexpectedly accepted " + failed.flatMap((ok, i) => (ok ? [] : [i])),
    );
    for (const body of [
      Buffer.from([0xff, 0x80]),
      Buffer.alloc(2 * 1024 * 1024 + 1),
      bad[18],
    ]) {
      await upload(body);
      assert(!(await id("results").isVisible()));
      assert(await id("export").isDisabled());
      assert.equal(await id("preview").textContent(), "");
      assert(!(await id("source").textContent()).includes("private"));
    }
    await id("sample").click();
    for (const width of [1280, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      for (const contrast of ["AB", "BC", "history"]) {
        await id("contrast").selectOption(contrast);
        assert.equal((await report()).contrast, contrast);
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "horizontal overflow " + width,
        );
      }
    }
    await id("measured").click();
    assert.deepEqual(await report(), measured);
    await id("clear").click();
    assert(await id("export").isDisabled());
    assert.equal(await id("preview").textContent(), "");
    assert.deepEqual(errors, []);
    assert.deepEqual(
      requests.filter((u) => !u.startsWith("blob:")),
      [url],
    );
    console.log(
      "Paired audit: AB, BC, history, receipt bounds, duplicate/consent/expiry controls, private downloads, " +
        bad.length +
        " malformed ledgers and 3 widths passed",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
