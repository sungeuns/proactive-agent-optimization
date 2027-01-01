"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  { resolve, join } = require("node:path"),
  os = require("node:os");
const { pathToFileURL } = require("node:url");

const seller = require("../tools/lead.js");
const small = fs.readFileSync(resolve("results/lead-woo-small.csv"), "utf8");
const t = seller.stamp("2026-12-26 15:00:01");
const kst = (at) => new Date((at + 32400) * 1000).toISOString().slice(0, 19);
const args = {
  at: kst(t),
  was: kst(t - 86400),
  shop: "https://shop.example",
  fee: "2500",
  free: "100000",
  oldfee: "4000",
  oldfree: "100000",
  approved: "10 LEAD-A\n13 LEAD-D",
  mode: "csv",
  before: small,
  current: small,
};
function validate() {
  const first = seller.build(args, t);
  assert.deepEqual(
    first.items.map((x) => [x.prev, x.cost]),
    [
      [99000, 97500],
      [101000, 99500],
    ],
  );
  assert.equal(first.ignored, 3);
  const tamper = small.replace("LEAD-A", "ABC<script>");
  const changes = [
    { at: kst(t - 901) },
    { at: kst(t + 1) },
    { at: kst(t - 841) },
    { was: kst(t) },
    { fee: "" },
    { free: "1,000" },
    { shop: "http://a.example" },
    { shop: "https://user@example.com" },
    { shop: "https://shop.example/#anything" },
    { approved: "10 LEAD-B" },
    { approved: "10 LEAD-A\n10 LEAD-A" },
    { approved: "10 0" },
    { current: tamper, approved: "10 ABC<script>" },
    { current: small.replace("LEAD-A", "0"), approved: "10 0" },
    { current: small.replace("simple", "variable") },
    { current: small.replace("visible", "hidden") },
    { current: small.replace("none,1", "none,0") },
    { current: small.replace("none", "taxable") },
    { current: small.replace("95000", "95.00") },
    { current: small.replace("95000", "0") },
    { current: small.replace("95000", "111000") },
    { current: small.replace("2026-12-25", "2026-02-30") },
    { current: small.replace("2026-12-27 8:09:10", "2026-12-26 15:00:30") },
    { was: "2026-12-25T03:04" },
    { current: small.replace("ID,Type", "ID,ID") },
    { current: small + '"bad' },
    { current: small.replace("LEAD-A", '"LEAD-A"abc') },
    { current: small + small.split("\n")[1] + "\n" },
    { fee: "999999999999" },
    { mode: "record", before: JSON.stringify(first.record) },
    { mode: "record", before: "{bad" },
  ];
  for (const override of changes)
    assert.throws(
      () => seller.build({ ...args, ...override }, t),
      undefined,
      JSON.stringify(Object.keys(override)),
    );
  const past = (d, c) => ({
    at: t - 86400 * d,
    items: [
      [10, "LEAD-A", c, 0],
      [13, "LEAD-D", 101000, 0],
    ],
  });
  const pack = (days) => ({
    mode: "record",
    before: JSON.stringify({ ...first.record, days }),
  });
  const gap = seller.build(
    {
      ...args,
      ...pack([
        past(1, 98000),
        past(3, 117000),
        past(4, 108000),
        past(5, 150000),
      ]),
    },
    t,
  );
  assert.deepEqual(
    [
      gap.items[0].peak,
      gap.items[0].known,
      gap.items[0].days,
      gap.record.days.length,
    ],
    [98000, 117000, 1, 4],
  );
  assert.equal(seller.order(gap.items, "peak")[0].r[1], "LEAD-D");
  assert.equal(seller.order(gap.items, "known")[0].r[1], "LEAD-A");
  assert(!seller.output(gap, "known").html.includes("117000"));
  const repeated = seller.build(
    { ...args, ...pack([past(0.005, 120000), past(1, 104000)]) },
    t,
  );
  assert.equal(repeated.items[0].prev, 120000);
  assert.equal(repeated.items[0].peak, 104000);
  assert.equal(repeated.record.days.length, 2);
  const next = seller.build(
    { ...args, ...pack([past(1, 110000)]), approved: "10 LEAD-A" },
    t,
  );
  assert(!JSON.stringify(next.record).includes("LEAD-D"));
  const other = JSON.stringify(first.record).replace(
    "shop.example",
    "other.example",
  );
  assert.throws(() =>
    seller.build(
      { ...args, at: kst(t + 5), mode: "record", before: other },
      t + 5,
    ),
  );
  return changes.length;
}
async function main() {
  const guards = validate();
  const browser = await chromium.launch({ headless: true });
  const folder = fs.mkdtempSync(join(os.tmpdir(), "ow-lead-test-"));
  try {
    const page = await browser.newPage({
      offline: true,
      acceptDownloads: true,
    });
    const errors = [],
      net = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("request", (q) => {
      if (/^https?:/.test(q.url())) net.push(q.url());
    });
    await page.clock.setFixedTime(new Date(t * 1000));
    await page.goto(
      pathToFileURL(resolve(process.argv[2] || "docs/lead.ko.html")).href,
    );
    const choose = (id, v) => page.selectOption("#" + id, v);
    const download = async (id) => {
      const ready = page.waitForEvent("download", { timeout: 3500 });
      await page.click("#" + id);
      const item = await ready;
      const dest = join(folder, item.suggestedFilename());
      await item.saveAs(dest);
      return dest;
    };
    for (const width of [320, 375, 550, 720, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      for (const id of ["demo", "custom"]) {
        await page.click("#" + id);
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          String(width) + id,
        );
      }
    }
    await page.click("#demo");
    assert.equal(await page.locator("#rows tr").count(), 5);
    assert.match(await page.innerText("#rows"), /103,999/);
    await page.click("#review summary");
    for (const method of ["id", "changed", "total", "drop", "peak", "known"]) {
      await choose("order", method);
      assert(await page.isDisabled("#html"));
      assert.equal((await page.innerText("#preview")).split("\n").length, 7);
    }
    await choose("scene", "shipping");
    assert.match(await page.innerText("#rows"), /99,500/);
    assert(await page.isDisabled("#snippetSku"));
    await page.check("#confirm");
    await choose("snippetSku", "LEAD-B");
    assert.match(
      await page.innerText("#snippetText"),
      /한국 비회원 1개 · LEAD-B · 배송 포함 100,000원/,
    );
    await choose("scene", "fee");
    assert.match(await page.innerText("#rows"), /102,200/);
    await page.check("#confirm");
    assert(await page.isDisabled("#html"));
    assert(await page.isDisabled("#snippetSku"));
    assert.match(await page.innerText("#snippetText"), /포장비/);
    let comparisons = 0;
    for (const mix of [
      "all",
      "single",
      "rises",
      "cuts",
      "few-single",
      "few-crowd",
    ]) {
      await choose("mix", mix);
      for (const budget of mix === "few-single" ? ["1536"] : ["1536", "0"]) {
        if (mix !== "few-single") await choose("budget", budget);
        for (const cause of ["all", "price", "fee"]) {
          await choose("cause", cause);
          const result = await page.locator("#bars b").allTextContents();
          const expected = await page.evaluate(
            ([mix, budget, cause]) => {
              const few = mix.startsWith("few-");
              const d = (few ? model.subset : model.runs).filter(
                (r) =>
                  r[0] === Number(budget) &&
                  (mix === "all" || r[1] === mix.replace("few-", "")) &&
                  (cause === "all" || r[2] === cause),
              );
              return Array.from(
                d[0][3],
                (_, j) =>
                  d.filter((r) => r[3][j] === "1").length +
                  " / " +
                  d.length +
                  (d.some((r) => r[3][j] === "?") ? " *" : ""),
              );
            },
            [mix, budget, cause],
          );
          assert.deepEqual(result, expected);
          comparisons++;
        }
      }
    }
    await page.click("#custom");
    await choose("mode", "csv");
    for (const k of [
      "shop",
      "fee",
      "free",
      "was",
      "at",
      "oldfee",
      "oldfree",
      "approved",
    ])
      await page.fill("#" + k, args[k]);
    for (const k of ["current", "before"])
      await page.setInputFiles("#" + k, resolve("results/lead-woo-small.csv"));
    await page.click("#build");
    await page.waitForSelector("#review", { timeout: 2500 });
    assert.equal(await page.locator("#rows tr").count(), 2);
    await page.check("#confirm");
    const html = await download("html"),
      json = await download("json"),
      record = await download("record");
    const expected = seller.output(seller.build(args, t), "drop");
    assert.equal(fs.readFileSync(html, "utf8"), expected.html);
    assert.equal(fs.readFileSync(json, "utf8"), expected.json);
    for (const file of [html, json, record])
      assert(!fs.readFileSync(file, "utf8").includes("LEAD-B"));
    await page.fill("#fee", "3000");
    assert(await page.isHidden("#review"));
    await choose("mode", "record");
    await page.setInputFiles("#before", record);
    await page.clock.setFixedTime(new Date((t + 10) * 1000));
    await page.fill("#at", kst(t + 10));
    await page.click("#build");
    await page.waitForSelector("#review", { timeout: 2500 });
    assert.match(await page.innerText("#rows"), /97,500/);
    assert.match(await page.innerText("#rows"), /98,000/);
    await page.check("#confirm");
    await page.clock.setFixedTime(new Date((t + 871) * 1000));
    await page.click("#json");
    assert(await page.isHidden("#review"));
    assert.match(await page.innerText("#problem"), /기한/);
    await page.click("#erase");
    assert.equal(await page.inputValue("#approved"), "");
    assert.equal(await page.inputValue("#current"), "");
    await page.click("#device summary");
    const saved = await download("getReader");
    assert.equal(
      fs.readFileSync(saved, "utf8"),
      fs.readFileSync("tools/lead_reader.py", "utf8"),
    );
    assert.match(await page.innerText("#localScores"), /40 \/ 40/);
    for (const [mode, hits, gets, carts] of [
      ["once", 1, 10, 2],
      ["json", 2, 10, 4],
      ["html", 2, 10, 4],
      ["cached", 0, 1, 1],
      ["direct", 2, 0, 8],
    ]) {
      await choose("watchMode", mode);
      assert.equal(await page.locator("#journey li").count(), 8);
      assert.equal(await page.locator("#journey .lit").count(), hits);
      assert.match(await page.innerText("#journey"), /102,200원/);
      const stats = await page.innerText("#summaryWatch");
      assert(stats.includes("다운로드 " + gets + "회"));
      assert(stats.includes("확인 " + carts + "회"));
    }
    await page.click("#costStudy summary");
    for (const [rate, d, p] of [
      [1, 102, 58],
      [5, 474, 86],
      [15, 1404, 156],
      [60, 5589, 471],
    ]) {
      await choose("visitRate", String(rate));
      assert.equal(
        await page.innerText("#directCost"),
        d.toLocaleString("ko-KR") + "회",
      );
      assert.equal(
        await page.innerText("#filterCost"),
        p.toLocaleString("ko-KR") + "회",
      );
    }
    await choose("quoteType", "provider");
    assert.equal(await page.innerText("#filterCost"), "437회");
    await choose("quoteType", "bulk_provider");
    assert.equal(await page.innerText("#reduction"), "6회 증가");
    await page.click("#getWatch summary");
    const zip = await download("watchDownload");
    assert.equal(require("node:path").basename(zip), "OfferWatch-Revisit.zip");
    const output = require("node:child_process").execFileSync(
      "python3",
      ["-I", "-B", zip, "demo"],
      { cwd: folder },
    );
    assert.deepEqual(JSON.parse(output).twice, [3, 8]);
    assert.deepEqual(
      await page.locator("#pollBars strong").allTextContents(),
      [0, 1, 2, 2, 2, 2].map((v) => v + " / 2 표시"),
    );
    assert.match(
      await page.innerText("#counterSummary"),
      /요금 변경 직후 게시 · 요청 40회/,
    );
    assert.match(await page.innerText("#counterResults"), /둘째 보류/);
    await page.fill("#counterUsers", "100");
    assert.match(await page.innerText("#counterSummary"), /2,515회/);
    await page.fill("#counterUsers", "-1");
    assert.equal(
      await page.getAttribute("#counterUsers", "aria-invalid"),
      "true",
    );
    await page.fill("#counterUsers", "1");
    await choose("counterPeriod", "30");
    assert.match(await page.innerText("#counterSummary"), /요청 16회/);
    await page.click("#shortEvent");
    assert.match(
      await page.innerText("#counterSummary"),
      /두 번 모두 표시한 방식이 없습니다/,
    );
    await page.click("#counterPhase summary");
    const shifted = await page.evaluate(() => {
      let tests = 0;
      for (const short of [0, 1]) {
        document.getElementById(short ? "shortEvent" : "normalEvent").click();
        for (const step of [7, 15, 30, 45, 60])
          for (const latency of [500, 1000, 2000]) {
            document.getElementById("counterStep").value = String(step);
            const elem = document.getElementById("counterLatency");
            elem.value = String(latency);
            elem.dispatchEvent(new Event("change"));
            const keys = [
              "native",
              "change",
              "fast",
              "slow",
              "direct",
              "ample",
            ];
            const actual = Array.from(
              document.querySelectorAll("#counterBars b"),
              (n) => n.textContent,
            );
            const want = keys.map(
              (k) =>
                model.counter.shifts.find(
                  (r) =>
                    r[0] === short &&
                    r[1] === step &&
                    r[2] === latency &&
                    r[3] === k,
                )[6] +
                " / " +
                step,
            );
            if (want.join() !== actual.join()) throw Error("sale schedule");
            tests += keys.length;
          }
      }
      return tests;
    });
    assert.equal(shifted, 180);
    await page.click("#counterKit summary");
    await choose("counterCopy", "80");
    assert.match(
      await page.innerText("#counterRead"),
      /상품 요약 0\/12, 설명 첫머리 12\/12/,
    );
    const merchant = await download("counterDownload");
    assert.equal(
      require("node:path").basename(merchant),
      "OfferWatch-Counter.zip",
    );
    assert.deepEqual(
      JSON.parse(
        require("node:child_process").execFileSync(
          "python3",
          ["-I", "-B", merchant, "demo"],
          { cwd: folder },
        ),
      ).totals,
      [102200, 100000, 102200, 100000],
    );
    await page.click("#lagTab");
    assert.deepEqual(
      await page.locator("#pollBars strong").allTextContents(),
      [1, 2, 1, 2, 1, 2, 2, 1].map((v) => v + " / 2 표시"),
    );
    assert.match(await page.innerText("#pollNote"), /둘째를 놓쳤습니다/);
    await page.click("#retryTab");
    for (const [profile, expected] of [
      ["179", [1, 2, 2, 2, 2, 2]],
      ["209", [1, 1, 2, 2, 2, 2]],
      ["line-30", [1, 2, 2, 2]],
      ["line-7", [2, 2, 2, 2]],
      ["schema-30", [1, 2, 2, 2]],
    ]) {
      await choose("retryCase", profile);
      assert.deepEqual(
        await page.locator("#pollBars strong").allTextContents(),
        expected.map((x) => x + " / 2 표시"),
      );
    }
    await page.setViewportSize({ width: 320, height: 800 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const auditRows = async (expected) =>
      assert.deepEqual(
        await page.locator("#auditList b").allTextContents(),
        expected.map(([a, b]) => a + "회 포착 · 카트 " + b + "회"),
      );
    await auditRows([
      [1, 3],
      [2, 4],
      [2, 4],
      [2, 4],
    ]);
    await page.uncheck("#auditFinal");
    await auditRows([
      [1, 3],
      [2, 4],
      [1, 3],
      [2, 4],
    ]);
    await page.click("#auditNoise");
    await auditRows([
      [2, 4],
      [1, 4],
      [2, 4],
      [2, 4],
    ]);
    assert.match(await page.innerText("#auditAdvice"), /놓쳤습니다/);
    await page.fill("#auditLog", "1000 1000\n<script>bad</script> 999");
    assert.equal(await page.innerText("#auditList"), "");
    assert.doesNotMatch(await page.innerText("#auditInfo"), /bad/);
    await page.click("#auditClear");
    for (const id of ["auditLog", "auditBudget", "auditCap"])
      assert.equal(await page.inputValue("#" + id), "");
    await page.click("#auditSample");
    await page.fill("#auditBudget", "1");
    await auditRows(Array(4).fill([0, 1]));
    await page.click("#auditSample");
    await page.click("#timing summary");
    assert.match(await page.innerText("#timingResult"), /못 미친/);
    const lagCases = await page.evaluate(() => {
      let checks = 0;
      for (const row of model.poll.timing) {
        document.getElementById("timingCost").value = String(row.latency);
        for (let i = 0; i <= 60; i++) {
          const slide = document.getElementById("timingLag");
          slide.value = String(i);
          slide.dispatchEvent(new Event("input"));
          const values = Array.from(
            document.querySelectorAll("#timingRows meter"),
            (m) => m.value,
          );
          if (values.join() !== row.both[i].join())
            throw Error("timing comparison");
          checks++;
        }
      }
      return checks;
    });
    assert.equal(lagCases, 244);
    assert.match(await page.innerText("#timingResult"), /즉시 게시해도/);
    await page.click("#modelTab");
    const cases = await page.evaluate(() => {
      let checked = 0;
      for (const s of [7, 15, 30, 45, 60])
        for (const d of [0, 7, 30, 60])
          for (const c of [2, 3, 4, 5, 6, 7, 30]) {
            for (const [name, v] of [
              ["Step", s],
              ["Delay", d],
              ["Cap", c],
            ])
              document.getElementById("poll" + name).value = String(v);
            document
              .getElementById("pollCap")
              .dispatchEvent(new Event("change"));
            const values = Array.from(
              document.querySelectorAll("#pollBars strong"),
              (e) => e.textContent,
            );
            const expected = model.poll.sweep
              .filter((r) => r[0] === d && r[1] === s && r[2] === c)
              .map((r) => r[4] + " / " + s);
            if (values.length !== 6 || values.join() !== expected.join())
              throw Error("mismatch");
            const extras = model.poll.shifts.filter(
              (v) =>
                v[0] === d &&
                v[1] === s &&
                v[2] === c &&
                ["last", "reconcile"].includes(v[3]),
            );
            for (const r of extras)
              if (
                !document
                  .getElementById("pollNote")
                  .textContent.includes(
                    r[4] + "/" + s + " (카트 " + r[7] + "회)",
                  )
              )
                throw Error("retry model");
            checked += 6;
          }
      return checked;
    });
    assert.equal(cases, 840);
    for (const width of [320, 375, 550, 720, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }
    await page.click("#actualTab");
    await page.click("#poll summary");
    const clock = await download("clockDownload");
    assert.equal(require("node:path").basename(clock), "OfferWatch-Clock.zip");
    const sample = JSON.parse(
      require("node:child_process").execFileSync(
        "python3",
        ["-I", "-B", clock, "demo"],
        { cwd: folder },
      ),
    );
    assert.deepEqual(sample.watch.twice, [3, 8]);
    assert.match(sample.html, /LEAD-B · 배송 포함 100,000원/);
    assert.deepEqual(net, []);
    assert.deepEqual(errors, []);
    console.log(
      guards +
        " invalid inputs, 7 widths, " +
        comparisons +
        " screen scenarios, 6 rankings, local restart, 5 repeat scenarios, 3 pricing methods, 840 timer outcomes, 280 extra comparisons, 244 delay settings, 48 screen trials, 180 merchant schedules, local amount replay, 7 downloads, expiry and no network verified.",
    );
  } finally {
    await browser.close();
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
