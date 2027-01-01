"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { execFileSync } = require("node:child_process");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const root = resolve(__dirname, "..");
const url = pathToFileURL(
  resolve(process.argv[2] || resolve(root, "docs/holdout.ko.html")),
).href;
const python = (code) =>
  execFileSync("python3", ["-B", "-c", code], {
    cwd: root,
    encoding: "utf8",
    maxBuffer: 1 << 24,
  });
const exportsByKey = JSON.parse(
  python(`import json
from tools.holdout_report import source,study
from optional.holdout_pages import MODES,ROUTES
print(json.dumps({f"{panel}-{route}-{mode}.json":study(source(panel=="repeat"),route,mode) for panel in ("first","repeat") for route in ROUTES for mode in MODES[1:]}))`),
);
const originals = Object.fromEntries(
  [
    ["first", "woo"],
    ["repeat", "repeat"],
  ].map(([k, v]) => [
    k,
    JSON.parse(readFileSync(resolve(root, "results/holdout-" + v + ".json")))
      .rows,
  ]),
);
async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({
      offline: true,
      acceptDownloads: true,
    });
    const errors = [];
    const card = new URL("offer-line.ko.html", url).href;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url() !== url && r.url() !== card && !r.url().startsWith("blob:"))
        errors.push(r.url());
    });
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.goto(url);
    const text = (selector) => page.textContent(selector);
    for (const width of [320, 390, 768, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      const traces = await page.evaluate(() => {
        const $ = (id) => document.getElementById(id);
        const select = (id, v) => {
          $(id).value = v;
          $(id).dispatchEvent(new Event("change"));
        };
        const out = [];
        for (const panel of ["first", "repeat"]) {
          select("panel", panel);
          for (const route of ["source", "excerpt"]) {
            select("route", route);
            for (const m of ["offer", "line", "time"]) {
              select("mode", m);
              for (let i = 0; i < $("layout").options.length; i++) {
                select("layout", i);
                const rendered = [
                  ...document.querySelectorAll("#lanes article"),
                ].map((c) => {
                  c.querySelector("details").open = true;
                  return {
                    key: c.dataset.key,
                    status: c.querySelector("strong").textContent,
                    content: c.querySelector("pre").textContent,
                  };
                });
                if (document.documentElement.scrollWidth > innerWidth)
                  throw Error("Overflow " + panel + " " + m + " " + i);
                out.push({
                  panel,
                  route,
                  m,
                  i,
                  rendered,
                  bars: [...document.querySelectorAll("progress")].map((p) => [
                    p.value,
                    p.max,
                  ]),
                });
              }
            }
          }
        }
        return out;
      });
      assert.equal(traces.length, 168);
      for (const { panel, route, m, i, rendered, bars } of traces) {
        const rows = originals[panel],
          r = rows[i],
          live = rows.filter((x) => x.kind === "live");
        assert.deepEqual(
          rendered.map((x) => x.key),
          [route + "_html", route + "_" + m],
        );
        for (const lane of rendered) {
          const score = r.screens[lane.key].score;
          assert.equal(
            lane.status === "제때 한 번 표시",
            score.outcome === "hit" && !score.flags.length,
          );
          const kind = lane.key.split("_")[1];
          if (route === "excerpt")
            assert.equal(
              lane.content,
              r.reader.samples[["html", "offer", "time", "line"].indexOf(kind)]
                .results.text.text,
            );
          else
            assert.equal(
              require("node:crypto")
                .createHash("sha256")
                .update(lane.content)
                .digest("hex"),
              r.reader.samples[["html", "offer", "time", "line"].indexOf(kind)]
                .sha256,
            );
        }
        assert.deepEqual(
          bars,
          ["html", "offer", "time", "line"].map((method) => [
            live.filter((x) => {
              const s = x.screens[route + "_" + method].score;
              return s.outcome === "hit" && !s.flags.length;
            }).length,
            live.length,
          ]),
        );
      }
    }
    const download = async (selector) => {
      // Pace separate file requests to avoid Chromium's download burst limit.
      await page.waitForTimeout(220);
      const p = page.waitForEvent("download");
      await page.click(selector);
      const file = await p;
      return [
        file.suggestedFilename(),
        readFileSync(await file.path(), "utf8"),
      ];
    };
    for (const filename of Object.keys(exportsByKey)) {
      const [panel, route, mode] = filename.split(".")[0].split("-");
      for (const [id, value] of Object.entries({ panel, route, mode }))
        await page.selectOption("#" + id, value);
      const [id, raw] = await download("#save");
      assert.equal(id, filename);
      assert.deepEqual(JSON.parse(raw), exportsByKey[filename]);
    }
    const line = "SKU OW-42 | KRW 100000 | Ends 2031-06-04T18:04:05Z";
    assert.equal(await text("#line"), line);
    assert.equal((await download("#download"))[1], line + "\n");
    assert.equal(
      (await download("#note"))[1],
      python(
        "from tools.offer_line import note; print(note('OW-42',100000,'2031-06-05T03:04:05+09:00'))",
      ),
    );
    await page.fill("#receipt", "SKU OW-42\n" + line);
    assert.match(await text("#verdict"), /일치/);
    for (const changed of [
      line + "\n" + line,
      line.replace("100000", "111111"),
      line.replace("42", "43"),
    ]) {
      await page.fill("#receipt", changed);
      assert.match(await text("#verdict"), /^보류/);
    }
    for (const [k, bad] of [
      ["date", "2031-02-29 13:00:00"],
      ["price", "0"],
      ["sku", "abc<script>"],
    ]) {
      const initial = await page.inputValue("#" + k);
      await page.fill("#" + k, bad);
      assert.ok(await page.isDisabled("#download"));
      await page.fill("#" + k, initial);
    }
    await page.selectOption("#zone", "0");
    assert.match(await text("#line"), /06-05T03:04:05Z/);
    await page.goto(card);
    for (const width of [320, 390, 768, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        true,
      );
    }
    assert.equal(await text("#line"), line);
    await page.fill("#receipt", line.replace("100000", "100001"));
    assert.match(await text("#verdict"), /예상가 100,000원, 추출가 100,001원/);
    await page.fill("#receipt", line.replace("04:05Z", "04:06Z"));
    assert.match(await text("#verdict"), /추출 종료/);
    await page.fill("#receipt", line);
    assert.match(await text("#verdict"), /^한 줄 일치/);
    assert.equal((await download("#download"))[1], line + "\n");
    assert.equal(
      (await download("#note"))[1],
      python(
        "from tools.offer_line import note; print(note('OW-42',100000,'2031-06-05T03:04:05+09:00'))",
      ),
    );
    const hint = "SKU OW-42 | Check shipping at 2031-06-04T18:00:00Z";
    const pair = line + "\n" + hint;
    await page.fill("#review", "2031-06-05 03:00:00");
    assert.equal(await text("#line"), pair);
    assert.match(await text("#verdict"), /^보류/);
    await page.fill("#receipt", pair);
    assert.match(await text("#verdict"), /^두 줄 일치/);
    assert.equal((await download("#download"))[1], pair + "\n");
    const source = (await download("#note"))[1];
    assert.equal(
      source,
      python(
        "from tools.offer_line import note; print(note('OW-42',100000,'2031-06-05T03:04:05+09:00',review='2031-06-04T18:00:00Z'))",
      ),
    );
    await page.click("#preflight summary");
    await page.fill("#original", pair + "\n" + "A".repeat(23000));
    await page.fill("#sourceHTML", source);
    assert.match(await text("#before"), /^원본 두 개 일치/);
    await page.fill("#sourceHTML", source.replace("18:00", "18:01"));
    assert.match(await text("#before"), /^보류/);
    await page.fill("#sourceHTML", source);
    for (const extra of [
      "\n" + "A".repeat(23000) + "\n" + hint,
      "\n" + "한".repeat(24000),
    ]) {
      await page.fill("#original", pair + extra);
      assert.match(await text("#before"), /^보류/);
    }
    await page.click("#erase");
    assert.equal(await page.inputValue("#original"), "");
    assert.equal(await page.inputValue("#sourceHTML"), "");
    for (const bad of [pair + "\n" + hint, pair.replace("18:00", "18:01")]) {
      await page.fill("#receipt", bad);
      assert.match(await text("#verdict"), /보류.*배송/);
    }
    for (const bad of [
      "2031-06-05 03:04:05",
      "2031-06-05 03:04:06",
      "2031-02-29 01:00:00",
      "2000-01-01 00:00:00",
      "<a>",
    ]) {
      await page.fill("#review", bad);
      assert.ok(await page.isDisabled("#download"));
      assert.ok(await page.isDisabled("#note"));
    }
    await page.fill("#review", "");
    assert.match(await text("#verdict"), /보류.*배송/);
    assert.deepEqual(errors, []);
    console.log(
      "224 measured traces, 168 comparisons per viewport, 12 exports and line validation passed.",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
