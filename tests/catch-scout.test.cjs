"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");

const file = join(__dirname, "..", "docs", "catch-scout.ko.html");
const html = readFileSync(file, "utf8");
const payload = JSON.parse(
  Buffer.from(html.match(/data-kit="([a-zA-Z0-9+/=]+)"/)[1], "base64"),
);
const sha = (data, format = "hex") =>
  createHash("sha256").update(data).digest(format);
const format = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 })
  .format;
const names = {
  none: "정기 확인만",
  fixed_1: "첫 시간대 고정",
  fixed_2: "둘째 시간대 고정",
  private: "한도 진입 신호",
  independent: "신호와 전체 예약",
  learned: "신호와 선택 예약",
};
const arms = [
  "html_event",
  "table_event",
  "follow_event",
  "html_fast",
  "table_fast",
  "follow_fast",
  "follow_slow",
  "follow_poll",
];
const channels = {
  event: ["event"],
  fast: ["event", "fast"],
  slow: ["event", "slow"],
  poll: ["fast"],
};

test("Scout pins offline content, the measured CLI and all three guides", () => {
  assert.ok(html.includes("default-src 'none'; connect-src 'none';"));
  assert.doesNotMatch(
    html,
    /\b(innerHTML|Notification|localStorage|sessionStorage|indexedDB|eval|WebSocket|sendBeacon|XMLHttpRequest)\b|\bsrc="|\bfetch\s*\(/,
  );
  const blocks = [...html.matchAll(/<(style|script)>([\s\S]*?)<\/\1>/g)];
  assert.deepEqual(blocks.map(([, tag]) => tag).sort(), ["script", "style"]);
  for (const [, tag, body] of blocks)
    assert.ok(html.includes(tag + "-src 'sha256-" + sha(body, "base64") + "'"));
  assert.deepEqual(Object.keys(payload.downloads).sort(), [
    "app",
    "cart",
    "guide",
    "host",
  ]);
  const trial = require("../results/measured/catch-scout-batch.json");
  for (const [key, [name, raw]] of Object.entries(payload.downloads)) {
    const bytes = Buffer.from(raw, "base64");
    if (key === "app") {
      assert.equal(name, "OfferWatch-Scout.pyz");
      assert.equal(bytes.length, payload.size);
      assert.equal(sha(bytes), payload.sha);
      assert.equal(payload.sha, trial.sources.app);
    } else {
      const stem = { guide: "scout", host: "scout-host", cart: "finish" }[key];
      assert.equal(name, "START-" + stem.toUpperCase() + ".ko.md");
      assert.ok(
        bytes.equals(
          readFileSync(
            join(__dirname, "..", "pilot", "catch-" + stem + ".ko.md"),
          ),
        ),
      );
    }
  }
});

test("Each Scout cell agrees with the recorded WooCommerce prices, pixel intervals and reads", () => {
  const shop = require("../results/measured/catch-scout-shop.json");
  assert.equal(shop.cases.length, 16);
  assert.deepEqual(
    Object.keys(payload.cases).sort(),
    shop.cases.map((c) => c.case).sort(),
  );
  const totals = arms.map(() => ({
    timely: 0,
    eligible: 0,
    entry_5s: 0,
    bytes: 0,
  }));
  for (const row of shop.cases) {
    const item = payload.cases[row.case];
    const eligible = !["same", "equal", "shipping", "withdrawn"].includes(
      row.case,
    );
    const prices = row.steps.map((s) => s.carts.SKU0000[1].total);
    const crossing = prices.findIndex(
      (price, i) => i > 0 && prices[i - 1] > 100000 && price <= 100000,
    );
    assert.deepEqual(item.prices, prices);
    assert.equal(item.eligible, eligible);
    assert.equal(item.runs.length, arms.length);
    for (const [i, arm] of arms.entries()) {
      const samples = row.screens[arm].samples;
      const first = samples.findIndex(([, label]) =>
        label.startsWith("SKU0000="),
      );
      const end =
        first < 0
          ? -1
          : samples.findIndex(([, label], j) => j > first && label === "blank");
      const totalsForArm = totals[i];
      const ms = first < 0 ? 0 : samples[end - 1][0] - samples[first][2];
      const timely = eligible && ms >= 3000;
      const started = timely ? row.steps[crossing].edit[1].at : null;
      const entry = timely && samples[end][2] - started < 5000;
      assert.deepEqual(
        item.runs[i],
        {
          ms,
          timely,
          entry,
          arrival: timely ? samples[first][2] - started : null,
        },
        row.case + " " + arm,
      );
      totalsForArm.eligible += Number(eligible);
      totalsForArm.timely += Number(timely);
      totalsForArm.entry_5s += Number(entry);
      for (const name of channels[arm.split("_")[1]]) {
        const log = row.traffic[name];
        totalsForArm.bytes += log.sent_bytes + log.received_bytes;
      }
      totalsForArm.bytes += row.steps[0].visit.readers[arm][1].bytes;
      for (const step of row.steps.slice(1))
        for (const batch of step.visit.batches)
          totalsForArm.bytes += batch.readers[arm]?.[1].bytes ?? 0;
    }
  }
  assert.deepEqual(payload.stats, totals);
  assert.deepEqual(
    totals.map((t) => t.timely),
    [4, 6, 6, 10, 11, 11, 6, 11],
  );
  assert.deepEqual(
    totals.map((t) => t.entry_5s),
    [3, 5, 5, 10, 11, 11, 6, 11],
  );
});

