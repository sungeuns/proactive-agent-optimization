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
const file = path.join(root, "docs/lantern-latch-pulse.ko.html");
const html = fs.readFileSync(file, "utf8");
const filename = "OfferWatch-Changes.zip";
const kit = Buffer.from(
  html.match(/const kit="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const states = JSON.parse(html.match(/const states=(\[.*\]);/)[1]);
const coffees = [99000, 100001, 98000, 99000, 99000];
const books = [102000, 99000, 102000, 102000, 102000];

function source(expression) {
  return execFileSync(
    "python3",
    [
      "-B",
      "-c",
      "from optional import lantern_latch_pulse_kit as k\nimport json,sys\n" +
        expression,
    ],
    { cwd: root, timeout: 20000, stdio: ["ignore", "pipe", "pipe"] },
  );
}

test("the single Korean page pins its sole script and stylesheet and disallows connections", () => {
  assert.match(html, /<html lang="ko">/);
  const policy = [
    ...html.matchAll(/http-equiv="Content-Security-Policy" content="([^"]+)"/g),
  ];
  assert.equal(policy.length, 1);
  const permissions = ["style", "script"].map((tag) => {
    const bodies = [
      ...html.matchAll(
        new RegExp("<" + tag + "\\b([^>]*)>(.*?)</" + tag + ">", "gs"),
      ),
    ];
    assert.equal(bodies.length, 1);
    assert.equal(bodies[0][1], "");
    assert.ok(policy[0].index < bodies[0].index);
    return (
      tag +
      "-src 'sha256-" +
      createHash("sha256").update(bodies[0][2]).digest("base64") +
      "'"
    );
  });
  assert.equal(
    policy[0][1],
    [
      "default-src 'none'",
      "connect-src 'none'",
      ...permissions,
      "base-uri 'none'",
      "form-action 'none'",
    ].join("; "),
  );
  assert.doesNotMatch(
    html,
    /(?:@@|<iframe\b|<form\b|\s(?:src|href|on\w+)=|innerHTML|localStorage|sessionStorage|indexedDB|XMLHttpRequest|fetch\(|\.sendBeacon)/i,
  );
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
});

test("the offline download is byte-identical to a fresh source build", () => {
  const built = source("sys.stdout.buffer.write(k.build())");
  assert.ok(
    built.equals(kit),
    "Rebuild the embedded ZIP from the current source",
  );
  assert.match(
    html,
    /<code>python3 -I -B OfferWatch-Changes\.zip demo<\/code>/,
  );
  assert.match(html, /link\.download="OfferWatch-Changes\.zip"/);
  assert.match(html, /실습 ZIP 받기/);
});

test("Korean day labels and both prices reproduce the folder and compact replay", () => {
  const fresh = JSON.parse(source("print(json.dumps(k.replay()))"));
  assert.deepEqual(states, fresh);
  assert.equal(states.length, 5);
  assert.match(html, /COFFEE:"커피",BOOK:"책"/);
  assert.match(html, /첫날과 오늘의 가격만 비교/);
  assert.match(html, /빠진 변화를 순서대로 복구/);
  assert.deepEqual(
    [...html.matchAll(/<button type="button">(\d일째)<\/button>/g)].map(
      (m) => m[1],
    ),
    ["2일째", "3일째", "4일째", "5일째"],
  );
  for (let i = 0; i < 5; ++i) {
    assert.deepEqual(states[i].prices, {
      COFFEE: coffees[i],
      BOOK: books[i],
      TEA: 101000,
    });
    const expected =
      i === 0
        ? {}
        : i === 1
          ? { BOOK: { origin: 2, through: 2, total: 99000 } }
          : { COFFEE: { origin: 3, through: i + 1, total: coffees[i] } };
    assert.deepEqual(states[i].work, expected);
  }
});

const traces = JSON.parse(html.match(/const trials=(\{.*\});/)[1]);

test("the scenario picker reproduces the verified WooCommerce display evidence", () => {
  assert.deepEqual(traces, JSON.parse(source("print(json.dumps(k.screens()))")));
  const rows = Object.values(traces);
  assert.equal(rows.length, 17);
  assert.equal(rows.reduce((sum, row) => sum + row.eligible, 0), 13);
  for (const [j, n] of [8, 8, 13, 13].entries()) {
    assert.equal(rows.reduce((sum, row) => sum + row.arms[j].display.length, 0), n);
    assert.deepEqual(traces.mixed.arms[j].display[0].slice(0, 2), [1, 98000]);
    assert.equal(traces.expired.arms[j].status, "expired");
  }
});

const costs = JSON.parse(html.match(/const costs=(\{.*\});/)[1]);

test("the offline cost comparison uses both verified historical panels", () => {
  assert.deepEqual(costs, JSON.parse(source("print(json.dumps(k.groups()))")));
  assert.deepEqual([costs.daily.all, costs.daily.dropped, costs.daily.hybrid],
    [216699, 7311, 1420]);
  assert.equal(costs.gap.hybrid - costs.gap.current, 38);
  assert.equal(costs.gap.overflow_2, 213);
  assert.equal(costs.weekly.episodes - costs.weekly.hybrid, 277);
});

const deadlines = JSON.parse(html.match(/const timeCases=(\{.*\});/)[1]);

test("merchant cutoffs match the item-level WooCommerce and display traces", () => {
  assert.deepEqual(deadlines, JSON.parse(source("print(json.dumps(k.deadlines()))")));
  const rows = Object.values(deadlines);
  assert.equal(rows.length, 18);
  const sum = (i, key) => rows.reduce((a, v) => a + v.arms[i][key].length, 0);
  assert.deepEqual([0, 1, 2, 3].map(i => sum(i, "checked")), [13, 11, 26, 17]);
  assert.deepEqual([0, 1, 2, 3].map(i => sum(i, "items")), [10, 8, 14, 14]);
  assert.deepEqual(deadlines.unpublished_cut.ends[0], [true, false]);
  assert.deepEqual(deadlines.unpublished_extension.ends[0], [false, true]);
  assert.deepEqual(deadlines.return_second.arms[3].items, [[1, 98000]]);
});

const recovery = JSON.parse(html.match(/const recovery=(\{.*\});/)[1]);

test("the two price-history controls reproduce equal-capacity comparisons", () => {
  assert.deepEqual(recovery, JSON.parse(source("print(json.dumps(k.recovery()))")));
  assert.deepEqual(recovery.live, {observations:40, revisions:3, heartbeats:37,
    carts:2, notifications:1, visible_ms:[561,561]});
  assert.equal(Object.keys(recovery.cases).length, 6);
  assert.deepEqual(recovery.cases["pricecatcher-1-60"].limits["8"],
    [[4080,1488,435,1425085],[4511,13,4,599928]]);
  for (const data of Object.values(recovery.cases)) {
    assert.deepEqual(Object.keys(data.limits), ["2","4","8","32"]);
    for (const pair of Object.values(data.limits)) {
      for (const [hits, unknown, missed] of pair) {
        assert.equal(hits + missed, data.starts);
        assert.ok(unknown >= missed);
      }
    }
  }
});

function exercise(bytes) {
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), "OfferWatch 실습 "));
  try {
    fs.writeFileSync(path.join(cwd, filename), bytes);
    const result = JSON.parse(
      execFileSync("python3", ["-I", "-B", filename, "demo"], {
        cwd,
        timeout: 20000,
        stdio: ["ignore", "pipe", "pipe"],
      }),
    );
    assert.deepEqual(result, {
      through: 5,
      missed_direct_updates: [2, 3, 4],
      price_changes: [2, 2, 1, 0],
      recheck: states[4].work,
      retry_before_ack: states[4].work,
      retry_after_ack: {},
      may_display: false,
      sent: false,
    });
    assert.deepEqual(fs.readdirSync(cwd), [filename]);
  } finally {
    fs.rmSync(cwd, { recursive: true, force: true });
  }
}

