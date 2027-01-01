"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  crypto = require("node:crypto");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "..");
const page = path.join(root, "docs/lantern-latch-pulse-gap-band.ko.html");
const source = fs.readFileSync(page, "utf8");
const data = JSON.parse(source.match(/const data=([^\n]*);/)[1]);
const archive = Buffer.from(
  source.match(/const bundle="([^"]+)";/)[1],
  "base64",
);
const guide = Buffer.from(source.match(/const guide="([^"]+)";/)[1], "base64");

test("embedded guidance, range replay and offline content policies", () => {
  for (const tag of ["style", "script"]) {
    const body = source.split("<" + tag + ">")[1].split("</" + tag + ">")[0];
    const value = crypto.createHash("sha256").update(body).digest("base64");
    assert.ok(source.includes(tag + "-src 'sha256-" + value + "'"));
  }
  assert.ok(source.includes("connect-src 'none'"));
  assert.doesNotMatch(
    source,
    /\b(?:fetch|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML)\b/,
  );
  assert.deepEqual(
    guide,
    fs.readFileSync(
      path.join(root, "pilot/lantern-latch-pulse-gap-band.ko.md"),
    ),
  );
  for (const dir of ["", "artifacts"]) {
    const target = path.join(root, dir, "OfferWatch-Band.pyz");
    if (fs.existsSync(target))
      assert.deepEqual(archive, fs.readFileSync(target));
  }
  assert.equal(Object.keys(data.example).length, 60);
  assert.equal(Object.keys(data.retail).length, 36);
  assert.equal(Object.keys(data.scopes).length, 24);
  assert.deepEqual(data.example.band_94000_0_10.episodes[0], null);
  assert.equal(data.example.band_95000_60_10.episodes[0][3], false);
  assert.equal(data.example.band_99000_0_10.visits, undefined);
  assert.equal(data.example.wide_99000_0_10.visits, 2);
  assert.equal(data.retail["2014_active_band_28"].sent, 453);
  assert.equal(data.retail["2015_active_band_28"].sent, 495);
  assert.equal(data.scopes.main_500_spread.rows.first20[2], 51);
  assert.equal(data.scopes.main_500_spread.rows.s20[2], 319);
});

test(
  "offline controls match every embedded comparison, keyboard and isolated downloads",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 90000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const tab = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      tab.setDefaultTimeout(6000);
      const errors = [];
      tab.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      tab.on("pageerror", (e) => errors.push(e.message));
      tab.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await tab.goto(pathToFileURL(page).href);
      const txt = (id) => tab.locator("#" + id).textContent();
      const keys = async (entry, ids) =>
        tab.evaluate(
          ({ entry, ids }) => {
            const parts = entry.split("_");
            ids.forEach((id, i) => {
              document.getElementById(id).value = parts[i];
            });
            document
              .getElementById(ids[0])
              .dispatchEvent(new Event("change", { bubbles: true }));
          },
          { entry, ids },
        );
      for (const [k, row] of Object.entries(data.example)) {
        await keys(k, ["topic", "cap", "wait", "lag"]);
        if (!row.episodes) {
          assert.equal(await txt("status"), "확인 보류");
          continue;
        }
        assert.equal(await txt("status"), "추가 확인 " + row.visits + "회");
        assert.equal(
          await txt("headline"),
          "마감 전 " +
            row.episodes.filter((x) => x && x[3]).length +
            " / " +
            row.episodes.filter(Boolean).length +
            "건 발견",
        );
      }
      const fmt = (n) => n.toLocaleString("ko-KR");
      for (const [k, row] of Object.entries(data.retail)) {
        for (const tick of ["hourly", "three"]) {
          await keys(k + "_" + tick, [
            "year",
            "cohort",
            "feed",
            "limit",
            "clock",
          ]);
          const cost = row.sent + row.reads;
          assert.equal(
            await txt("ratio"),
            (row[tick][0] / cost).toFixed(2) + "배",
          );
          assert.equal(await txt("traffic"), fmt(cost) + "건");
          assert.equal(
            await txt("shared"),
            fmt(row[tick][2]) + " / " + fmt(row[tick][1]) + "건",
          );
        }
      }
      for (const [k, row] of Object.entries(data.scopes)) {
        await keys(k, ["years", "size", "who"]);
        const shown = Object.entries(row.rows).filter(
          ([x]) => !x.startsWith("first") || !/(five|one)$/.test(k),
        );
        assert.deepEqual(
          await tab.locator("#routes strong").allTextContents(),
          shown.map(([, a]) => (row.base / (a[0] + a[1])).toFixed(2) + "배"),
        );
      }
      for (const width of [
        320, 344, 345, 360, 375, 390, 412, 540, 560, 562, 768, 824, 1024, 1200,
      ]) {
        await tab.setViewportSize({ width, height: 840 });
        for (const key of ["band_95000_0_10", "band_99000_0_10"]) {
          await keys(key, ["topic", "cap", "wait", "lag"]);
          await keys("main_500_spread", ["years", "size", "who"]);
          const bad = await tab.evaluate(() =>
            [
              ...document.querySelectorAll(
                "body,select,button,.box,.paper,.legend>div,.nums div",
              ),
            ]
              .filter((x) => x.clientWidth && x.scrollWidth > x.clientWidth + 1)
              .map((x) => x.id || x.tagName),
          );
          assert.deepEqual(bad, [], width + "px");
        }
      }
      await tab.focus("#broaden");
      await tab.keyboard.press("Enter");
      assert.equal(await tab.inputValue("#topic"), "wide");
      assert.equal(await txt("status"), "추가 확인 2회");
      for (const [id, name, raw] of [
        ["download", "OfferWatch-Band.pyz", archive],
        ["guide", "OfferWatch-Band.ko.md", guide],
      ]) {
        const download = tab.waitForEvent("download");
        await tab.focus("#" + id);
        await tab.keyboard.press("Enter");
        const d = await download;
        assert.equal(d.suggestedFilename(), name);
        const file = await d.path();
        assert.deepEqual(fs.readFileSync(file), raw);
        if (id === "download") {
          const obj = JSON.parse(
            execFileSync("python3", ["-I", "-B", "-S", file, "demo"], {
              cwd: path.dirname(file),
            }),
          );
          assert.equal(obj.outside.status, "needs_full_feed");
          assert.equal(obj.sent, false);
        }
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
