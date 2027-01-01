"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-tail.ko.html");
const html = fs.readFileSync(file, "utf8");
const archive = Buffer.from(
  html.match(/const archive="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const data = JSON.parse(html.match(/const measured=(\{[^\n]*\});/)[1]);
const name = "OfferWatch-Tail.pyz";
const digest = (raw, fmt) => createHash("sha256").update(raw).digest(fmt);
const config = { cwd: root, timeout: 20000, stdio: ["ignore", "pipe", "pipe"] };

test("published page and offline program reproduce from source", () => {
  const rendered = execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "from optional import lantern_latch_pulse_tail_page as p; import sys; sys.stdout.buffer.write(p.render())",
    ],
    config,
  );
  assert.equal(rendered.toString(), html);
  for (const folder of ["artifacts", ""]) {
    const p = path.join(root, folder, name);
    if (fs.existsSync(p)) assert.deepEqual(fs.readFileSync(p), archive);
  }
  assert.ok(html.includes(digest(archive, "hex")));
  const policy = html.match(
    /http-equiv="Content-Security-Policy" content="([^"]+)"/,
  )[1];
  const hashes = ["style", "script"].map((tag) => {
    const bodies = [
      ...html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs")),
    ];
    assert.equal(bodies.length, 1);
    return tag + "-src 'sha256-" + digest(bodies[0][1], "base64") + "'";
  });
  assert.equal(
    policy,
    [
      "default-src 'none'",
      "connect-src 'none'",
      ...hashes,
      "base-uri 'none'",
      "form-action 'none'",
    ].join("; "),
  );
  assert.doesNotMatch(
    html,
    /innerHTML|localStorage|sessionStorage|XMLHttpRequest|fetch\(|<form|<iframe|sendBeacon/,
  );
});

test("published retrieval and broadcast conditions agree with their original panels", () => {
  const { demo, market, screen } = data;
  assert.deepEqual(demo.skip, [2, 3]);
  assert.deepEqual(screen.all.tail4, [15, 23, 15, 15, 1322, 16]);
  assert.deepEqual(screen.all.history_html, [16, 23, 16, 15, 21622, 16]);
  assert.equal(screen.too_old.tail4[0], 0);
  assert.equal(screen.too_old.history_html[3], 0);
  assert.equal(market.sum_all.every4.vanished, 4848);
  assert.deepEqual(
    market.sum_pull.mixed.arms.resume,
    [14703, 6284, 14703, 632201, 1802761],
  );
  for (const mode of ["all", "single", "pull"]) {
    for (const [key, d] of Object.entries(market["sum_" + mode])) {
      const p = market["aug25_" + mode][key],
        q = market["jan26_" + mode][key];
      assert.equal(d.episodes, d.ceiling + d.vanished + d.no_arrival);
      for (const [arm, row] of Object.entries(d.arms)) {
        assert.equal(row[0] + row[1], d.episodes);
        assert.ok(row[2] <= row[0] && row[0] <= d.ceiling);
        assert.deepEqual(
          row,
          p.arms[arm].map((v, i) => v + q.arms[arm][i]),
        );
      }
    }
  }
});

