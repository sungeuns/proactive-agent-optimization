"use strict";
// Read the measured service-worker receipts by batch, not the policy predictions.
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-notice.ko.html");
const html = fs.readFileSync(file, "utf8");
const saved = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-notice.json"),
    "utf8",
  ),
);
function embedded(id) {
  const match = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(match, id);
  return match[1];
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|img|link)\s|<script[^>]*\ssrc=|navigator\.serviceWorker|showNotification|Notification\.requestPermission/i,
);
const data = JSON.parse(embedded("samples"));
const { compare, describe } = vm.runInNewContext(
  embedded("model") + "\n({compare,describe})",
  Object.create(null),
  { timeout: 1000 },
);
const fmt = (n) => n.toLocaleString("ko-KR"),
  ratio = (x, y) => (y ? fmt(x) + " / " + fmt(y) : "—");
for (const key of ["denied", "expired", "fare"]) {
  const guard = saved.browser.controls[key];
  assert.deepEqual(guard.receipts, [0, 0, 0, 0]);
  assert.deepEqual(data.controls[key], guard.receipts);
  assert.deepEqual(guard.picks, [1, 1, 1, 1]);
  assert.equal(guard.requested, 0);
  assert.equal(guard.calls, key === "fare" ? 4 : 0);
}
const cases = [];
let cursor = 0,
  total = 0,
  lists = 0;
for (const sample of ["schedule", "supplement"])
  for (const gap of [14, 7, 10]) {
    const { totals, tickets, policies } = saved.groups[sample].windows[gap];
    const result = JSON.parse(JSON.stringify(compare(data, sample, gap)));
    assert.deepEqual(data[sample][gap].totals, totals);
    const { summary, arms, items } = result;
    const byStart = new Map();
    for (const ticket of tickets) {
      if (!byStart.has(ticket[0])) byStart.set(ticket[0], []);
      byStart.get(ticket[0]).push(ticket);
    }
    const observed = [];
    const counts = arms.map(() => ({
      hit: 0,
      quiet: 0,
      wrong: 0,
      unneeded: 0,
      late: 0,
    }));
    for (const [start, batch] of byStart) {
      const r = saved.browser.records[cursor++];
      assert.equal(r.windows, 0);
      assert.equal(r.left, 0);
      assert.equal(r.permission, "granted");
      assert.equal(r.deadline - r.start, 3000);
      assert.ok(r.checked >= r.ready + 79);
      assert.ok(r.checked < r.deadline);
      assert.equal(r.receipts.length, 4 * batch.length);
      assert.deepEqual(r.receipts, r.picks);
      assert.equal(r.receipts.filter(Boolean).length, r.requested);
      total += r.receipts.filter(Boolean).length;
      for (const [j, [, base, n, truth, price, history]] of batch.entries()) {
        const receipts = r.receipts.slice(j * 4, j * 4 + 4);
        assert.deepEqual(receipts, [price, price, history, history]);
        observed.push({
          start,
          base,
          ms: r.checked - r.start,
          n,
          truth,
          receipts,
        });
        receipts.forEach((value, arm) => {
          const a = counts[arm];
          if (!value) {
            a.quiet += Number(!truth.length);
            return;
          }
          if (r.checked >= r.deadline) a.late++;
          else if (truth.includes(value)) a.hit++;
          else if (truth.length) a.wrong++;
          else a.unneeded++;
        });
      }
    }
    assert.deepEqual(items, observed);
    lists += items.length;
    const targets = observed.filter((r) => r.truth.length).length;
    const eligible = observed.reduce((n, r) => n + r.truth.length, 0);
    assert.equal(observed.length, totals.lists);
    assert.equal(targets, totals.target_lists);
    assert.equal(eligible, totals.eligible);
    assert.equal(
      observed.reduce((n, r) => n + r.n, 0),
      totals.complete,
    );
    assert.equal(summary.lists, fmt(items.length) + "개");
    assert.equal(summary.targets, fmt(targets) + "개");
    assert.equal(summary.eligible, fmt(eligible) + "건");
    assert.equal(summary.empty, fmt(totals.empty) + "개");
    assert.ok(
      summary.lost.includes(fmt(totals.enrolled - totals.complete) + "건"),
    );
    assert.ok(
      summary.period.endsWith(
        (sample === "supplement" ? gap * 2 : gap) + "일 뒤 복귀",
      ),
    );
    for (const key of ["denied", "expired", "fare"])
      assert.equal(summary[key], "등록 0 / 4건");
    for (const [i, a] of counts.entries()) {
      for (const key of Object.keys(a)) assert.equal(arms[i][key], a[key]);
      const p = policies[i < 2 ? "price" : "history"]["1"];
      assert.equal(a.hit, p.hits);
      assert.equal(a.quiet, p.quiet);
      assert.equal(a.unneeded + a.wrong, p.outside);
      assert.equal(a.late, 0);
      const rate = targets ? (a.hit / targets) * 100 : null;
      assert.deepEqual(arms[i].values, [
        ratio(a.hit, targets),
        rate === null ? "계산 불가" : rate.toFixed(2) + "%",
        ratio(a.wrong + a.unneeded, items.length),
        ratio(a.quiet, items.length - targets),
      ]);
    }
    for (const [i, row] of observed.entries()) {
      const view = describe(result, i);
      assert.equal(
        view.truth,
        row.truth.length
          ? "대상 번호 " + row.truth.join(", ")
          : "대상 상품 없음",
      );
      for (const [key, k] of [
        ["current", 0],
        ["history", 2],
      ]) {
        const chosen = row.receipts[k];
        assert.equal(
          view[key],
          chosen
            ? chosen +
                "번 · " +
                (row.truth.includes(chosen) ? "적중" : "조건 밖")
            : "미등록",
        );
      }
      assert.ok(view.time.includes(row.ms + "밀리초"));
    }
    const examples = {};
    for (const key of ["rescue", "prevent"]) {
      const idx = result[key];
      if (idx < 0) continue;
      const row = observed[idx];
      assert.ok(row.receipts[0] && !row.truth.includes(row.receipts[0]));
      if (key === "rescue") assert.ok(row.truth.includes(row.receipts[2]));
      else assert.ok(!row.truth.length && !row.receipts[2]);
      examples[key] = describe(result, idx);
    }
    cases.push({ sample, gap, summary, arms, examples, n: items.length });
  }
