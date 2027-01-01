"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");

const root = path.resolve(__dirname, "..");
const file = path.join(
  root,
  "docs/lantern-latch-pulse-gap-window-priority.ko.html",
);
const sources = ["retail", "diesel"];
const sizes = ["1", "10", "100", "500"];
const windows = ["2", "8", "33"];
const fmt = (n) => n.toLocaleString("ko-KR");
const units = (n) => fmt(n) + "건";

test("partial catalog controls expose both policies and explain missing observations", () => {
  const html = fs.readFileSync(file, "utf8");
  assert.match(html, /href="#partial"/);
  const section = html.match(
    /<section id="partial" aria-labelledby="partialTitle">([\s\S]*?)<\/section>/,
  )[1];
  assert.deepEqual(
    Array.from(section.matchAll(/<option value="([^"]+)"/g), (m) => m[1]),
    [...sources, ...sizes, ...windows],
  );
  assert.match(section, /aria-live="polite" aria-atomic="true"/);
  assert.match(section, /다시 나타난 첫 가격은 기준으로만/);
  assert.match(section, /실제 발송은 없습니다/);
  assert.match(section, /<button id="partialKit">/);
  assert.deepEqual(
    Array.from(
      section.matchAll(/<meter [^>]*aria-label="([^"]+)"/g),
      (m) => m[1],
    ),
    ["전체 보류로 찾은 후보", "상품별 보류로 찾은 후보"],
  );
});

function measurements(suffix = "") {
  return JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        `results/measured/lantern-latch-pulse-gap-window-overlap-partial${suffix}.json`,
      ),
      "utf8",
    ),
  );
}

test("the embedded partial data matches the six measured windows and their group sizes", () => {
  const data = measurements();
  const html = fs.readFileSync(file, "utf8");
  const embedded = JSON.parse(html.match(/const partialData = (\{.*\});/)[1]);
  assert.deepEqual(
    embedded,
    Object.fromEntries(sources.map((source) => [source, data[source].windows])),
  );
});

test("all eight first-registration scenarios use the full retail denominator", () => {
  const html = fs.readFileSync(file, "utf8");
  const block = html.match(
    /<div [^>]*id="partialRegistration">([\s\S]*?)<\/div>/,
  )[1];
  const data = measurements("-join");
  const prior = measurements().retail.windows["2"].target;
  assert.notEqual(data.totals.target, prior);
  assert.ok(block.includes(`한도 안으로 내려온 기회 ${units(prior)}`));
  assert.ok(block.includes(`감시 대상 ${fmt(data.totals.watches)}개`));
  assert.ok(block.includes(`전체 기회 ${units(data.totals.target)} 중`));
  assert.match(block, /감시 대상 밖에도 매시간 공개할 수 있는 실제 상품/);
  assert.match(block, /재등록하지 않았습니다/);
  assert.match(block, /같은 자료를 재사용한 모의 실험/);
  const expected = [];
  for (const [mode, label] of [
    ["catalog", "대상만"],
    ["continuous", "계속 발행"],
  ]) {
    for (const k of ["2", "8"]) {
      const { opening, waiting } = data.windows[k][mode];
      assert.equal(waiting.found - opening.found, waiting.additional);
      expected.push([
        `${label} · ${k}장`,
        units(opening.found),
        units(waiting.found),
        "+" + units(waiting.additional),
      ]);
      if (mode === "catalog") {
        assert.ok(
          block.includes(
            `${k}장 기준 ${fmt(waiting.enrolled)}개 중 ${fmt(waiting.closed)}개`,
          ),
        );
      }
    }
  }
  const body = block.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
  const rows = Array.from(body.matchAll(/<tr>(.*?)<\/tr>/g), (row) =>
    Array.from(
      row[1].matchAll(/<t[hd][^>]*>([^<]*)<\/t[hd]>/g),
      (cell) => cell[1],
    ),
  );
  assert.deepEqual(rows, expected);
});

test("a second period with no eligible cohort stays distinct from the diagnostic", () => {
  const html = fs.readFileSync(file, "utf8");
  const data = JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        "results/measured/lantern-latch-pulse-gap-window-overlap-partial-second.json",
      ),
      "utf8",
    ),
  );
  const later = html.match(
    /<div class="strip" id="partialLater">([\s\S]*?)<\/div>/,
  )[1];
  assert.equal(data.locked.enrollment.totals.watches, 0);
  assert.ok(later.includes("효과를 재검증할 수 없었습니다"));
  const e = data.anchor_only.enrollment;
  for (const value of [
    fmt(e.totals.watches) + "개",
    fmt(e.totals.target) + "건",
    fmt(e.windows["8"].catalog.opening.found) + "건",
    fmt(e.windows["8"].catalog.waiting.found) + "건",
    data.coverage.blank_hours + "시간",
    data.coverage.maximum + "개",
  ])
    assert.ok(later.includes(value), value);
});