const browser = process.env.LANTERN_FEED_BROWSER === "1";
test(
  "keyboard, local files, 22 screen scenarios, 114 panels, offline download",
  { skip: !browser, timeout: 90000 },
  async () => {
    const app = await require("playwright").chromium.launch();
    try {
      const page = await app.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(6000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!/^(file:|blob:)/.test(r.url())) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(pathToFileURL(file).href);
      const text = (sel) => page.textContent("#" + sel);

      const cells = (sel) =>
        page
          .locator("#" + sel + " .row:not(.head)")
          .evaluateAll((els) =>
            els.map((row) =>
              Array.from(row.querySelectorAll("span"), (cell) =>
                Number(cell.lastChild.textContent.replace(/[^0-9]/g, "")),
              ),
            ),
          );
      const rows = (arms, over) =>
        Object.values(arms).map((row) => [
          row[0],
          row[2],
          row[1],
          row[over ? 4 : 3],
        ]);
      const checkDemo = async () => {
        assert.match(await text("score"), /4건 중 3건/);
        assert.deepEqual(
          await cells("comparison"),
          Object.values(data.demo.arms).map((v) => [
            v.detected,
            v.exact_start,
            4 - v.detected,
            v.bytes,
          ]),
        );
      };
      await checkDemo();
      await page.locator("#ticks button").nth(1).press("Space");
      assert.equal(
        await page.locator("#ticks button").nth(1).getAttribute("aria-pressed"),
        "false",
      );
      await page.locator("#receive").press("Enter");
      assert.match(await text("score"), /4건 중 4건/);
      await page.locator("#none").press("Enter");
      assert.match(await text("score"), /4건 중 0건/);
      assert.deepEqual((await cells("comparison")).at(-1), [0, 0, 4, 0]);
      await page.locator("#return").click();
      assert.match(await text("score"), /4건 중 3건/);
      await page.locator("#demo").press("Enter");
      await checkDemo();
      const files = [120000, 99000, 99000, 120000, 98000].map((n, i) => ({
        name: "private" + i + ".csv",
        mimeType: "text/csv",
        buffer: Buffer.from(
          "id,price,shipping,availability,observed_at\nPRIVATE_SKU," +
            (n - 4000) +
            " KRW,KR:::4000 KRW,in_stock,2025-03-0" +
            (i + 1) +
            "T10:00:00Z\n",
        ),
      }));
      const select = (f) => page.setInputFiles("#files", f);
      await select([...files].reverse());
      await page.waitForSelector("#capControl:visible");
      assert.equal(await page.inputValue("#files"), "");
      assert.doesNotMatch(await page.innerText("body"), /PRIVATE_SKU|private0/);
      assert.match(await text("score"), /2건 중 2건/);
      assert.deepEqual((await cells("comparison"))[0].slice(0, 3), [2, 1, 0]);
      assert.deepEqual((await cells("comparison"))[1].slice(0, 3), [1, 1, 1]);
      await page.selectOption("#cap", "90");
      await page.selectOption("#overhead", "64");
      assert.equal((await cells("comparison"))[0][3], 4 * (64 + 16 + 2 + 3));
      await page.selectOption("#overhead", "0");
      for (const bad of [
        [files[0]],
        [files[1], files[1]],
        [files[0], { ...files[1], buffer: Buffer.from([0xff]) }],
      ]) {
        await select(bad);
        await page.waitForSelector("#status.error");
        await checkDemo();
        assert.ok(await page.locator("#capControl").isHidden());
      }
      await select(files.slice(0, 2));
      await page.waitForSelector("#capControl:visible");
      await page.locator("#clear").press("Enter");
      assert.equal(await text("status"), "");
      await checkDemo();
      for (const [name, arms] of Object.entries(data.screen)) {
        await page.selectOption("#case", name);
        assert.deepEqual(
          await cells("lab"),
          Object.values(arms).map((r) => [r[0], r[2], r[3], r[4]]),
        );
      }
      let count = 0;
      for (const [set, schedules] of Object.entries(data.market)) {
        const [month, mode] = set.split("_");
        await page.selectOption("#mode", mode);
        await page.selectOption("#month", month);
        for (const [key, d] of Object.entries(schedules)) {
          await page.selectOption("#schedule", key);
          for (const v of ["0", "64"]) {
            await page.selectOption("#cost", v);
            assert.deepEqual(await cells("market"), rows(d.arms, v === "64"));
            assert.doesNotMatch(await text("market"), /undefined|NaN/);
            count++;
          }
        }
      }
      assert.equal(count, 114);
      await page.evaluate(() =>
        document.querySelectorAll("details").forEach((el) => (el.open = true)),
      );
      for (const width of [
        320, 360, 375, 390, 540, 760, 761, 900, 1100, 1440,
      ]) {
        await page.setViewportSize({ width, height: 800 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "overflow at " + width,
        );
      }
      const pending = page.waitForEvent("download");
      await page.locator("#download").press("Enter");
      const download = await pending;
      assert.equal(download.suggestedFilename(), name);
      const saved = await download.path();
      assert.deepEqual(fs.readFileSync(saved), archive);
      const demo = JSON.parse(
        execFileSync("python3", ["-I", "-B", saved, "demo"], config),
      );

      assert.deepEqual(demo, data.demo);
      assert.deepEqual(errors, []);
    } finally {
      await app.close();
    }
  },
);
