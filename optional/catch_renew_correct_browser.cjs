// NODE_PATH=<playwright node_modules> node optional/catch_renew_correct_browser.cjs
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const docs = path.resolve(__dirname, "../docs");
const file = "renew-correct.ko.html";
const checker = "downloads/offerwatch_clear.py";
const evidence = "renew-correct-records.js";
const assets = [
  file,
  "renew-correct.js",
  "renew-correct.css",
  "renew-sift.css",
  "pulse.svg",
  "headset.svg",
  evidence,
  checker,
];
const local = pathToFileURL(docs + "/").href;
const prefix = "/proactive-agent-optimization/";
const { rows } = JSON.parse(
  fs.readFileSync(
    path.resolve(docs, "../results/catch-renew-correct.json"),
    "utf8",
  ),
);
async function verifyRows(page) {
  const records = await page.evaluate(() => window.CLEAR_RECORDS);
  for (const record of records) {
    const source = rows.find(
      (r) => r.run === record.run && r.case === record.case,
    );
    for (const key of ["valid", "end", "publish_ms"])
      assert.equal(record[key], source[key]);
    for (const [rule, samples] of Object.entries(record.lanes)) {
      for (const key of ["first", "last", "blank", "bytes"])
        assert.equal(samples[key], source.lanes[rule][key]);
    }
  }
  const { combinations, checks, errors } = await page.evaluate(() => {
    const names = ["fixed", "any", "sku", "total", "full", "delta"];
    const errors = [];
    let checks = 0;
    const $ = (id) => document.getElementById(id);
    const scrub = (at) => {
      $("clock").value = String(at);
      $("clock").dispatchEvent(new Event("input"));
    };
    const num = (n) => n.toLocaleString("en-US");
    const records = window.CLEAR_RECORDS;
    for (const entry of records) {
      const select = document.querySelector('[data-case="' + entry.case + '"]');
      const store = document.querySelector('[data-run="' + entry.run + '"]');
      select.click();
      store.click();
      const fail = (message) => errors.push([entry.run, entry.case, message]);
      if (
        select.getAttribute("aria-pressed") !== "true" ||
        store.getAttribute("aria-pressed") !== "true"
      )
        fail("wrong selection");
      const min = Math.min(...names.map((n) => entry.lanes[n].first));
      const max = Math.max(
        entry.end,
        ...names.map((n) => entry.lanes[n].blank),
      );
      if (Number($("clock").min) !== min || Number($("clock").max) !== max)
        fail("timeline bounds");
      const elapsed =
        entry.valid === 0
          ? entry.publish_ms + entry.lanes.delta.blank
          : entry.valid;
      if (
        ![elapsed, entry.publish_ms].every((n) =>
          $("latency").textContent.includes(num(n) + " ms"),
        )
      )
        fail("publication latency");
      for (const [i, k] of names.entries()) {
        const lane = document.querySelector('[data-rule="' + k + '"]');
        const { first, last, blank, bytes } = entry.lanes[k];
        if (
          lane.querySelector(".samples").textContent !==
          num(last) + " / " + num(blank)
        )
          fail(k + " sample values");
        const details = $("details").children[i].textContent;
        if (
          !details.includes(num(bytes) + " B") ||
          !details.includes(num(first) + " ms")
        )
          fail(k + " update size or first sample");
        const coord = (sel, key, target) => {
          const value = lane.querySelector(sel).getAttribute(key);
          if (
            !value.endsWith("%") ||
            Math.abs((parseFloat(value) / 100) * (max - min) + min - target) >
              0.01
          )
            fail(k + " " + sel + " " + key);
        };
        coord(".good", "x1", first);
        coord(".good", "x2", Math.min(last, entry.valid));
        if (last > entry.valid) {
          coord(".stale", "x1", entry.valid);
          coord(".stale", "x2", last);
        } else if (lane.querySelector(".stale")) fail(k + " extra red bar");
        coord(".zero", "x1", 0);
        coord(".blank", "cx", blank);
        for (const at of [
          min,
          first,
          0,
          last,
          last + 1,
          blank,
          entry.valid,
          max,
        ]) {
          scrub(at);
          const expected =
            at < first
              ? "before"
              : at >= blank
                ? "blank"
                : at > last
                  ? "gap"
                  : at >= entry.valid
                    ? "invalid"
                    : "valid";
          if (lane.querySelector(".phase").dataset.state !== expected)
            fail(k + " state " + at);
          coord(".needle", "x1", at);
          checks++;
        }
      }
    }
    return { combinations: records.length, checks, errors };
  });
  assert.equal(combinations, 12);
  assert.deepEqual(errors, []);
  return checks;
}
async function run() {
  const browser = await chromium.launch();
  const server = require("node:http").createServer((req, res) => {
    const asset = assets.find((a) => req.url.split("?")[0] === prefix + a);
    if (req.method !== "GET" || !asset) return res.writeHead(404).end();
    const types = {
      ".html": "text/html; charset=utf-8",
      ".css": "text/css",
      ".js": "text/javascript",
      ".svg": "image/svg+xml",
      ".py": "text/plain",
    };
    res.setHeader("Content-Type", types[path.extname(asset)]);
    res.end(fs.readFileSync(path.join(docs, asset)));
  });
  try {
    server.listen(0, "127.0.0.1");
    await require("node:events").once(server, "listening");
    const base = "http://127.0.0.1:" + server.address().port + prefix;
    const page = await browser.newPage({ acceptDownloads: true });
    page.setDefaultTimeout(7000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("request", (r) => {
      if (![local, base].some((o) => r.url().startsWith(o)))
        errors.push(r.url());
    });
    let checks = 0,
      layouts = 0;
    for (const origin of [local, base]) {
      await page.goto(
        origin + file + (origin === base ? "?lang=en&case=cut&run=repeat" : ""),
      );
      await page.waitForSelector(".lane");
      assert.equal(
        await page.getAttribute("html", "lang"),
        origin === base ? "en" : "ko",
      );
      assert.equal(
        await page.getAttribute(
          '#scenarios [aria-pressed="true"]',
          "data-case",
        ),
        origin === base ? "cut" : "reprice",
      );
      assert.equal(
        await page.getAttribute('#stores [aria-pressed="true"]', "data-run"),
        origin === base ? "repeat" : "first",
      );
      for (const lang of ["en", "ko"]) {
        if ((await page.getAttribute("html", "lang")) !== lang)
          await page.click("#language");
        assert.equal(
          await page.getAttribute("#lab", "href"),
          origin +
            "index.html" +
            (lang === "en" ? "?lang=en" : "") +
            "#evidence",
        );
        await page.locator("details").evaluate((n) => (n.open = true));
        for (const width of [
          320, 360, 390, 595, 600, 601, 768, 795, 796, 970, 971, 1280, 1440,
        ]) {
          await page.setViewportSize({ width, height: 830 });
          const ok = await page.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth &&
              [...document.images].every(
                (i) => i.complete && i.naturalWidth > 0,
              ) &&
              [...document.querySelectorAll(".lane svg")].every(
                (s) => s.clientWidth > 250,
              ) &&
              document.getElementById("clock").labels[0].textContent.trim()
                .length > 0,
          );
          assert(ok, lang + " width " + width);
          layouts++;
        }
        checks += await verifyRows(page);
      }
      await page.click("#play");
      assert.equal(await page.getAttribute("#play", "aria-pressed"), "true");
      await page.waitForFunction(
        () => Number(document.getElementById("clock").value) < 0,
      );
      await page.focus("#clock");
      await page.keyboard.press("ArrowRight");
      assert.equal(await page.getAttribute("#play", "aria-pressed"), "false");
      const paused = await page.inputValue("#clock");
      await page.click("#language");
      assert.equal(await page.inputValue("#clock"), paused);
      assert.equal(
        await page.getAttribute("#download", "href"),
        "./" + checker,
      );
      if (origin === local) {
        const response = await page.goto(local + checker);
        assert.deepEqual(
          await response.body(),
          fs.readFileSync(path.join(docs, checker)),
        );
      } else {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          page.click("#download"),
        ]);
        try {
          assert.equal(await download.failure(), null);
          assert.deepEqual(
            fs.readFileSync(await download.path()),
            fs.readFileSync(path.join(docs, checker)),
          );
        } finally {
          await download.delete();
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      "Offer correction replay verified",
      checks,
      "screen states,",
      layouts,
      "layouts, playback, checker bytes on local and project URLs.",
    );
  } finally {
    server.close();
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