function buildKit() {
  return execFileSync(
    "python3",
    [
      "-B",
      "-c",
      [
        "import sys",
        "from optional.lantern_latch_pulse_gap_window_overlap_partial_kit import build",
        "sys.stdout.buffer.write(build())",
      ].join("\n"),
    ],
    { cwd: root, timeout: 20000 },
  );
}

async function checkResults(get, source, row, size) {
  const group = row.groups[size];
  const lost = row.absent_loss + row.return_loss;
  assert.equal(group.strict + group.gained, row.partial);
  assert.equal(row.partial + lost, row.target);
  const expected = {
    Base: `감시 ${fmt(row.watched)}개 · ${fmt(group.groups)}개 묶음. 시작할 때는 확보한 가격표만 사용합니다.`,
    Events: `한도 안으로 내려온 기회 ${units(row.target)} 중`,
    Gain: units(group.gained),
    GainLabel: group.gained ? "더 검토 가능" : "추가 · 두 방식 동일",
    Strict: units(group.strict),
    Kept: units(row.partial),
    Reason: `두 방식 모두 놓친 ${units(lost)}의 이유`,
    Absent: units(row.absent_loss),
    Return: units(row.return_loss),
    Ceiling: `전체 보류로 이미 ${units(group.strict)}을 찾았습니다. 같은 기회를 모두 확인해도 최대 약 ${(row.target / group.strict).toFixed(2)}배입니다.`,
  };
  for (const [id, value] of Object.entries(expected))
    assert.equal(await get(id).innerText(), value, id);
  assert.deepEqual(
    await get(" meter").evaluateAll((meters) =>
      meters.map((n) => [n.value, n.max]),
    ),
    [
      [group.strict, row.target],
      [row.partial, row.target],
    ],
  );
  const caution = await get("Caution").innerText();
  assert.match(
    caution,
    source === "retail" ? /품절로 단정할 수 없습니다/ : /주별 가상 매장/,
  );
  assert.match(caution, /실제 알림 도달률은 측정하지 않았습니다/);
  assert.ok(
    await get("").evaluate(
      (section) =>
        document.documentElement.scrollWidth <= innerWidth &&
        Array.from(
          section.querySelectorAll(
            "select, strong, b, meter, summary, button, th, td",
          ),
        ).every((node) => {
          const box = node.getBoundingClientRect();
          return box.width > 0 && box.left >= 0 && box.right <= innerWidth;
        }),
    ),
  );
}

test(
  "offline keyboard navigation reproduces 24 measured cases and the partial ZIP",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 60000 },
  async () => {
    const data = measurements();
    const zip = buildKit();
    const browser = await require("playwright").chromium.launch();
    try {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(4500);
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => {
        if (message.type() === "error") errors.push(message.text());
      });
      page.on("request", (request) => {
        if (!request.url().startsWith("file:")) errors.push(request.url());
      });
      await page.goto(pathToFileURL(file).href);
      await page.locator('nav a[href="#partial"]').press("Enter");
      await page.waitForURL((url) => url.hash === "#partial");
      const get = (suffix) => page.locator("#partial" + suffix);
      assert.equal(await get("Source").inputValue(), "retail");
      assert.equal(await get("Size").inputValue(), "100");
      assert.equal(await get("Window").inputValue(), "8");
      assert.equal(await get("Join tbody tr").count(), 4);
      await checkResults(get, "retail", data.retail.windows["8"], "100");
      const widths = [320, 375, 540, 670, 671, 1280];
      let count = 0;
      async function choose(id, value, options) {
        await get(id).press(value === options[0] ? "Home" : "ArrowDown");
        assert.equal(await get(id).inputValue(), value);
      }
      for (const source of sources) {
        await choose("Source", source, sources);
        for (const size of sizes) {
          await choose("Size", size, sizes);
          for (const k of windows) {
            await page.setViewportSize({
              width: widths[count++ % widths.length],
              height: 950,
            });
            await choose("Window", k, windows);
            await checkResults(get, source, data[source].windows[k], size);
          }
        }
      }
      assert.equal(count, 24);
      await page.keyboard.press("Tab");
      assert.ok(
        await get(" summary").evaluate((s) => s === document.activeElement),
      );
      await page.keyboard.press("Enter");
      assert.ok(await get(" details").evaluate((d) => d.open));
      await page.keyboard.press("Enter");
      await page.keyboard.press("Tab");
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "partialKit",
      );
      const download = page.waitForEvent("download");
      await page.keyboard.press("Enter");
      const saved = await download;
      assert.equal(saved.suggestedFilename(), "OfferWatch-Trail-Partial.zip");
      assert.deepEqual(fs.readFileSync(await saved.path()), zip);
      await saved.delete();
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
    }
  },
);
