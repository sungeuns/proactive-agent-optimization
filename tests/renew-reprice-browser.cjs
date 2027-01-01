"use strict";
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs", "renew-reprice.ko.html");
const html = fs.readFileSync(file, "utf8");
const origin = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-rateshift-hooks.json"),
    "utf8",
  ),
);
const sample = JSON.parse(
  html.match(
    /<script type="application\/json" id="sample">([\s\S]*?)<\/script>/,
  )[1],
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { report, parseCSV, toCSV, methods, header } = runInNewContext(
  model + "\n;({report,parseCSV,toCSV,methods,header})",
);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|sessionStorage|indexedDB|XMLHttpRequest|sendBeacon)\b/i,
);
const rows = origin.runs[0].rows;
assert.equal(origin.runs.length, 2);
assert.deepEqual(origin.runs[1].rows, rows);
assert.deepEqual(sample.probes, origin.probes);
assert.deepEqual(
  sample.rows,
  rows.map((r) => [
    Number(r.events.includes("product")),
    Number(!!r.events.length),
    ...r.carts.map((c) => c.at(-1)),
  ]),
);
const csv = toCSV(sample);
const dataset = parseCSV(csv);
assert.equal(csv.trimEnd().split("\n").length, 233);
assert.equal(dataset.steps.length, 29);
assert.equal(dataset.pairs.size, 8);
assert.deepEqual([...methods], ["product", "signals", "backup", "every"]);
const asObject = (x) => JSON.parse(JSON.stringify(x));
const actual = rows.map((r) => r.carts.map((c) => c.at(-1)));
const changed = actual.map(
  (row, i) => i > 0 && row.some((v, k) => actual[i - 1][k] !== v),
);
assert.equal(changed.filter(Boolean).length, 21);
const signals = {
  product: rows.map((r, i) => !!i && r.events.includes("product")),
  signals: rows.map((r) => Boolean(r.events.length)),
  backup: rows.map((r, i) => i > 0 && Boolean(r.events.length || i % 2 === 0)),
  every: rows.map((r, i) => i > 0),
};
const caps = [
  ...new Set([
    0,
    95000,
    101900,
    999999999,
    ...actual.flat().flatMap((p) => [p - 1, p, p + 1]),
  ]),
];
let trials = 0;
for (const [k, [area, sku]] of origin.probes.entries()) {
  for (const cap of caps)
    for (const m of methods) {
      const result = report(dataset, area + "/" + sku, cap, m);
      const watched = signals[m];
      const found = [];
      const entered = [];
      let latest = 0;
      for (let j = 0; j < rows.length; j++) {
        if (j && actual[j][k] <= cap && actual[j - 1][k] > cap) entered.push(j);
        if (watched[j]) {
          if (actual[j][k] <= cap && actual[latest][k] > cap) found.push(j);
          latest = j;
        }
        const item = result.rows[j];
        assert.equal(item.known, actual[latest][k]);
        assert.equal(item.actual, actual[j][k]);
        assert.equal(item.check, watched[j]);
        const state = !j
          ? "시작"
          : found.includes(j)
            ? entered.includes(j)
              ? "발견"
              : "늦음"
            : entered.includes(j)
              ? "누락"
              : "—";
        assert.equal(item.state, state);
      }
      const expected = {
        checks: watched.filter(Boolean).length,
        changes: 21,
        identified: watched.filter((x, i) => x && changed[i]).length,
        entries: entered.length,
        found: found.filter((i) => entered.includes(i)).length,
        late: found.filter((i) => !entered.includes(i)).length,
      };
      assert.deepEqual(asObject(result.counts), expected);
      trials++;
    }
}
const preset = report(dataset, "04524/C", 95000, "signals");
assert.deepEqual(
  preset.rows
    .filter((r) => r.changed && !r.check)
    .map((r) => r.i)
    .join(),
  "14,22,23,27,28",
);
assert.deepEqual(
  preset.rows
    .filter((r) => r.state === "누락")
    .map((r) => r.i)
    .join(),
  "15,23",
);
assert.deepEqual(asObject(preset.counts), {
  checks: 21,
  changes: 21,
  identified: 16,
  entries: 7,
  found: 5,
  late: 0,
});
assert.equal(preset.rows[14].known, 95000);
assert.equal(preset.rows[14].actual, 99000);
assert.equal(preset.rows[15].state, "누락");
const custom = [
  header,
  "0,A,0001,95001,0,0",
  "1,A,0001,95000,0,0",
  "2,A,0001,95000,1,1",
  "3,A,0001,95001,0,1",
  "4,A,0001,95000,0,1",
].join("\n");
const full = [
  header,
  "0,A,Z,90,0,0",
  "0,B,Z,85,0,0",
  "1,B,Z,85,0,1",
  "1,A,Z,80,0,1",
].join("\n");
const valid = [
  custom,
  custom.replaceAll("\n", "\r\n") + "\r\n",
  custom.replaceAll("\n", "\r"),
  "\ufeff" + custom,
  custom
    .split("\n")
    .map((line) =>
      line
        .split(",")
        .map((v) => '"' + v + '"')
        .join(","),
    )
    .join("\n"),
];
for (const t of valid) {
  const x = report(parseCSV(t), "0001/A", 95000, "signals");
  assert.deepEqual(asObject(x.counts), {
    checks: 3,
    changes: 3,
    identified: 2,
    entries: 2,
    found: 1,
    late: 1,
  });
}
assert.equal(report(parseCSV(full), "Z/A", 80, "signals").counts.found, 1);
const mutate = (a, b) => custom.replace(a, b);
const malformed = [
  "",
  header,
  custom + "\n\n",
  custom.split("\n").slice(0, 2).join("\n"),
  custom.replace("step", "ordinal"),
  mutate("0,A", "1,A"),
  mutate("1,A", "3,A"),
  mutate("1,A", "1,B"),
  mutate("2,A", "2,=IF(A)"),
  mutate("1,A", "1,../shop"),
  mutate("A,0001", "A,<script>"),
  mutate("1,A", "1,A'"),
  mutate("1,A", '1,"A'),
  mutate("1,A", "1,A".padEnd(28, "a")),
  mutate("1,A", "1,A,"),
  mutate("1,A", "01,A"),
  mutate("95001", "1.5"),
  mutate("95001", "1000000000"),
  mutate("95001", "-1"),
  mutate("95001", ""),
  mutate("95001", "1e2"),
  mutate("95001", "95,001"),
  mutate("0,0\n", "0,1\n"),
  mutate("1,1\n", "1,0\n"),
  mutate("1,1\n", "2,1\n"),
  custom + "\n4,A,0001,95000,0,1",
  full.replace("1,B", "1,A"),
  full.replace("B,Z,85,0,1", "B,Z,85,1,1"),
  full.replace("B,Z,85,0,1", "B,Z,85,0,0"),
  full.split("\n").slice(0, 4).join("\n"),
  full.replace("1,B,Z,85,0,1\n", "") + " \n2,B,Z,85,0,0",
  full.replace("1,B,Z,85,0,1\n", "") + "\n2,B,Z,85,0,0",
  header + "\n" + "A".repeat(1048577),
  header +
    "\n" +
    Array.from({ length: 101 }, (_, i) => "0,N" + i + ",Z,99,0,0").join("\n"),
  header +
    "\n" +
    Array.from(
      { length: 502 },
      (_, i) => i + ",X,Z,20,0,1".replace(/1$/, String(+!!i)),
    ).join("\n"),
  header + "\n" + Array(10001).fill("0,A,Z,1,0,0").join("\n"),
];
for (const [i, bad] of malformed.entries())
  assert.throws(() => parseCSV(bad), undefined, "Case " + i);