assert.equal(cursor, saved.browser.records.length);
assert.equal(cursor, 73);
assert.equal(total, 4242);
assert.equal(lists, 1168);
const focus = cases.find((c) => c.sample === "supplement" && c.gap === 7);
assert.equal(focus.n, 432);
assert.equal(focus.summary.eligible, "1,488건");
assert.deepEqual(focus.arms[0].values, [
  "392 / 414",
  "94.69%",
  "29 / 432",
  "11 / 18",
]);
assert.deepEqual(focus.arms[2].values, [
  "414 / 414",
  "100.00%",
  "0 / 432",
  "18 / 18",
]);
assert.equal(focus.arms[0].wrong, 22);
assert.equal(focus.arms[0].unneeded, 7);
// A registration first checked exactly at the deadline cannot be counted.
const delayed = JSON.parse(JSON.stringify(data));
for (const batch of delayed.supplement["7"].batches) batch[1] = 3000;
const late = compare(delayed, "supplement", 7);
assert.equal(late.arms[2].hit, 0);
assert.equal(late.arms[2].late, 414);
assert.equal(late.arms[0].late, 421);
assert.equal(late.arms[0].wrong, 0);
assert.equal(cases[0].n, 0);
assert.equal(cases[1].n, 32);
assert.equal(cases[2].n, 0);
console.log(
  "PASS 73 observed batches, 4,242 registrations, 1,168 lists, 6 scenarios, 3 guard tests",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true });
    page.setDefaultTimeout(8000);
    const errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(
      await page.locator("#headline").textContent(),
      focus.summary.headline,
    );
    assert.equal(await page.locator("#sample").inputValue(), "supplement");
    assert.equal(await page.locator("#gap").inputValue(), "7");
    const first = await page.locator("#index").textContent();
    await page.locator("#next").click();
    assert.notEqual(await page.locator("#index").textContent(), first);
    await page.locator("#prev").click();
    assert.equal(await page.locator("#index").textContent(), first);
    await page.locator("#original").click();
    assert.equal(
      await page.locator("#headline").textContent(),
      cases[0].summary.headline,
    );
    assert.ok(await page.locator("#none").isVisible());
    await page.locator("#main").click();
    assert.equal(
      await page.locator("#headline").textContent(),
      focus.summary.headline,
    );
    for (const width of [320, 390, 768, 1060, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const failures = await page.evaluate((items) => {
        const el = (id) => document.getElementById(id),
          failed = [];
        for (const c of items) {
          const fail = (key) => failed.push([c.sample, c.gap, key]);
          for (const id of ["sample", "gap"]) {
            el(id).value = String(c[id]);
            el(id).dispatchEvent(new Event("change"));
          }
          for (const [id, value] of Object.entries(c.summary))
            if (el(id).textContent !== value) fail(id);
          c.arms.forEach((a, i) => {
            const row = el("arms").rows[i];
            a.values.forEach((v, j) => {
              if (row.cells[j + 1].firstElementChild.textContent !== v)
                fail("table");
            });
            if (row.querySelector(".track").hidden !== (a.rate === null))
              fail("rate");
          });
          if (el("example").hidden !== !c.n || el("none").hidden !== !!c.n)
            fail("empty");
          for (const key of ["rescue", "prevent"]) {
            if (el(key).hidden !== !c.examples[key]) fail(key);
            if (c.examples[key]) {
              el(key).click();
              for (const [id, value] of Object.entries(c.examples[key]))
                if (el(id).textContent !== value) fail(id);
            }
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail("overflow");
        }
        return failed;
      }, cases);
      assert.deepEqual(
        failures,
        [],
        "width " + width + " " + JSON.stringify(failures),
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "6 scenarios × 5 viewports and anonymized list examples",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
