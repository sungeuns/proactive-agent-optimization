"use strict";
// Compare every visible cell with the archived paired outcomes before optional browser execution.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const vm = require("node:vm");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-factor.ko.html");
const html = fs.readFileSync(file, "utf8");
const archive = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-factor.json"),
    "utf8",
  ),
).groups;
const stores = ["earlier", "holdout", "extension", "initial"];
const controls = [
  "union",
  "aware_union",
  "aware",
  "fresh",
  "local",
  "changed",
  "drop",
  "price",
  "html",
];
const columns = [
  "chosen",
  "hit",
  "missed",
  "same_hit",
  "outside",
  "duplicate",
  "unclosed",
];
const fmt = (n) => n.toLocaleString("ko-KR");
const signed = (n) => (n > 0 ? "+" : "") + fmt(n);
function embedded(id) {
  const match = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(match, id);
  return match[1];
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(html, /<(?:a|iframe|img|link)\s|<script[^>]*\ssrc=/i);
const samples = JSON.parse(embedded("samples"));
assert.deepEqual(samples, archive);
const model = vm.runInNewContext(
  embedded("model") + "\ncompare",
  Object.create(null),
  { timeout: 1000 },
);
function verifyCell(group, source, cell) {
  assert.equal(
    source.chosen,
    source.hit + source.duplicate + source.outside + source.unclosed,
  );
  assert.equal(source.missed + source.hit, group.eligible);
  assert.ok(source.same_hit <= Math.min(source.hit, group.same));
  assert.deepEqual(
    cell.values,
    columns.map((k) => fmt(source[k])),
  );
  assert.equal(cell.hit, fmt(source.hit) + "건");
  if (group.eligible) {
    const rate = (source.hit / group.eligible) * 100;
    assert.ok(Math.abs(cell.rate - rate) < 1e-10);
    assert.equal(cell.percent, rate.toFixed(2) + "%");
  } else {
    assert.equal(cell.rate, null);
    assert.equal(cell.percent, "계산 불가");
  }
}
function verifyPair(step, start, end, gain, loss, label) {
  assert.equal(end.hit - start.hit, gain - loss);
  assert.equal(step.net, signed(end.hit - start.hit) + "건");
  assert.equal(
    step.pairs,
    "새로 찾음 " + fmt(gain) + "건 · 잃음 " + fmt(loss) + "건",
  );
  assert.equal(step.negative, end.hit < start.hit);
  assert.equal(step.title, label);
}
const cases = [];
for (const store of stores)
  for (const period of [7, 14]) {
    const g = archive[store][period],
      periodic = g.periodic,
      mixed = g.mixed;
    assert.equal(g.eligible % (4 * period), 0);
    assert.equal(g.same % (4 * period), 0);
    assert.equal(g.eligible === 0, store === "initial");
    for (const clock of [periodic, mixed]) {
      assert.ok(clock.checks <= g.allocated && clock.moved <= clock.checks);
      assert.deepEqual(clock.arms.html, clock.arms.seller);
      assert.equal(clock.arms.price.hit, clock.arms.seller.hit);
      assert.ok(clock.arms.price.outside > clock.arms.seller.outside);
    }
    for (const control of controls)
      for (const order of ["evidence", "timing"]) {
        const expected = JSON.parse(
          JSON.stringify(model(samples, store, period, control, order)),
        );
        const { cells, steps, summary } = expected;
        const a = periodic.arms[control],
          b = periodic.arms.seller,
          c = mixed.arms[control],
          d = mixed.arms.seller;
        assert.equal(cells.length, 4);
        [a, b, c, d].forEach((row, i) => verifyCell(g, row, cells[i]));
        assert.equal(steps.length, 3);
        if (order === "evidence") {
          verifyPair(
            steps[0],
            a,
            b,
            a.seller_gain,
            a.seller_loss,
            "① → ② 정상가 기록 사용",
          );
          verifyPair(
            steps[1],
            b,
            d,
            d.timing_gain,
            d.timing_loss,
            "② → ④ 확인 앞당김",
          );
        } else {
          verifyPair(
            steps[0],
            a,
            c,
            c.timing_gain,
            c.timing_loss,
            "① → ③ 확인 앞당김",
          );
          verifyPair(
            steps[1],
            c,
            d,
            c.seller_gain,
            c.seller_loss,
            "③ → ④ 정상가 기록 사용",
          );
        }
        verifyPair(
          steps[2],
          a,
          d,
          a.combined_gain,
          a.combined_loss,
          "① → ④ 전체 차이",
        );
        assert.ok(summary.source.includes(fmt(g.profiles) + "개"));
        assert.ok(summary.same.includes(fmt(g.same) + "건"));
        for (const checks of [
          g.allocated,
          periodic.checks,
          mixed.checks,
          mixed.moved,
        ])
          assert.ok(summary.checks.includes(fmt(checks) + "회"));
        if (g.eligible) {
          assert.ok(
            summary.basis.startsWith(fmt(g.eligible / (period * 4)) + "구간"),
          );
          assert.ok(summary.basis.endsWith("4개 = " + fmt(g.eligible) + "건"));
          if (control === "price")
            assert.ok(summary.interaction.includes(fmt(c.outside) + "건"));
          else if (control === "html")
            assert.ok(summary.interaction.includes("일치"));
          else
            assert.ok(
              summary.interaction.includes(
                signed(order === "evidence" ? d.hit - c.hit : b.hit - a.hit) +
                  "건",
              ),
            );
        } else assert.ok(summary.interaction.includes("비교할 수 없어요"));
        cases.push({ store, period, control, order, ...expected });
      }
  }
assert.equal(cases.length, 144);
assert.deepEqual(
  cases[0].cells.map((c) => c.hit),
  ["36,900건", "52,524건", "55,168건", "73,225건"],
);
assert.deepEqual(
  cases[0].steps.map((s) => s.net),
  ["+15,624건", "+20,701건", "+36,325건"],
);
assert.deepEqual(
  cases[1].steps.map((s) => s.net),
  ["+18,268건", "+18,057건", "+36,325건"],
);
assert.equal(cases[0].steps[1].pairs, "새로 찾음 21,576건 · 잃음 875건");
console.log(
  "PASS 144 factor comparisons, 576 cells, 432 paired effects, including empty denominator",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    page.setDefaultTimeout(10000);
    const errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(await page.locator("#matrix .cell").count(), 4);
    assert.equal(
      await page.locator("#control option").count(),
      controls.length,
    );
    for (const key of ["store", "period", "control"])
      assert.equal(
        await page.locator("#" + key).inputValue(),
        String(cases[0][key]),
      );
    assert.deepEqual(
      await page.locator(".score b").allTextContents(),
      cases[0].cells.map((c) => c.hit),
    );
    for (const control of ["aware_union", "html", "price", "union"]) {
      const trigger = page.locator("#quick-" + control);
      await trigger.click();
      assert.equal(await trigger.getAttribute("aria-pressed"), "true");
      assert.equal(await page.locator("#control").inputValue(), control);
    }
    for (const width of [320, 390, 768, 1060, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const problems = await page.evaluate((items) => {
        const el = (id) => document.getElementById(id),
          problems = [];
        for (const c of items) {
          const fail = (what) =>
            problems.push([c.store, c.period, c.control, c.order, what]);
          for (const id of ["store", "period", "control"]) {
            const input = el(id);
            if (input.value !== String(c[id])) {
              input.value = String(c[id]);
              input.dispatchEvent(new Event("change"));
            }
            if (input.value !== String(c[id])) fail(id);
          }
          el(c.order).click();
          if (
            el(c.order).getAttribute("aria-pressed") !== "true" ||
            document.querySelectorAll(".path [aria-pressed=true]").length !== 1
          )
            fail("order");
          for (const [id, text] of Object.entries(c.summary))
            if (el(id).textContent !== text) fail(id);
          c.cells.forEach((cell, i) => {
            const box = el("matrix").children[i];
            if (
              box.classList.contains("active") !==
              (i === (c.order === "timing" ? 2 : 1))
            )
              fail("active");
            if (
              box.querySelector(".score b").textContent !== cell.hit ||
              box.querySelector(".score span").textContent !== cell.percent
            )
              fail("score");
            const width = parseFloat(box.querySelector(".track i").style.width);
            if (
              !Number.isFinite(width) ||
              Math.abs(width - (cell.rate ?? 0)) > 0.001
            )
              fail("width");
            const values = Array.from(el("rows").rows[i].cells)
              .slice(1)
              .map((td) => td.textContent);
            if (JSON.stringify(values) !== JSON.stringify(cell.values))
              fail("table");
          });
          c.steps.forEach((step, i) => {
            const box = el("steps").children[i];
            if (
              box.querySelector("span").textContent !== step.title ||
              box.querySelector("b").textContent !== step.net ||
              box.querySelector("p").textContent !== step.pairs
            )
              fail("effect");
          });
          if (document.documentElement.scrollWidth > window.innerWidth)
            fail("horizontal overflow");
        }
        return problems.slice(0, 8);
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
      "144 scenarios × 5 viewports and four shortcuts",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