for (const [id, budget, method] of [
  ["", 1, "signals"],
  ["Z/A", 1, "missing"],
  ["04524/C", -1, "signals"],
  ["04524/C", 1.4, "signals"],
  ["04524/C", 1000000000, "signals"],
])
  assert.throws(() => report(dataset, id, budget, method));
console.log(
  trials +
    " matched store replays, 232 carts, " +
    malformed.length +
    " invalid CSV checks",
);
async function browserChecks() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 680, 820, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 940 },
        offline: true,
        acceptDownloads: true,
      });
      const errors = [];
      const url = pathToFileURL(process.env.OW_REPRICE_COPY || file).href;
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (msg) => {
        if (msg.type() === "error") errors.push(msg.text());
      });
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const fits = async () => {
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "header,main,section,footer,input:not([type=file]),button,th,td,select,table,p,span,div",
            ),
          ]
            .filter(
              (n) => n.clientWidth > 0 && n.scrollWidth > n.clientWidth + 2,
            )
            .map((x) => [
              x.id || x.tagName,
              x.textContent.slice(0, 35),
              x.clientWidth,
              x.scrollWidth,
            ]),
        );
        assert.deepEqual(over, []);
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth),
          width,
        );
      };
      const screenshot = async (name) => {
        if (process.env.OW_PREVIEW && [1280, 390, 320].includes(width)) {
          await page.evaluate(
            () =>
              new Promise((done) =>
                requestAnimationFrame(() =>
                  requestAnimationFrame(() => done()),
                ),
              ),
          );
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "reprice-" + name + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      const upload = async (content, name = "shop.csv") => {
        await at("file").setInputFiles({
          name,
          mimeType: "text/csv",
          buffer: Buffer.isBuffer(content) ? content : Buffer.from(content),
        });
      };
      const download = async () => {
        const [save] = await Promise.all([
          page.waitForEvent("download"),
          at("download").click(),
        ]);
        assert.equal(
          save.suggestedFilename(),
          "OfferWatch-checkout-signals.csv",
        );
        const data = fs.readFileSync(await save.path(), "utf8");
        assert.equal(data, "\ufeff" + csv);
        return data;
      };
      const defaults = async () => {
        assert.match(await at("source").innerText(), /WooCommerce.*232행/);
        assert.match(await at("store").innerText(), /21회 변경 중 16회 감지/);
        assert.equal(await at("watch").textContent(), "기회 7번 중 5번 발견");
        assert.equal(await at("steps").locator("button").count(), 28);
        assert.equal(
          await at("steps").locator('[data-state="lost"]').count(),
          5,
        );
        assert.match(await at("why").innerText(), /인상을 놓쳐 다음 하락/);
        assert.deepEqual(
          await at("methods").evaluate((node) =>
            [...node.rows].map((row) =>
              [...row.querySelectorAll("td")].map((cell) => cell.textContent),
            ),
          ),
          [
            ["2", "1 / 21", "0 / 7", "1"],
            ["21", "16 / 21", "5 / 7", "0"],
            ["25", "19 / 21", "6 / 7", "0"],
            ["28", "21 / 21", "7 / 7", "0"],
          ],
        );
        await fits();
      };
      await defaults();
      await screenshot("start");
      await at("skip").click();
      assert.equal(await at("position").innerText(), "22 / 28");
      await at("hiddenRise").click();
      await at("format").locator("summary").press("Enter");
      assert.equal(await at("format").getAttribute("open"), "");
      await fits();
      const downloaded = await download();
      await at("steps").locator("button").nth(13).press("Enter");
      assert.equal(await at("position").innerText(), "14 / 28");
      assert.match(await at("why").innerText(), /다음 하락도/);
      await at("next").click();
      assert.equal(await at("position").innerText(), "15 / 28");
      await at("methods").locator("button").nth(2).click();
      assert.match(await at("watch").innerText(), /7번 중 6번/);
      assert.match(await at("why").innerText(), /기회를 찾았습니다/);
      for (const [j, method] of methods.entries()) {
        await at("mode").selectOption(method);
        assert.equal(
          await at("methods")
            .locator("button")
            .nth(j)
            .getAttribute("aria-pressed"),
          "true",
        );
        assert.equal(
          await at("methods").locator("[aria-pressed=true]").count(),
          1,
        );
        await fits();
      }
      await at("cap").fill("00000");
      assert.equal(await at("cap").getAttribute("aria-invalid"), "true");
      await at("cap").fill("0");
      assert.equal(await at("cap").getAttribute("aria-invalid"), null);
      assert.equal(await at("watch").innerText(), "새 기회 없음");
      await at("area").selectOption("63122");
      await at("sku").selectOption("D");
      assert.equal(
        await at("sourceWatch").innerText(),
        "63122 구역 · 상품 D · 0원 이하",
      );
      await at("fee").click();
      assert.equal(await at("area").inputValue(), "63122");
      assert.equal(await at("sku").inputValue(), "B");
      assert.equal(await at("cap").inputValue(), "101900");
      assert.equal(await at("position").innerText(), "27 / 28");
      assert.match(await at("detail").innerText(), /101,900원 → 101,901원/);
      await at("next").click();
      assert.equal(await at("next").isDisabled(), true);
      await at("mode").selectOption("every");
      assert.equal(await at("watch").innerText(), "기회 2번 중 2번 발견");
      await fits();
      await at("hiddenRise").click();
      await defaults();
      await upload(downloaded);
      await at("source").filter({ hasText: "내 CSV" }).waitFor();
      assert.equal(await at("watch").innerText(), "기회 1번 중 1번 발견");
      await at("sku").selectOption("C");
      assert.equal(await at("watch").innerText(), "기회 7번 중 5번 발견");
      assert.equal(await at("example").isVisible(), false);
      await upload(custom);
      await at("source").filter({ hasText: "5행" }).waitFor();
      assert.equal(await at("watch").innerText(), "기회 2번 중 1번 발견");
      assert.equal(
        await at("watchNote").innerText(),
        "같은 단계에서 놓침 1번 · 늦은 발견 1번",
      );
      assert.equal(await at("position").innerText(), "1 / 4");
      assert.equal(await at("prev").isDisabled(), true);
      await at("next").click();
      assert.match(await at("why").innerText(), /뒤늦게/);
      await fits();
      if (width !== 1280) await screenshot("import");
      await download();
      for (const [bad, name, pattern] of [
        [malformed[8], "bad.csv", "상품과 구역"],
        [Buffer.from([0xff, 0xc0, 0x8f]), "wrong.csv", "UTF-8"],
        [custom, "fake.xml", "확장자"],
        [Buffer.alloc(1048577), "large.csv", "1MiB"],
        [malformed[26], "dup.csv", "중복"],
      ]) {
        await upload(bad, name);
        await at("message").filter({ hasText: pattern }).waitFor();
        assert.match(await at("message").innerText(), /유지/);
        assert.equal(await at("watch").innerText(), "기회 2번 중 1번 발견");
      }
      const longA = "alpha0123456789012345678",
        longB = "b_9876543210123456789012";
      const bulk = [
        header,
        ...Array.from({ length: 30 }, (_, i) =>
          [i, longA, longB, i % 2 ? 999999998 : 999999999, 0, +(i === 29)].join(
            ",",
          ),
        ),
      ].join("\n");
      await upload(bulk);
      await at("source").filter({ hasText: "30행" }).waitFor();
      await at("cap").fill("999999998");
      assert.equal(await at("steps").locator("button").count(), 28);
      await at("steps").locator("button").last().click();
      await at("next").click();
      assert.equal(await at("steps").locator("button").count(), 1);
      assert.equal(await at("position").innerText(), "29 / 29");
      assert.equal(await at("watch").innerText(), "기회 15번 중 1번 발견");
      await fits();
      await at("prev").click();
      await at("reset").click();
      await defaults();
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width,
        "local template, SKU and area changes, intervals, imports, errors and no network verified",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserChecks().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
