"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-wake.ko.html");
const filename = "OfferWatch-Changes.zip";
const html = fs.readFileSync(file, "utf8");
const zip = Buffer.from(
  html.match(/const kit="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const data = JSON.parse(html.match(/const data=(\{.*\});/)[1]);
const modes = ["signal", "fast", "late", "lost"];
const options = {
  loss: ["all", "individual", "station"],
  delay: ["0", "1", "6"],
  baseline: ["daily", "noon", "six", "twenty"],
};

function source(expression) {
  return execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "from optional import lantern_latch_pulse_wake_kit as k\nimport json,sys\nsys.stdout.buffer.write(" +
        expression +
        ")",
    ],
    { cwd: root, timeout: 20000, stdio: ["ignore", "pipe", "pipe"] },
  );
}

test("the offline Korean page has a single pinned script and stylesheet and no network access", () => {
  assert.match(html, /<html lang="ko">/);
  const policies = [
    ...html.matchAll(/http-equiv="Content-Security-Policy" content="([^"]+)"/g),
  ];
  assert.equal(policies.length, 1);
  const hashes = ["style", "script"].map((tag) => {
    const bodies = [
      ...html.matchAll(
        new RegExp("<" + tag + "\\b([^>]*)>(.*?)</" + tag + ">", "gs"),
      ),
    ];
    assert.equal(bodies.length, 1);
    assert.equal(bodies[0][1], "");
    assert.ok(policies[0].index < bodies[0].index);
    return (
      tag +
      "-src 'sha256-" +
      createHash("sha256").update(bodies[0][2]).digest("base64") +
      "'"
    );
  });
  assert.equal(
    policies[0][1],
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
    /(?:@@|<(?:iframe|form|object|embed|base)\b|\s(?:src|srcset|href|on\w+)\s*=|innerHTML|localStorage|sessionStorage|indexedDB|XMLHttpRequest|fetch\s*\(|\.sendBeacon|WebSocket)/i,
  );
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const id of [
    "get",
    "modes",
    "lag",
    "hits",
    "checks",
    "carts",
    "baseMiss",
    "signalMiss",
    ...Object.keys(options),
  ]) {
    assert.ok(ids.includes(id), "missing #" + id);
  }
  assert.deepEqual(
    [...html.matchAll(/<button\b[^>]*\bdata-arm="([^"]+)"/g)].map((m) => m[1]),
    modes,
  );
  assert.ok(
    source("k.render()").equals(Buffer.from(html)),
    "Rebuild the offline wake page",
  );
});

test("embedded timings and opportunities match the pinned Woo and diesel evidence", () => {
  assert.deepEqual(
    data,
    JSON.parse(source("json.dumps(k.build_data()).encode()")),
  );
  assert.deepEqual(data.relay.costs["5"].individual.conditional, [10249, 377167, 12, 630]);
  assert.deepEqual(data.relay.sizes["1"], [46270, 269570, 27253, 15347]);
  assert.deepEqual(data.relay.screens["2"], [3732, 2]);
  const live = modes.map((name) => data.live[name]);
  assert.deepEqual(
    live.map((row) => [row.lag, row.hit, row.checks, row.carts]),
    [
      [781, 2, 3, 2],
      [3734, 2, 4, 2],
      [7015, 1, 3, 1],
      [11721, 1, 2, 1],
    ],
  );
  assert.deepEqual(data.ends, [6591, 29591]);
  for (const row of live) {
    assert.ok(row.wake < row.lag);
    assert.deepEqual(
      row.shown,
      data.ends.map((ms) => row.lag < ms),
    );
    assert.equal(row.shown.filter(Boolean).length, row.hit);
  }
  assert.deepEqual(data.replay, {
    current: [1, 2, 0],
    recent: [1, 2, 1],
    peaks: [2, 2, 2],
    wide: [1, 1, 1],
  });
  const { fixed, daily_plus, episodes, drops } = data.field;
  assert.equal(episodes, 10021);
  assert.deepEqual(
    options.baseline.map((key) => fixed[key].ended),
    [1954, 508, 172, 782],
  );
  assert.equal(daily_plus.all[1].ended, 22);
  for (const loss of options.loss) {
    for (const delay of options.delay) {
      const r = daily_plus[loss][delay];
      assert.equal(r.ended + r.active, episodes);
      assert.equal(r.visits, fixed.daily.visits + r.extra);
      assert.equal(r.lost + r.extra + r.merged + r.late, drops);
    }
  }
});

