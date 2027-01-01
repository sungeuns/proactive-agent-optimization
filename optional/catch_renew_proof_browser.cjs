// NODE_PATH=<playwright node_modules> node optional/catch_renew_proof_browser.cjs
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const docs = path.resolve(__dirname, "../docs");
const probes = JSON.parse(
  fs.readFileSync(
    path.resolve(docs, "../results/catch-renew-proof-probe.json"),
    "utf8",
  ),
).rows;
const lab = "renew-fold.ko.html";
const checker = "downloads/offerwatch_proof.py";
const folder = pathToFileURL(docs + path.sep).href;
const prefix = "/proactive-agent-optimization/";
const approved = new Set([
  lab,
  checker,
  "renew-sift.css",
  "renew-fold.css",
  "renew-fold.js",
  "headset.svg",
  "pulse.svg",
  "renew-proof.css",
  "renew-proof.js",
  "renew-proof-records.js",
]);
const methods = ["end", "arrival", "advancing", "html", "json", "direct"];
const cases = [
  "replay",
  "queue",
  "silent",
  "live",
  "stable",
  "brief",
  "held",
  "other",
];
const read = (name) => fs.readFileSync(path.join(docs, name));

async function compare(page, row) {
  await page.selectOption("#proofCase", row.case);
  await page.selectOption("#proofRun", row.run);
  const probe = probes.find((r) => r.run === row.run && r.case === row.case);
  const values = await page
    .locator("#proofProbes tr")
    .evaluateAll((rows) =>
      rows.map((tr) => [
        tr.dataset.method,
        ...Array.from(tr.querySelectorAll("td"), (el) => el.textContent),
      ]),
    );
  assert.deepEqual(
    values,
    ["json", "once", "probe", "poll"].map((key) => {
      const lane = probe.lanes[key];
      return [
        key,
        String(lane.http_count),
        String(lane.blank),
        probe.change === null ? "—" : String(lane.blank - probe.change),
      ];
    }),
  );
  const samples = await page.evaluate(
    ({ methods, row }) => {
      const clock = document.querySelector("#proofClock");
      const axis = Number(clock.max);
      const close = (a, b) => Math.abs(a - b) < 0.001;
      function check(ok, why) {
        if (!ok) throw Error(row.case + " " + row.run + " " + why);
      }
      check(clock.value === clock.max, "select should reveal the full span");
      check(
        axis ===
          Math.max(row.end, ...Object.values(row.lanes).map((v) => v.blank)),
        "time scale",
      );
      const readings = document.querySelectorAll("#proofReadings tr");
      const lanes = document.querySelectorAll("#proofLanes li");
      check(readings.length === 6 && lanes.length === 6, "missing screen");
      const points = new Set([0, axis]);
      if (row.change !== null) {
        points.add(row.change - 1);
        points.add(row.change);
      }
      for (const [i, key] of methods.entries()) {
        check(lanes[i].dataset.lane === key, "lane order");
        const { first, last, blank, bytes } = row.lanes[key];
        const values = [...readings[i].querySelectorAll("td")].map((el) =>
          Number(el.textContent),
        );
        check(
          JSON.stringify(values) ===
            JSON.stringify([first, last, blank, bytes]),
          "reading mismatch",
        );
        for (const point of [
          first - 1,
          first,
          last,
          last + 1,
          blank - 1,
          blank,
        ])
          if (point >= 0) points.add(point);
      }
      for (const ms of [...points].sort((a, b) => a - b)) {
        clock.value = ms;
        clock.dispatchEvent(new Event("input"));
        check(
          document.querySelector("#proofTime").textContent === ms + " ms",
          "elapsed",
        );
        for (const [i, key] of methods.entries()) {
          const lane = lanes[i];
          const { first, last, blank } = row.lanes[key];
          const phase =
            ms < first
              ? "before"
              : ms >= blank
                ? "blank"
                : ms > last
                  ? "gap"
                  : row.change !== null && ms >= row.change
                    ? "old"
                    : "fresh";
          check(
            lane.dataset.phase === phase,
            key + " " + ms + " expected " + phase,
          );
          const pos = (name, attr) =>
            (Number(lane.querySelector("." + name).getAttribute(attr)) * axis) /
            1000;
          const length = (name) => pos(name, "x2") - pos(name, "x1");
          const priceSpan = Math.max(0, Math.min(last, ms) - first);
          const stale =
            row.change === null
              ? 0
              : Math.max(0, Math.min(last, ms) - Math.max(first, row.change));
          check(close(pos("cursor", "x1"), ms), "cursor");
          check(
            close(length("old"), stale) &&
              close(length("fresh"), priceSpan - stale),
            "bar length",
          );
          check(close(pos("stop", "x1"), blank), "blank marker");
          if (phase === "blank")
            check(
              lane.querySelector("span").textContent === blank + " ms",
              "blank caption",
            );
        }
      }
      return points.size * methods.length;
    },
    { methods, row },
  );
  return samples;
}