test("the embedded ZIP runs in isolation outside the checkout", () =>
  exercise(kit));

if (process.env.LANTERN_FEED_BROWSER === "1") {
  test(
    "keyboard replay, responsive table and offline download in Chromium",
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
        const buttons = page
          .getByRole("navigation", { name: "복귀일 선택" })
          .getByRole("button");
        const won = (n) => n.toLocaleString("ko-KR");
        const check = async (day) => {
          assert.equal(await buttons.count(), 4);
          assert.deepEqual(
            await buttons.evaluateAll((els) =>
              els.map((el) => el.getAttribute("aria-pressed")),
            ),
            [2, 3, 4, 5].map((n) => String(n === day)),
          );
          assert.deepEqual(
            await page
              .locator("#prices tr")
              .evaluateAll((rows) =>
                rows.map((row) => [...row.cells].map((c) => c.textContent)),
              ),
            [
              ["커피", ...coffees.map(won)],
              ["책", ...books.map(won)],
            ],
          );
          assert.deepEqual(
            await page.locator("table [data-today]").allTextContents(),
            [day + "일", won(coffees[day - 1]), won(books[day - 1])],
          );
          assert.equal(
            await page.locator("table [data-future]").count(),
            (5 - day) * 3,
          );
          assert.equal(
            await page.locator("#basic").textContent(),
            day === 2 ? "책 확인" : "새 할인 없음",
          );
          assert.equal(
            await page.locator("#found").textContent(),
            day === 2
              ? "책 99,000원 확인"
              : "커피 " + won(coffees[day - 1]) + "원 확인",
          );
          assert.match(
            await page.locator("#explain").textContent(),
            day === 2 ? /2일째.*100,001원/ : /3일째.*책 할인은 끝났습니다/,
          );
        };
        await check(5);
        for (const day of [2, 3, 4, 5]) {
          await page.keyboard.press("Tab");
          assert.ok(
            await buttons
              .nth(day - 2)
              .evaluate((el) => el === document.activeElement),
          );
          await page.keyboard.press(day % 2 ? "Enter" : "Space");
          await check(day);
        }
        await page.keyboard.press("Tab");
        await page.keyboard.press("Enter");
        assert.equal(await page.locator("details[open]").count(), 1);
        for (const width of [320, 360, 375, 412, 720, 721, 1024, 1440]) {
          await page.setViewportSize({ width, height: 830 });
          const box = await page.locator("#get").boundingBox();
          assert.ok(
            box.height >= 44 && box.height < 60,
            "download button wrapping at " + width,
          );
          assert.ok(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            "overflow at " + width,
          );
          assert.ok(
            await buttons.evaluateAll((els) =>
              els.every((el) => el.getBoundingClientRect().height >= 44),
            ),
          );
        }
        await page.keyboard.press("Tab");
        assert.ok(
          await page
            .locator("#get")
            .evaluate((el) => el === document.activeElement),
        );
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          page.keyboard.press("Enter"),
        ]);
        assert.equal(download.suggestedFilename(), filename);
        const bytes = fs.readFileSync(await download.path());
        assert.ok(bytes.equals(kit));
        exercise(bytes);
        await page.setViewportSize({ width: 320, height: 780 });
        const picker = page.getByRole("combobox", { name: "상황 선택", exact: true });
        assert.equal(await picker.locator("option").count(), 17);
        assert.equal(await page.locator("#baseScore").textContent(), "각 8 / 13건");
        assert.equal(await page.locator("#gapScore").textContent(), "각 13 / 13건");
        for (const [key, data] of Object.entries(traces)) {
          await picker.selectOption(key);
          const rows = page.locator("#observed tr");
          assert.equal(await rows.count(), 4);
          for (const [i, arm] of data.arms.entries()) {
            const row = rows.nth(i);
            assert.deepEqual(await row.locator("span").allTextContents(),
              arm.display.map(([n, price]) => "AB"[n] + " " + won(price) + "원"));
            assert.equal(await row.locator("td").last().textContent(), arm.gzip + " B");
            if (arm.display.length) {
              assert.equal(await row.locator("small").textContent(), arm.display[0][2] + "ms");
            } else {
              assert.ok((await row.locator("td").first().textContent()).length > 0);
            }
          }
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        }
        for (const [name, row] of Object.entries(costs)) {
          await page.selectOption("#cadence", name);
          for (const method of ["all", "conditional", "changed", "dropped", "current"]) {
            await page.selectOption("#baseline", method);
            assert.equal(await page.locator("#old").textContent(), won(row[method]) + "회");
            assert.equal(await page.locator("#new").textContent(), won(row.hybrid) + "회");
            assert.ok((await page.locator("#capacity").textContent()).includes(won(row.overflow_2)));
            assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
          }
          assert.match(await page.locator("#difference").textContent(),
            name === "daily" ? /같습니다/ : name === "gap" ? /38건/ : /54건/);
        }
        const timing = page.getByRole("combobox", { name: "마감 상황 선택", exact: true });
        assert.equal(await timing.locator("option").count(), 18);
        assert.equal(await page.locator("#earlyCount").textContent(), "장바구니 17회");
        assert.equal(await page.locator("#lateCount").textContent(), "장바구니 26회");
        assert.match(await page.locator("#earlyHits").textContent(), /조회 1회.*14\/14/);
        assert.match(await page.locator("#lateHits").textContent(), /조회 10회.*14\/14/);
        for (const [key, data] of Object.entries(deadlines)) {
          await timing.selectOption(key);
          const rows = page.locator("#timedRows tr");
          assert.equal(await rows.count(), 4);
          for (const [i, arm] of data.arms.entries()) {
            const tr = rows.nth(i);
            assert.equal(await tr.locator("td").first().textContent(),
              arm.checked.map(n => "AB"[n]).join(" · ") || "없음");
            assert.deepEqual(await tr.locator("span").allTextContents(),
              arm.items.map(([n, price]) => "AB"[n] + " " + won(price) + "원"));
          }
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        }
        for (const [name, row] of Object.entries(recovery.cases)) {
          await page.selectOption("#historyCase", name);
          for (const [limit, stats] of Object.entries(row.limits)) {
            await page.selectOption("#pairLimit", limit);
            for (const [i, prefix] of ["#run", "#peak"].entries()) {
              const [hits, held, missed, size] = stats[i];
              assert.equal(await page.locator(prefix+"Total").textContent(),
                won(hits)+" / "+won(row.starts)+"건 복구");
              assert.equal(await page.locator(prefix+"Gaps").textContent(),
                "보류 "+won(held)+"건 · 실제 진입 누락 "+won(missed)+"건");
              assert.equal(await page.locator(prefix+"Size").textContent(),
                "기록 합계 "+won(size)+" B");
            }
            assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
          }
        }
        assert.match(await page.locator("#labRun").textContent(), /40번.*37회.*561ms/);
        await picker.selectOption("mixed");
        assert.match(await page.locator("#journeys").textContent(), /품절/);
        await buttons.first().click();
        assert.equal(await picker.inputValue(), "mixed");
        await check(2);
        assert.deepEqual(await page.evaluate(() => window.cspViolations), []);
        assert.deepEqual(issues, []);
      } finally {
        await browser.close();
      }
    },
  );
}
