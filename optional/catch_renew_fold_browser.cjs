// NODE_PATH=<playwright node_modules> node optional/catch_renew_fold_browser.cjs
"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const docs = path.resolve(__dirname, "../docs");
const study = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/catch-renew-fold.json"),
    "utf8",
  ),
);
const local = pathToFileURL(docs + path.sep).href;
const prefix = "/proactive-agent-optimization/";
const lab = "renew-fold.ko.html";
const checker = "downloads/OfferWatch-Fold.zip";
const assets = new Map([
  [lab, "text/html; charset=utf-8"],
  ["renew-fold.js", "text/javascript"],
  ["renew-fold.css", "text/css"],
  ["renew-proof.js", "text/javascript"],
  ["renew-proof-records.js", "text/javascript"],
  ["renew-proof.css", "text/css"],
  ["downloads/offerwatch_proof.py", "text/plain"],
  ["renew-sift.css", "text/css"],
  ["pulse.svg", "image/svg+xml"],
  ["headset.svg", "image/svg+xml"],
  [checker, "application/zip"],
]);

async function download(page, selector, name) {
  // Chromium throttles bursts beyond ten downloads per second.
  await new Promise((resolve) => setTimeout(resolve, 125));
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.click(selector),
  ]);
  try {
    assert.equal(file.suggestedFilename(), name);
    assert.equal(await file.failure(), null);
    return fs.readFileSync(await file.path());
  } finally {
    await file.delete();
  }
}

async function compare(page, histories) {
  const table = await page.locator(".decision").evaluateAll((rows) =>
    Object.fromEntries(
      rows.map(({ dataset }) => [
        dataset.rule,
        {
          decision: dataset.result,
          until_ms: Number(dataset.untilMs),
        },
      ]),
    ),
  );
  assert.deepEqual(table.replay, table.folded);
  const input = await download(page, "#export", "history.json");
  histories?.add(input.toString());
  const sample = JSON.parse(input);
  assert.equal(sample.store, "shop.example");
  assert.deepEqual(sample.active, [
    10,
    "CL-01",
    120000,
    95000,
    5000,
    true,
    95000,
    1800000000,
    1800000010,
  ]);
  assert.equal(sample.now_ms, 1800000002100);
  const prediction = JSON.parse(
    execFileSync(
      "python3",
      ["-I", "-B", "-S", path.join(docs, checker), "compare"],
      { input },
    ),
  );
  const { packet, ...expected } = prediction;
  assert.equal(packet.base, 1);
  assert.equal(packet.head, 3);
  assert.deepEqual(table, expected, input.toString());
  assert.deepEqual(
    JSON.parse(await page.textContent("#prediction")),
    expected.folded,
  );
  return table;
}

async function run() {
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, "http://localhost").pathname;
    const asset = pathname.slice(prefix.length);
    if (!pathname.startsWith(prefix) || !assets.has(asset)) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "Content-Type": assets.get(asset) });
    res.end(fs.readFileSync(path.join(docs, asset)));
  });
  const browser = await chromium.launch({ args: ["--no-sandbox"] });
  try {
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const site = "http://127.0.0.1:" + server.address().port + prefix;
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (event) => {
      if (event.type() === "error") errors.push(event.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url();
      if (
        [site, local].some(
          (origin) =>
            url.startsWith(origin) &&
            assets.has(url.slice(origin.length).split("?")[0]),
        )
      )
        return route.continue();
      errors.push(url);
      return route.abort();
    });
    let exports = 0,
      layouts = 0;
    for (const origin of [local, site]) {
      await page.goto(
        origin + lab + (origin === site ? "?lang=en&case=cut" : ""),
      );
      assert.equal(
        await page.getAttribute("html", "lang"),
        origin === site ? "en" : "ko",
      );
      assert.equal(
        await page.getAttribute("[aria-pressed=true]", "data-case"),
        origin === site ? "cut" : "cancel",
      );
      for (const lang of ["ko", "en"]) {
        if ((await page.getAttribute("html", "lang")) !== lang)
          await page.click("#language");
        assert.equal(await page.getAttribute("html", "lang"), lang);
        for (const method of ["latest", "all", "fold"]) {
          const row = study.summary[method];
          assert.deepEqual(
            await page
              .locator('[data-method="' + method + '"] td')
              .allTextContents(),
            [row.current, row.continuous].map((v) => v + " / " + study.trials),
          );
        }
        assert.equal(
          await page.getAttribute("#lab", "href"),
          origin +
            "index.html" +
            (lang === "en" ? "?lang=en" : "") +
            "#evidence",
        );
        for (const width of [
          320, 360, 390, 595, 596, 768, 795, 796, 970, 971, 1280, 1440,
        ]) {
          await page.setViewportSize({ width, height: 850 });
          assert(
            await page.evaluate(
              () =>
                document.documentElement.scrollWidth <= innerWidth &&
                [...document.images].every(
                  (img) => img.complete && img.naturalWidth > 0,
                ) &&
                [...document.querySelectorAll("select")].every(
                  (el) => el.labels[0].textContent.trim().length > 0,
                ),
            ),
            lang + " " + width,
          );
          layouts++;
        }
        for (const [scenario, expected] of Object.entries({
          cancel: ["keep", "keep", "close"],
          reprice: ["close", "keep", "close"],
          cut: ["keep", "keep", "shorten"],
          other: ["keep", "keep", "keep"],
        })) {
          await page.click('[data-case="' + scenario + '"]');
          const result = await compare(page);
          exports++;
          assert.deepEqual(
            [
              result.last.decision,
              result.latest.decision,
              result.folded.decision,
            ],
            expected,
          );
        }
      }
      assert.equal(await page.getAttribute("#download", "href"), checker);
      if (origin === site) {
        assert.deepEqual(
          await download(page, "#download", path.basename(checker)),
          fs.readFileSync(path.join(docs, checker)),
        );
      } else {
        const options = await page
          .locator("#missed option")
          .evaluateAll((items) => items.map((el) => el.value));
        assert.equal(options.length, 7);
        const histories = new Set();
        for (const missed of options) {
          await page.selectOption("#missed", missed);
          for (const current of options) {
            await page.selectOption("#current", current);
            const result = await compare(page, histories);
            exports++;
            if (missed === "cut" && current === "eight")
              assert.equal(result.folded.until_ms, 1800000005000);
            if (missed === "extend" && current === "same")
              assert.equal(result.folded.decision, "keep");
          }
        }
        assert.equal(histories.size, 49);
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      "OfferWatch Fold verified",
      layouts,
      "layouts and",
      exports,
      "browser JSON exports against the Python ZIP, including all 49 snapshot pairs.",
    );
  } finally {
    server.close();
    await browser.close();
  }
}
run().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
