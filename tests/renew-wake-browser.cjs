"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-wake.ko.html");
const html = fs.readFileSync(file, "utf8");
function embedded(id) {
  const part = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(part, id);
  return part[1];
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|img|iframe|link)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const data = JSON.parse(embedded("samples"));
const compare = vm.runInNewContext(
  embedded("model") + "\ncompare",
  Object.create(null),
  { timeout: 1000 },
);
const cases = [];
const fmt = (n) => n.toLocaleString("ko-KR");
for (const store of ["wake", "relabel"]) {
  const saved = JSON.parse(
    fs.readFileSync(
      path.join(root, "results", "measured", "catch-renew-" + store + ".json"),
      "utf8",
    ),
  );
  assert.deepEqual(data[store], saved);
  assert.equal(saved.runs.length, 4);
  assert.equal(saved.before + saved.after, 0);
  assert.equal(saved.requests, 3 * saved.guests);
  const series = [];
  for (const [round, row] of saved.runs.entries()) {
    assert.equal(row.enroll.status, "stopped");
    const renewed = new Set(
      Array.from(
        { length: 5 },
        (_, i) => "WX-" + (101 + ((2 * round + i) % 8)),
      ),
    );
    assert.equal(row.previous.length, 8);
    for (const [
      index,
      [sku, amount, discount, start, end],
    ] of row.current.entries()) {
      assert.equal(sku, "WX-" + (101 + index));
      assert.equal(discount, true);
      assert.equal(amount, 95000 - index * 100);
      assert.equal(row.previous[index][1], amount);
      assert.equal(row.observed[index][1], renewed.has(sku) ? 120000 : amount);
      assert.equal(row.observed[index][2], !renewed.has(sku));
      assert.equal(
        start > row.enroll.since,
        store === "relabel" || renewed.has(sku),
      );
      assert.equal(row.normal[index][1], 120000);
      assert.equal(row.normal[index][2], false);
      assert.ok(row.late[0].sent > end);
    }
    const controls = row.runs.slice(10).concat(row.late);
    assert.deepEqual(
      controls.map((r) => r.outcome),
      ["repeat", "off", "none", "none"],
    );
    assert.ok(controls.every((r) => !r.active.length && !r.left && !r.windows));
    const observations = [...row.runs.slice(0, 10)].sort((a, b) => a.id - b.id);
    series.push(
      observations.map((obs, id) => {
        const method = Math.floor(id / 2),
          limit = id % 2 ? 5 : 1;
        assert.equal(obs.id, id);
        assert.equal(obs.windows, 0);
        assert.equal(obs.left, 0);
        assert.equal(obs.first, 1);
        assert.ok(
          obs.sent <= obs.begin &&
            obs.begin <= obs.done &&
            obs.done <= obs.checked,
        );
        assert.equal(obs.outcome, "requested");
        assert.equal(obs.rejected, 0);
        assert.deepEqual(obs.offered, [method]);
        const choices = row.current
          .filter(
            ([sku, , , start]) =>
              method < 2 ||
              (method === 4 ? start > row.enroll.since : renewed.has(sku)),
          )
          .sort((a, b) => a[1] - b[1])
          .slice(0, limit);
        const ids = choices.map((r) => r[0]);
        assert.deepEqual(obs.chosen, ids);
        assert.deepEqual(
          obs.calls,
          ids.map((sku) => [sku, 200]),
        );
        assert.equal(obs.checks.length, limit);
        choices.forEach(([name, amount, , , end], i) => {
          const [sku, total, deadline] = obs.checks[i];
          assert.equal(sku, name);
          assert.equal(total, amount + 4000);
          assert.ok(
            total <= 100000 && obs.checked < deadline && deadline <= end,
          );
        });
        const expectedTitle = "배송 포함 단품 " + limit + "개";
        const expectedBody = choices
          .map(([name, amount]) => name + " " + (amount + 4000) + "원")
          .join(" · ");
        assert.deepEqual(obs.active, [
          [expectedTitle, expectedBody, "test-" + round + "-" + id],
        ]);
        const hits = ids.filter((s) => renewed.has(s)).length;
        const products = row.current.map(([sku, current], i) => {
          const target = renewed.has(sku),
            found = ids.includes(sku);
          return {
            state: target
              ? found
                ? "hit"
                : "missed"
              : found
                ? "wrong"
                : "plain",
            values: [
              sku,
              fmt(row.previous[i][1]),
              fmt(row.observed[i][1]),
              fmt(current),
              target ? (found ? "적중" : "놓침") : found ? "조건 밖" : "제외",
            ],
          };
        });
        return {
          title: obs.active[0][0],
          body: obs.active[0][1],
          method,
          limit,
          products,
          hits,
          outside: limit - hits,
          ms: obs.checked - obs.sent,
          left: row.current[0][4] - obs.checked,
        };
      }),
    );
  }
  for (const [round, records] of series.entries())
    for (const entry of records) {
      const { limit, method } = entry;
      const result = JSON.parse(
        JSON.stringify(compare(data, store, method, limit, round)),
      );
      const { summary, products, rows } = result;
      assert.equal(summary.title, entry.title);
      assert.equal(summary.body, entry.body);
      assert.equal(summary.hits, entry.hits + "개");
      assert.equal(summary.outside, entry.outside + "개");
      assert.equal(summary.missed, 5 - entry.hits + "개");
      assert.ok(summary.elapsed.includes(fmt(entry.ms) + "밀리초"));
      assert.ok(summary.margin.includes(fmt(entry.left) + "밀리초"));
      assert.ok(
        summary.guard.includes("16회") && summary.guard.includes("0건"),
      );
      assert.deepEqual(products, entry.products);
      const metrics = Array.from({ length: 5 }, (_, m) => {
        const group = series.map((rounds) =>
          rounds.find((r) => r.method === m && r.limit === limit),
        );
        const hits = group.reduce((s, row) => s + row.hits, 0);
        const outside = 4 * limit - hits;
        return [
          hits + " / 20",
          outside + "개",
          group.filter((r) => r.outside === 0).length + " / 4회",
          limit * 4 + "회",
        ];
      });
      assert.deepEqual(rows, metrics);
      assert.deepEqual(rows[0], rows[1]);
      assert.deepEqual(rows[2], rows[3]);
      assert.deepEqual(rows[4], store === "wake" ? rows[2] : rows[0]);
      assert.equal(rows[0][0], limit === 5 ? "12 / 20" : "2 / 20");
      assert.equal(rows[2][0], limit === 5 ? "20 / 20" : "4 / 20");
      assert.ok(
        summary.contrast.includes(
          limit === 5
            ? "20개, 일괄 갱신한 매장에서 12개"
            : "4개, 일괄 갱신한 매장에서 2개",
        ),
      );
      cases.push({ store, round, method, limit, ...result });
    }
}
assert.equal(cases.length, 80);
console.log(
  "PASS two measured stores, 80 recorded title/body pairs, 640 item states and 32 guard checks",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true });
    page.setDefaultTimeout(10000);
    const errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    const normal = cases.find(
      (c) =>
        c.store === "relabel" &&
        c.round === 0 &&
        c.method === 2 &&
        c.limit === 5,
    );
    assert.equal(
      await page.locator("#body").textContent(),
      normal.summary.body,
    );
    for (const [id, count] of [
      ["steady", "5개"],
      ["reset", "2개"],
      ["historyCase", "5개"],
    ]) {
      await page.locator("#" + id).click();
      assert.equal(
        await page.locator("#" + id).getAttribute("aria-pressed"),
        "true",
      );
      assert.equal(await page.locator("#hits").textContent(), count);
    }
    await page.locator("#prev").click();
    assert.equal(await page.locator("#round").inputValue(), "3");
    await page.locator("#next").click();
    assert.equal(await page.locator("#round").inputValue(), "0");
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 920 });
      const problems = await page.evaluate((items) => {
        const el = (id) => document.getElementById(id),
          issues = [];
        const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
        for (const c of items) {
          const fail = (k) => {
            if (issues.length < 6)
              issues.push([c.store, c.round, c.method, c.limit, k]);
          };
          for (const id of ["store", "round", "method", "limit"]) {
            const node = el(id);
            if (node.value !== String(c[id])) {
              node.value = String(c[id]);
              node.dispatchEvent(new Event("change"));
            }
            if (node.value !== String(c[id])) fail(id);
          }
          el("pick-" + c.method).click();
          if (el("pick-" + c.method).getAttribute("aria-pressed") !== "true")
            fail("picked");
          if (
            document.querySelectorAll("#summaryRows tr.selected").length !== 1
          )
            fail("selected");
          for (const [key, text] of Object.entries(c.summary))
            if (el(key).textContent !== text) fail(key);
          c.products.forEach(({ state, values }, i) => {
            const row = el("items").rows[i];
            if (
              row.className !== state ||
              !same(
                Array.from(row.cells, (x) => x.textContent),
                values,
              )
            )
              fail("products");
          });
          c.rows.forEach((values, i) => {
            const row = el("summaryRows").rows[i];
            if (
              !same(
                Array.from(row.cells, (x) => x.textContent).slice(1),
                values,
              )
            )
              fail("summary table");
          });
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail("overflow");
        }
        return issues;
      }, cases);
      assert.deepEqual(
        problems,
        [],
        "viewport " + width + ": " + JSON.stringify(problems),
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "80 outcomes × 5 viewports, real bodies and all controls",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