function exercise(bytes) {
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), "OfferWatch 복귀 실습 "));
  try {
    fs.writeFileSync(path.join(cwd, filename), bytes);
    const result = JSON.parse(
      execFileSync("python3", ["-I", "-B", filename, "watch", "demo"], {
        cwd,
        timeout: 20000,
        stdio: ["ignore", "pipe", "pipe"],
      }),
    );
    const relay = JSON.parse(
      execFileSync("python3", ["-I", "-B", filename, "relay", "demo"], {
        cwd, timeout: 20000, stdio: ["ignore", "pipe", "pipe"],
      }),
    );
    assert.deepEqual(relay.first, [1, 2]);
    assert.deepEqual(relay.retry_after_5s, [2]);
    assert.deepEqual(relay.after_withdrawal, []);
    assert.equal(relay.sent, false);
    const book = { origin: 42, through: 43, total: 98000 };
    assert.deepEqual(result, {
      changes_after_enrollment: 42,
      catalog_window_exceeded: true,
      pending: { BOOK: book, COFFEE: { origin: 3, through: 43, total: 99000 } },
      wider_budget_pending: { BOOK: book },
      unknown: [],
      may_display: false,
      sent: false,
    });
    assert.deepEqual(fs.readdirSync(cwd), [filename]);
  } finally {
    fs.rmSync(cwd, { recursive: true, force: true });
  }
}

test("the embedded ZIP matches the source build and runs the watch demo outside the checkout", () => {
  assert.ok(source("k.kit.build()").equals(zip), "Regenerate the embedded ZIP");
  assert.match(html, /OfferWatch-Changes\.zip/);
  exercise(zip);
});

