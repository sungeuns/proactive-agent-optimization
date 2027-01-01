"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  url = require("node:url");
const root = path.join(__dirname, ".."),
  m = require("../docs/lantern-persist.js");
const load = (name) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/lantern-persist" + name + ".json"),
    ),
  );
test("all 120 agent outcomes and HTTP counts match the recorded carts and display samples", () => {
  const doc = load("");
  assert.equal(doc.rows.length, m.situations.length);
  doc.rows.forEach((r, i) => {
    assert.equal(r.kind, m.situations[i][0]);
    for (const p of m.paths)
      for (const fmt of ["html", "json"]) {
        const key = fmt + "_" + p,
          log = r.arms[key];
        const observed = {
          hit: r.lanes?.[key]?.ms >= 500,
          opportunity: !!r.probes.length && !r.wire.revoked,
          http:
            r.baseline[key].reads.length +
            log.reads.length +
            2 * Number(!!log.cart),
        };
        assert.deepEqual(m.outcome(i, p), observed);
      }
  });
  assert.deepEqual(
    m.audit(Array(12).fill("1")).map((d) => [d.hits, d.http, d.total]),
    [
      [5, 33, 10],
      [7, 41, 10],
      [6, 37, 10],
      [8, 45, 10],
      [9, 50, 10],
    ],
  );
});
test("silent sessions, zero opportunity, missing sends and deadline losses", () => {
  const few = Array(12).fill("0");
  few[11] = "10000";
  few[10] = "1";
  const no = m.audit(few);
  assert.deepEqual(no[4], { hits: 0, total: 0, http: 20001 });
  few[8] = "23";
  few[9] = "7";
  const result = m.audit(few);
  assert.deepEqual(result[4], { hits: 23, total: 30, http: 20130 });
  assert.equal(result[3].hits, 0);
});
test("broker bytes and amortized sender cost", () => {
  const data = load("-broker").summary.trials_split_default;
  for (const key of ["resume", "resume_focus"]) {
    const from = data.readers[key].bytes;
    for (const n of [1, 2, 1000, 1000000]) {
      const { current, fresh, ratio, device } = m.traffic(
        String(n),
        String(from),
      );
      assert.equal(current, data.seller_bytes + from * n);
      assert.equal(fresh, data.seller_bytes + data.readers.focus.bytes * n);
      assert.ok(device > ratio && ratio > 1);
    }
  }
});
test("only plain bounded decimal counts are accepted", () => {
  for (const k of [
    "",
    "-1",
    "0.1",
    true,
    null,
    "3.0",
    "01",
    " 1",
    "1e3",
    "1/2",
    {},
    "4\n",
    "1000001",
  ]) {
    assert.throws(() => m.audit(Array(12).fill(k)));
    assert.throws(() => m.traffic(k, "1030"));
  }
  assert.throws(() => m.audit(Array(11).fill("0")));
  assert.throws(() => m.traffic("0", "1030"));
  assert.throws(() => m.traffic("1", "0"));
  assert.throws(() => m.outcome(12, "audit"));
  assert.throws(() => m.outcome(0, "unknown"));
});
test("same topic, original registration included, exact breakpoints at every modeled volume", () => {
  const { summary } = load("-burst");
  assert.equal(summary.length, 12);
  for (const row of summary) {
    const r = m.burst(String(row.updates), String(row.devices_per_mode));
    assert.equal(r.before, row.publisher_plus_readers.resume);
    assert.equal(r.after, row.publisher_plus_readers.reset);
    assert.equal(r.ten, row.minimum_devices_model["10"]);
    assert.equal(r.hundred, row.minimum_devices_model["100"]);
  }
  for (let i = 1; i <= 512; i++) {
    const x = String(i),
      r = m.burst(x, "1");
    for (const [k, factor] of [
      [r.ten, 10],
      [r.hundred, 100],
    ]) {
      if (k === null) assert.ok(r.device <= factor);
      else {
        assert.ok(m.burst(x, String(k)).multiple >= factor);
        assert.ok(m.burst(x, String(k - 1)).multiple < factor);
      }
    }
  }
  assert.throws(() => m.burst("513", "1"));
  assert.throws(() => m.burst("1", "0"));
});
test("seeded subscriptions include the original item and every silent interval", () => {
  const data = load("-seed");
  const lines = ["updates,devices"];
  let before = 0,
    after = 0;
  for (const row of data.capture.runs) {
    const get = (mode) =>
      row.publisher[0] +
      row.publisher[1] +
      row.readers[mode].reduce(
        (x, r) =>
          x +
          r.enrol.wire[0] +
          r.enrol.wire[1] +
          r.return.wire[0] +
          r.return.wire[1],
        0,
      );
    lines.push(row.n + "," + row.readers.resume.length);
    before += get("resume");
    after += get("reset");
    assert.deepEqual(m.profile(lines.join("\n")), {
      before,
      after,
      devices: (lines.length - 1) * 2,
      rows: lines.length - 1,
      quiet: 1,
      smaller: Math.max(0, lines.length - 3),
    });
  }
  assert.deepEqual(
    m.profile("\uFEFF" + lines.join("\r\n") + "\r\n"),
    m.profile(lines.join("\n")),
  );
  for (const s of [
    "",
    "0,0",
    "513,1",
    "1,1,1",
    "0,-1",
    "$1,1",
    "1,1\n\n",
    "=1,1",
    "01,1",
    "1,1000001",
  ]) {
    assert.throws(() => m.profile("updates,devices\n" + s));
  }
  const full = "updates,devices\n" + "512,1000000\n".repeat(10000);
  assert.ok(Number.isSafeInteger(m.profile(full).before));
  assert.throws(() => m.profile(full + "1,2"));
});
if (process.env.LANTERN_PERSIST_BROWSER === "1")
  test("offline local exercise, all 12 choices and narrow screens", async () => {
    const { chromium } = require("playwright");
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        hasTouch: true,
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (e) => {
        if (e.type() === "error") errors.push(e.text());
      });
      page.on("request", (r) => requests.push(r.url()));
      const single = !!process.env.PERSIST_SINGLE;
      const href = url.pathToFileURL(
        path.join(
          root,
          single
            ? "artifacts/OfferWatch-Persist.ko.html"
            : "docs/lantern-persist.ko.html",
        ),
      ).href;
      await page.goto(href);
      assert.deepEqual(
        requests,
        single ? [href] : [href, href.replace(".ko.html", ".js")],
      );
      for (const [i, s] of m.situations.entries()) {
        await page.selectOption("#case", s[0]);
        assert.equal(await page.textContent("#title"), s[2]);
        assert.deepEqual(
          await page.locator("#detail td:nth-child(3)").allTextContents(),
          m.paths.map((p) => String(m.outcome(i, p).http)),
        );
      }
      await page.selectOption("#case", "returned");
      await page.tap("#few");
      assert.match(await page.textContent("#burst-note"), /더 작습니다/);
      await page.fill("#changes", "513");
      assert.equal(await page.isVisible("#limits"), false);
      await page.tap("#ten");
      assert.match(await page.textContent("#minimum"), /최소 255대/);
      await page.tap("#hundred");
      assert.match(await page.textContent("#multiple"), /^100\./);
      await page.fill("#agents", "4");
      assert.equal(await page.inputValue("#local"), m.sample);
      await page.fill("#local", "updates,devices\n0,2");
      assert.match(await page.textContent("#local-totals"), /288바이트/);
      await page.fill("#local", "updates,devices\n1,1\n<script>");
      assert.equal(await page.isVisible("#local-report"), false);
      assert.equal(await page.isVisible("#local-error"), true);
      await page.tap("#clear");
      assert.equal(await page.textContent("#local-totals"), "");
      await page.tap("#sample");
      assert.equal(await page.isVisible("#local-report"), true);
      assert.equal(await page.textContent("#gain"), "+4건");
      await page.tap("#many");
      assert.match(await page.textContent("#trade"), /10,004/);
      await page.tap("#none");
      assert.equal(await page.textContent("#gain"), "+0건");
      await page.fill("#n8", "1");
      assert.equal(await page.textContent("#gain"), "+1건");
      await page.fill("#n7", "bad");
      assert.equal(await page.isVisible("#impact"), false);
      await page.fill("#readers", "0");
      assert.equal(await page.isVisible("#expense"), false);
      await page.fill("#readers", "100");
      await page.selectOption("#from", "53381");
      assert.match(await page.textContent("#device"), /242.64/);
      await page.tap("#reset");
      await page.fill("#readers", "1");
      await page.selectOption("#from", "1030");
      for (const width of [
        320, 360, 390, 540, 541, 810, 820, 821, 1024, 1300,
      ]) {
        await page.setViewportSize({ width, height: 960 });
        if (single && [390, 1300].includes(width)) {
          await page.evaluate(() => {
            document.querySelector("details").open = false;
            window.scrollTo(0, 0);
          });
          await page.screenshot({
            path: "/tmp/ow-persist-155-" + width + ".png",
            fullPage: true,
          });
        }
        await page.evaluate(() => {
          document.querySelector("details").open = true;
        });
        await page.fill("#n1", "1000000");
        await page.fill("#n8", "999999");
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "width " + width,
        );
        await page.tap("#reset");
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  });