async function test() {
  const server = require("node:http").createServer((req, res) => {
    const pathname = new URL(req.url, "http://localhost").pathname;
    const name = pathname.slice(prefix.length);
    if (!pathname.startsWith(prefix) || !approved.has(name))
      return res.writeHead(404).end();
    const type = {
      ".html": "text/html; charset=utf-8",
      ".css": "text/css",
      ".js": "text/javascript",
      ".svg": "image/svg+xml",
      ".py": "text/plain",
    };
    res.writeHead(200, { "Content-Type": type[path.extname(name)] });
    res.end(read(name));
  });
  const browser = await chromium.launch();
  const errors = [];
  let layouts = 0,
    samples = 0;
  try {
    server.listen(0, "127.0.0.1");
    await require("node:events").once(server, "listening");
    const site = "http://127.0.0.1:" + server.address().port + prefix;
    const page = await browser.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url();
      const root = [folder, site].find((v) => url.startsWith(v));
      const name = root && url.slice(root.length).split(/[?#]/, 1)[0];
      if (!approved.has(name)) {
        errors.push(url);
        return route.abort();
      }
      return route.continue();
    });
    for (const root of [folder, site]) {
      await page.goto(
        root + lab + (root === site ? "?lang=en" : "") + "#proof",
      );
      assert(await page.isVisible("#proof"));
      const source = await page.evaluate(() => window.OFFERWATCH_PROOF);
      assert.equal(source.ttl, 450);
      assert.equal(source.period, 120);
      assert.deepEqual(
        source.rows.map((row) => row.run + "-" + row.case).sort(),
        ["first", "repeat"]
          .flatMap((run) => cases.map((k) => run + "-" + k))
          .sort(),
      );
      assert.equal(
        await page.getAttribute(".proof-download a", "href"),
        checker,
      );
      assert.deepEqual(
        await page
          .locator("#proofCase option")
          .evaluateAll((opts) => opts.map((o) => o.value)),
        cases,
      );
      await page.click("#proof summary");
      for (const lang of ["ko", "en"]) {
        if ((await page.getAttribute("html", "lang")) !== lang)
          await page.click("#language");
        for (const row of source.rows) {
          samples += await compare(page, row);
          const text = await page.innerText("#proof");
          assert.equal(/[가-힣]/.test(text), lang === "ko");
          assert(!/undefined|NaN/.test(text));
        }
        for (const width of [
          320, 360, 361, 390, 476, 595, 768, 775, 776, 820, 970, 1280,
        ]) {
          await page.setViewportSize({ width, height: 880 });
          const overflow = await page.evaluate(() =>
            [...document.querySelectorAll("#proof, #proof *")]
              .filter(
                (el) =>
                  el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1,
              )
              .map((el) => el.tagName + "#" + el.id),
          );
          assert.deepEqual(overflow, [], lang + " " + width + " wide");
          layouts++;
        }
        await page.locator("#proofClock").press("Home");
        assert.equal(await page.textContent("#proofTime"), "0 ms");
        await page.click("#proofPlay");
        await page.waitForFunction(
          () => Number(document.querySelector("#proofClock").value) > 100,
        );
        await page.click("#proofPlay");
        const time = await page.inputValue("#proofClock");
        await page.waitForTimeout(80);
        assert.equal(await page.inputValue("#proofClock"), time);
        const choice = await page.inputValue("#proofCase");
        await page.click("#language");
        assert.equal(await page.inputValue("#proofClock"), time);
        assert.equal(await page.inputValue("#proofCase"), choice);
      }
      if (root === site) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          page.click(".proof-download a"),
        ]);
        assert.equal(await file.failure(), null);
        assert.equal(file.suggestedFilename(), path.basename(checker));
        assert.deepEqual(fs.readFileSync(await file.path()), read(checker));
        await file.delete();
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      "OfferWatch source timing verified",
      samples,
      "lane checks,",
      layouts,
      "layouts, playback, keyboard and checker bytes.",
    );
  } finally {
    server.close();
    await browser.close();
  }
}
test().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