if (process.env.LANTERN_FEED_BROWSER === "1") {
  test(
    "Chromium replays all schedules offline using a keyboard, compact screens and a local ZIP",
    { timeout: 60000 },
    async () => {
      const { chromium } = require("playwright");
      const browser = await chromium.launch();
      try {
        const page = await browser.newPage({
          locale: "ko-KR",
          offline: true,
          acceptDownloads: true,
          serviceWorkers: "block",
        });
        page.setDefaultTimeout(5000);
        const url = pathToFileURL(file).href;
        const issues = [];
        page.on("request", (req) => {
          if (req.url() !== url && !req.url().startsWith("blob:"))
            issues.push(req.url());
        });
        page.on("pageerror", (error) => issues.push(error.message));
        page.on("console", (msg) => {
          if (msg.type() === "error") issues.push(msg.text());
        });
        await page.addInitScript(() => {
          window.cspViolations = [];
          document.addEventListener("securitypolicyviolation", (e) =>
            window.cspViolations.push(e.effectiveDirective),
          );
        });
        await page.goto(url);
        const buttons = page.locator("#modes button[data-arm]");
        assert.deepEqual(
          await buttons.evaluateAll((els) => els.map((el) => el.dataset.arm)),
          modes,
        );
        const text = async (id) =>
          (await page.locator("#" + id).textContent()).trim();
        async function checkMode(name) {
          const row = data.live[name];
          assert.deepEqual(
            await buttons.evaluateAll((els) =>
              els.map((el) => el.getAttribute("aria-pressed")),
            ),
            modes.map((mode) => String(mode === name)),
          );
          assert.equal(await text("lag"), (row.lag / 1000).toFixed(3) + "초");
          assert.equal(await text("hits"), row.hit + " / 2건");
          assert.equal(await text("checks"), row.checks + "회");
          assert.equal(await text("carts"), row.carts + "회");
        }
        async function checkField(baseline, loss, delay) {
          const count = (n) => n.toLocaleString("ko-KR") + "건";
          assert.equal(
            await text("baseMiss"),
            count(data.field.fixed[baseline].ended),
          );
          assert.equal(
            await text("signalMiss"),
            count(data.field.daily_plus[loss][delay].ended),
          );
        }
        async function checkWidth() {
          assert.ok(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            "overflow at " + page.viewportSize().width,
          );
        }
        await checkMode("signal");
        await checkField("daily", "all", "1");
        for (const [id, keys] of Object.entries(options)) {
          const select = page.locator("select#" + id);
          assert.deepEqual(
            (
              await select
                .locator("option")
                .evaluateAll((els) => els.map((el) => el.value))
            ).sort(),
            [...keys].sort(),
          );
          assert.ok(
            await select.evaluate((el) =>
              Boolean(
                el.labels.length ||
                el.getAttribute("aria-label") ||
                el.getAttribute("aria-labelledby"),
              ),
            ),
          );
        }
        await buttons.first().focus();
        for (const [i, name] of modes.entries()) {
          if (i) await page.keyboard.press("Tab");
          assert.ok(
            await buttons
              .nth(i)
              .evaluate((el) => el === document.activeElement),
          );
          await page.keyboard.press(i % 2 ? "Enter" : "Space");
          await checkMode(name);
        }
        for (const width of [320, 360, 375, 412, 720, 768, 1024, 1440]) {
          await page.setViewportSize({ width, height: 820 });
          await checkWidth();
          const controls = page.locator(
            "#modes button, #get, select",
          );
          assert.ok(
            await controls.evaluateAll((els) =>
              els.every((el) => el.getBoundingClientRect().height >= 44),
            ),
            "short control at " + width,
          );
        }
        await page.setViewportSize({ width: 320, height: 800 });
        for (const baseline of options.baseline) {
          await page.selectOption("#baseline", baseline);
          for (const loss of options.loss) {
            await page.selectOption("#loss", loss);
            for (const delay of options.delay) {
              await page.selectOption("#delay", delay);
              await checkField(baseline, loss, delay);
              await checkWidth();
            }
          }
        }
        await checkMode("lost");
        for (const [i, name] of modes.entries()) {
          await buttons.nth(i).click();
          await checkMode(name);
          await checkField("twenty", "station", "6");
          await checkWidth();
        }
        for (const [key, [lag, shown]] of Object.entries(data.relay.screens)) {
          await page.selectOption("#receipt", key);
          assert.equal(await text("relayLag"), (lag / 1000).toFixed(3) + "초");
          assert.equal(await text("relayShown"), shown + " / 2건");
          await checkWidth();
        }
        const fmt = (n) => n.toLocaleString("ko-KR");
        for (const [delay, modes] of Object.entries(data.relay.costs)) {
          await page.selectOption("#routeLag", delay);
          for (const [loss, scores] of Object.entries(modes)) {
            await page.selectOption("#routeLoss", loss);
            const keys = ["drops", "crossing", "repeat", "conditional"];
            assert.deepEqual(
              await page.locator("#policies td").allTextContents(),
              keys.flatMap((key) => scores[key].slice(0, 3).map(fmt)),
            );
            assert.ok((await text("matched")).includes(fmt(scores.conditional[3]) + "건"));
            const compare = data.relay.budget[delay][loss];
            assert.equal(await page.locator("#budgetTest").isVisible(), Boolean(compare));
            for (const [k, [n, missed, better, worse]] of Object.entries(compare || {})) {
              await page.selectOption("#credit", k);
              const result = await text("decision");
              assert.ok(result.includes(fmt(n) + "회 정기 확인으로 " + fmt(missed) + "건"));
              assert.ok(result.includes(fmt(better) + "곳, 더 놓친 곳은 " + fmt(worse) + "곳"));
              await checkWidth();
            }
            const message = await text("relayMsg");
            if (loss === "individual") {
              assert.ok(message.includes(fmt(scores.crossing[2] - scores.conditional[2]) + "건"));
            } else {
              assert.ok(message.includes(loss === "all" ? "필요가 없" : "같은 장애"));
            }
            await checkWidth();
          }
        }
        for (const [n, row] of Object.entries(data.relay.sizes)) {
          await page.selectOption("#watchCount", n);
          assert.deepEqual(
            await page.locator("#routeBars b").allTextContents(),
            row.slice(1).map((item) => fmt(item) + "회"),
          );
          assert.ok((await text("saving")).includes(fmt(row[0]) + "대"));
          await checkWidth();
        }
        const get = page.locator("#get");
        await get.focus();
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          page.keyboard.press("Enter"),
        ]);
        assert.equal(download.suggestedFilename(), filename);
        const bytes = fs.readFileSync(await download.path());
        assert.ok(bytes.equals(zip));
        exercise(bytes);
        assert.deepEqual(await page.evaluate(() => window.cspViolations), []);
        assert.deepEqual(issues, []);
      } finally {
        await browser.close();
      }
    },
  );
}