test("The two caps and five policies use the archived historical trials", () => {
  const {
    caps,
    population,
  } = require("../results/measured/catch-scout-history.json");
  assert.equal(payload.population, population.registrations);
  assert.deepEqual(Object.keys(payload.history), ["95", "100"]);
  for (const [cap, table] of Object.entries(payload.history)) {
    const report = caps[cap].report;
    assert.equal(table.eligible, report.eligible);
    assert.equal(table.base, report.ordinary_first);
    assert.equal(table.fixed, report.trained_fixed);
    assert.deepEqual(Object.keys(table.conditions).sort(), [
      "disconnected",
      "ideal",
      "lag",
      "loss",
      "mixed",
    ]);
    for (const [name, values] of Object.entries(table.conditions)) {
      for (const method of ["private", "independent", "learned", table.fixed]) {
        const arm = report.scenarios[name].arms[method];
        assert.deepEqual(
          values[method],
          ["rescued", "attempts", "signals"].map(
            (field) => arm[field] / arm.weight,
          ),
        );
      }
    }
  }
});

test(
  "Offline Scout selects every case and policy, downloads byte-for-byte and fits small screens",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 50000 },
  async () => {
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        acceptDownloads: true,
      });
      page.setDefaultTimeout(5000);
      const errors = [];
      page.on("pageerror", (err) => errors.push(err.message));
      page.on("console", (item) => {
        if (item.type() === "error") errors.push(item.text());
      });
      page.on("request", (request) => {
        if (!/^(blob:|file:)/.test(request.url())) errors.push(request.url());
      });
      await page.goto(pathToFileURL(file).href);
      assert.deepEqual(errors, []);
      const options = async (id) =>
        (
          await page
            .locator(id + " option")
            .evaluateAll((nodes) => nodes.map((n) => n.value))
        ).sort();
      assert.equal(await page.inputValue("#case"), "drop_short");
      assert.deepEqual(
        await options("#case"),
        Object.keys(payload.cases).sort(),
      );
      assert.deepEqual(await options("#metric"), ["entry", "timely"]);
      assert.deepEqual(await options("#cap"), ["100", "95"]);
      assert.deepEqual(await options("#condition"), [
        "disconnected",
        "ideal",
        "lag",
        "loss",
        "mixed",
      ]);
      assert.deepEqual(await options("#quota"), ["0", "1000", "2", "55"]);
      const table = page.locator("#results tbody > tr");
      const rowData = (table) =>
        table.evaluateAll((rows) =>
          rows.map((row) =>
            Array.from(row.querySelectorAll("td"), (cell) =>
              cell.textContent.trim(),
            ),
          ),
        );
      assert.equal(await table.count(), 8);
      const methods = [
        "현재가 HTML · 신호",
        "이력 HTML · 신호",
        "구조화 이력 · 신호",
        "현재가 HTML · 신호 + 300ms",
        "이력 HTML · 신호 + 300ms",
        "구조화 이력 · 신호 + 300ms",
        "구조화 이력 · 신호 + 5초",
        "구조화 이력 · 300ms만",
      ];
      assert.equal(await page.getAttribute("#decision", "aria-live"), "polite");
      assert.equal(await page.getAttribute("#story", "aria-live"), "polite");
      for (const metric of ["timely", "entry"]) {
        await page.selectOption("#metric", metric);
        for (const [name, item] of Object.entries(payload.cases)) {
          await page.selectOption("#case", name);
          assert.equal(
            await page.textContent("#story b"),
            item.prices.map((n) => format(n) + "원").join(" → "),
          );
          const rows = await rowData(table);
          assert.equal(rows.length, arms.length);
          for (const [i, row] of rows.entries()) {
            assert.equal(row.length, 4);
            const label = [metric, name, arms[i]].join(" ");
            assert.equal(row[0], methods[i], label);
            const stats = payload.stats[i];
            const count = metric === "timely" ? stats.timely : stats.entry_5s;
            assert.equal(
              row[2].replace(/\s/g, ""),
              count + "/" + stats.eligible,
              label,
            );
            assert.equal(row[3], format(stats.bytes), label);
            const run = item.runs[i];
            const miss = run.timely ? "기한 초과" : "놓침";
            const expected = run[metric]
              ? format(run.ms / 1000) + "초 표시"
              : item.eligible
                ? miss
                : "정상 보류";
            assert.equal(row[1], expected, label);
          }
        }
      }
      for (const [cap, table] of Object.entries(payload.history)) {
        await page.selectOption("#cap", cap);
        for (const name of Object.keys(table.conditions)) {
          await page.selectOption("#condition", name);
          for (const quota of ["0", "2", "55", "1000"]) {
            await page.selectOption("#quota", quota);
            const text = (await page.innerText("#decision")).trim();
            assert.doesNotMatch(text, /NaN|undefined|Infinity|null/);
            const choices = [
              table.fixed,
              "private",
              "learned",
              "independent",
            ].map((k) => [k, ...table.conditions[name][k]]);
            const budget = (payload.population * Number(quota)) / 1000;
            const expected = choices.map(([key, won, attempts, signals]) => [
              names[key],
              format(won),
              format(attempts) + (attempts > budget ? " 초과" : ""),
              format(signals),
            ]);
            const label = [cap, name, quota].join(" ");
            assert.deepEqual(
              await rowData(page.locator("#choices tr")),
              expected,
              label,
            );
            // Independently rank feasible options by recoveries, attempts, then signal cost.
            const winner = choices
              .filter(([, won, used]) => won > 0 && used <= budget)
              .sort((a, b) => b[1] - a[1] || a[2] - b[2] || a[3] - b[3])[0] ?? [
              "none",
              0,
              0,
              0,
            ];
            const [method, won, used, signals] = winner;
            assert.equal(
              await page.textContent("#decision b"),
              names[method] + " · 추가 회복 " + format(won) + "건",
              label,
            );
            assert.ok(
              text.includes("총 " + format(table.base + won) + "건"),
              label,
            );
            assert.ok(
              text.includes(
                "추가 조회 " +
                  format(used) +
                  "회, 가격 신호 " +
                  format(signals) +
                  "건",
              ),
              label,
            );
            assert.equal(
              text.includes("복구할 수 없습니다"),
              name === "disconnected",
              label,
            );
          }
        }
      }
      for (const width of [
        320, 360, 393, 540, 768, 920, 981, 1024, 1220, 1600,
      ]) {
        await page.setViewportSize({ width, height: 900 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width),
        );
      }
      for (const [key, [name, raw]] of Object.entries(payload.downloads)) {
        const button = page.locator('[data-get="' + key + '"]').first();
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          key === "app" ? button.press("Enter") : button.click(),
        ]);
        assert.match(download.url(), /^blob:/);
        assert.equal(download.suggestedFilename(), name);
        assert.ok(
          readFileSync(await download.path()).equals(
            Buffer.from(raw, "base64"),
          ),
        );
      }
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
