"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-pace.ko.html");
const html = fs.readFileSync(file, "utf8");
const archive = Buffer.from(
  html.match(/const archive="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const data = JSON.parse(html.match(/const measured=(\{[^\n]*\});/)[1]);
const name = "OfferWatch-Pace.pyz";
const digest = (raw, fmt) => createHash("sha256").update(raw).digest(fmt);
const config = { cwd: root, timeout: 20000, stdio: ["ignore", "pipe", "pipe"] };

test("published page and offline program reproduce from source", () => {
  const rendered = execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "from optional import lantern_latch_pulse_pace_page as p; import sys; sys.stdout.buffer.write(p.render())",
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

test("six price panels, both screen budgets and transfer costs stay separate", () => {
  const { market, lab, cost } = data;
  for (const [sum, a, b] of [
    ["new_all", "mar_all", "may_all"],
    ["next", "apr25", "apr26"],
    ["rotate_single", "may25_single", "mar26_single"],
  ]) {
    assert.equal(market[sum].episodes, market[a].episodes + market[b].episodes);
    for (const [key, row] of Object.entries(market[sum].arms)) {
      assert.deepEqual(
        row,
        market[a].arms[key].map((x, i) => x + market[b].arms[key][i]),
      );
      assert.equal(row[0] + row[1], market[sum].episodes);
    }
  }
  assert.deepEqual(
    market.new_all.arms.pool_range,
    [22124, 1185, 16844, 34647, 3430841, 386934, 216],
  );
  assert.deepEqual(
    market.next.arms.global,
    [22504, 1175, 17104, 33731, 3528656, 378698, 264],
  );
  assert.deepEqual(
    market.rotate_single.arms.range,
    [1753, 9, 15692, 25691, 3164205, 276074, 0],
  );
  assert.equal(market.rotate_single.arms.periodic[1], 436);
  assert.equal(market.apr25.arms.global[1], 0);
  assert.equal(market.next.arms.late[1], 4127);
  assert.equal(cost.episodes, market.next.episodes + market.new_all.episodes);
  assert.equal(cost.arms.delta.bytes, 2627994);
  assert.equal(cost.arms.direct.bytes, 1859680);
  assert.equal(cost.arms.late.missed, 11835);
  assert.equal(cost.arms.lost.missed, 1578);
  for (const arm of Object.values(cost.arms)) {
    assert.equal(arm.found + arm.missed, cost.episodes);
    assert.equal(arm.bytes + 64 * arm.frames, arm.with64);
  }
  assert.deepEqual(lab.once.arms.range, [12, 15, 12011, 25]);
  assert.deepEqual(lab.direct.arms.direct, [15, 15, 671, 25]);
  for (const run of Object.values(lab)) {
    assert.equal(Object.keys(run.detail).length, 17);
    for (const [k, [hits, total]] of Object.entries(run.arms)) {
      assert.deepEqual(
        Object.values(run.detail).reduce(
          ([h, t], d) => [h + d[k][0], t + d[k][1]],
          [0, 0],
        ),
        [hits, total],
      );
    }
  }
});

const browser = process.env.LANTERN_FEED_BROWSER === "1";
test(
  "70 demo settings, 36 screen views, 50 price comparisons, keyboard download and no outgoing requests",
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

      assert.equal(await text("outcome"), "1건 중 1건 발견");
      for (const [example, d] of Object.entries(data.demo)) {
        await page.selectOption("#example", example);
        for (const [cap, rows] of Object.entries(d.caps)) {
          await page.selectOption("#cap", cap);
          for (const [i, row] of rows.entries()) {
            await page.selectOption("#reads", String(i + 1));
            assert.deepEqual(
              await page
                .locator("#timeline .track:not(.price)")
                .evaluateAll((els) =>
                  els.map((e) => [
                    Array.from(e.querySelectorAll(".tick")).flatMap((c, p) =>
                      c.classList.contains("read") ||
                      c.classList.contains("hit")
                        ? [p + 1]
                        : [],
                    ),
                    e.querySelectorAll(".hit").length,
                    e.querySelector("strong").textContent,
                  ]),
                ),
              Object.values(row.policies).map(([positions, hits]) => [
                positions,
                hits,
                hits + " / " + row.episodes + "건",
              ]),
            );
          }
        }
      }
      for (const [mode, d] of Object.entries(data.lab)) {
        await page.selectOption("#run", mode);
        for (const [name, values] of Object.entries({
          all: d.arms,
          ...d.detail,
        })) {
          await page.selectOption("#scenario", name);
          assert.deepEqual(
            await page
              .locator("#boards progress")
              .evaluateAll((els) => els.map((p) => [p.value, p.max])),
            Object.values(values).map(([hits, n]) => [hits, n || 1]),
          );
        }
      }
      for (const [key, d] of Object.entries(data.market)) {
        const [panel, sample] = key.split("_");
        await page.selectOption("#panel", panel);
        const rotate = ["rotate", "may25", "mar26"].includes(panel);
        assert.equal(
          await page.locator("#watchLabel").isHidden(),
          !sample || rotate,
        );
        assert.equal(await page.locator("#rotateLabel").isHidden(), !rotate);
        if (sample)
          await page.selectOption(rotate ? "#selection" : "#sample", sample);
        for (const n of [0, 64]) {
          await page.selectOption("#overhead", String(n));
          const [hits, miss, reads, signals, bytes, hint] =
            d.arms[
              sample === "single" ? "range" : sample ? "pool_range" : "global"
            ];
          assert.deepEqual(
            await page
              .locator("#rows .line.chosen span")
              .evaluateAll((els) =>
                els.map((e) =>
                  Number(e.lastChild.textContent.replace(/[^0-9]/g, "")),
                ),
              ),
            [hits, miss, reads, bytes + hint + n * (reads + signals)],
          );
          assert.ok(
            (await text("costGrid")).includes(
              data.cost.arms.direct[n ? "with64" : "bytes"].toLocaleString(
                "ko-KR",
              ) + " B",
            ),
          );
          assert.doesNotMatch(await text("rows"), /undefined|NaN/);
        }
      }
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

      assert.equal(demo.sent, false);
      assert.equal(demo.may_display, false);
      for (const [name, v] of Object.entries(demo.policies)) {
        assert.deepEqual(
          [v.reads, v.caught, v.hint_bytes, v.on_start],
          data.demo.short.caps[100000][0].policies[name],
        );
      }
      const cost = JSON.parse(
        execFileSync("python3", ["-I", "-B", saved, "cost-demo"], config),
      );
      assert.equal(cost.sent, false);
      assert.equal(cost.may_display, false);
      assert.deepEqual(cost.arms.direct, {
        frames: 4,
        bytes: 104,
        with64: 360,
        found: 1,
      });
      assert.deepEqual(errors, []);
    } finally {
      await app.close();
    }
  },
);
