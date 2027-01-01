"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.join(__dirname, "..");
const read = (file) => fs.readFileSync(path.join(root, file), "utf8");
const {
  assess,
  summary,
  counts,
  keys,
  costs,
  factor,
} = require("../docs/lantern-tap.js");
const archive = JSON.parse(read("results/lantern-tap-panel.json"));
function records() {
  return JSON.parse(
    read("docs/lantern-tap-data.js").match(
      /^window\.tapRecords\s*=\s*(\{.*\});?\s*$/s,
    )[1],
  );
}
const prices = [
  102000, 100000, 99000, 99000, 100001, 98000, 102000, 102000, 99000, 98000,
  103000, 97000, 97000, 102000, 99000, 98000, 101000, 100000, 102000, 99000,
  114000,
];
const metrics = ["shown", "duplicate", "read", "cart", "bytes"];
test("replay each rule independently at every integer boundary", () => {
  const trace = prices.map((total, i) => ({
    total,
    drop: total < prices[i - 1],
    live: prices[i - 1] > 100000 && total <= 100000,
  }));
  assert.deepEqual(summary(trace), { steps: 21, drops: 10, entries: 7 });
  for (const cap of new Set(prices.flatMap((n) => [n - 1, n, n + 1]))) {
    let remembered = null,
      previous = null;
    for (const [i, row] of trace.entries()) {
      const got = assess(trace, i, cap);
      assert.equal(got.known, remembered);
      assert.equal(got.before, previous);
      const fresh = previous > cap && row.total <= cap;
      const signal = i > 0 && row.total < previous && row.total <= cap;
      assert.deepEqual(got.check, [
        fresh,
        signal && remembered > cap,
        signal && Math.max(remembered, row.total + 1) > cap,
        fresh,
        signal,
      ]);
      if (!i || row.total < previous) remembered = row.total;
      previous = row.total;
    }
  }
});
test("all 144 historical choices agree with stored costs, including registration", () => {
  for (const span of [7, 14, 21])
    for (const k of [1, 3, 10, 20])
      for (const mode of ["item", "group4", "all"])
        for (const event of ["strict", "extended"])
          for (const join of [false, true]) {
            for (const [i, r] of costs(
              archive,
              span,
              k,
              mode,
              event,
              join,
            ).entries()) {
              const record = archive.results[i + 1][span + "/visible/" + k],
                expected = record[mode];
              assert.equal(r.direct, record[join ? "with_signup" : "base"]);
              const rounded = (number) => Math.round(number * 10000) / 10000;
              assert.equal(
                rounded(r.direct / r.rows),
                expected[event + (join ? "_signup" : "_rows")],
              );
              assert.equal(rounded(r.outside), expected.outside_pct);
              if (!join || event === "extended")
                assert.equal(
                  rounded(r.direct / r.messages),
                  expected[event + "_messages" + (join ? "_signup" : "")],
                );
              else {
                const c =
                  archive.source[i + 1].groups[span + "/visible/" + k].cost;
                assert.equal(
                  r.messages,
                  c[mode + "_channels"] + c[mode + "_bursts"],
                );
              }
            }
          }
  assert.equal(factor(1, 2), "2.00배 많음");
  assert.equal(factor(2, 1), "2.00배 적음");
  assert.equal(factor(1, 1), "동일");
});
test("measured inputs, carts and actual display samples match the public trace", () => {
  const { panel, trace } = records();
  assert.deepEqual(panel, archive);
  const { rows } = JSON.parse(read("results/measured/lantern-tap.json"));
  assert.equal(rows.length, prices.length);
  assert.deepEqual(
    trace.map((r) => r.total),
    prices,
  );
  for (const [i, row] of rows.entries()) {
    const { event, actions, truth } = row,
      r = trace[i],
      receipt = truth[1].after;
    const { unit, fee, rev, status } = event.read;
    assert.deepEqual(
      [r.unit, r.fee, r.total],
      [
        Number(receipt.unit),
        Number(receipt.totals.total_shipping),
        Number(receipt.totals.total_price),
      ],
    );
    assert.deepEqual(
      [r.unit, r.fee, r.rev, r.status, r.cause],
      [unit, fee, rev, status, event.cause],
    );
    assert.equal(r.drop, r.total < prices[i - 1]);
    assert.equal(r.live, prices[i - 1] > 100000 && r.total <= 100000);
    assert.equal(Boolean(event.notice), i === 0 || r.drop);
    if (event.notice) assert.equal(event.notice.prev, i ? prices[i - 1] : null);
    const calc = assess(trace, i, 100000);
    for (const [j, k] of keys.entries()) {
      const a = actions[k],
        lane = r.lanes[k];
      assert.equal(lane.read, Number(Boolean(a)));
      assert.equal(
        lane.bytes,
        !a
          ? 0
          : k === "pair"
            ? Buffer.byteLength(JSON.stringify(event.notice)) + 1
            : Buffer.byteLength(row.page[1]),
      );
      assert.equal(lane.cart, Number(calc.check[j]));
      assert.equal(lane.cart, Number(Boolean(a?.cart)));
      if (!a?.screen) {
        assert.deepEqual(
          [lane.shown, lane.duplicate, lane.first, lane.visible],
          [0, 0, null, null],
        );
        continue;
      }
      assert.equal(Number(a.cart[1].after.totals.total_price), r.total);
      const expected = "LOC01-" + r.total + "exact";
      const frames = a.screen[1],
        exact = frames.filter((f) => f[1] === expected);
      assert.ok(exact.length);
      assert.equal(lane.first, exact[0][2] - row.at);
      // Only a continuous run of exact samples proves visibility.
      let begin = null,
        longest = 0;
      for (const [t, label, end] of frames) {
        if (label !== expected) begin = null;
        else {
          begin ??= end;
          longest = Math.max(longest, t - begin);
        }
      }
      assert.equal(lane.visible, longest);
      assert.ok(lane.visible >= 500);
      assert.ok(
        frames.some(
          ([t, key, end]) =>
            t >= exact.at(-1)[2] && key === "blank" && end < row.close,
        ),
      );
      assert.deepEqual(
        [lane.shown, lane.duplicate],
        [Number(r.live), Number(!r.live)],
      );
    }
  }
  assert.deepEqual(counts(trace, "shown"), [7, 1, 2, 7, 7]);
  assert.deepEqual(counts(trace, "duplicate"), [0, 0, 0, 0, 3]);
  assert.deepEqual(counts(trace, "read"), [19, 11, 11, 11, 11]);
});
if (process.env.LANTERN_TAP_BROWSER === "1")
  test("desktop and mobile controls work offline in both file editions", async () => {
    const { trace } = records();
    const browser = await require("playwright").chromium.launch();
    try {
      for (const single of [true, false]) {
        const page = await browser.newPage({
          offline: true,
          hasTouch: true,
          locale: "ko-KR",
          serviceWorkers: "block",
        });
        const errors = [],
          requests = [];
        page.on("pageerror", (e) => errors.push(e.message));
        page.on("console", (e) => {
          if (e.type() === "error") errors.push(e.text());
        });
        page.on("request", (r) => requests.push(r.url()));
        const file = pathToFileURL(
          path.join(
            root,
            single
              ? "artifacts/OfferWatch-Tap.ko.html"
              : "docs/lantern-tap.ko.html",
          ),
        ).href;
        await page.goto(file);
        assert.equal(await page.locator("#strip button").count(), 21);
        assert.equal(await page.locator("#strip .offer").count(), 7);
        assert.equal(await page.locator("#strip .drop").count(), 3);
        for (const width of [1120, 375, 320]) {
          await page.setViewportSize({ width, height: 990 });
          const press = (locator) =>
            width >= 1000 ? locator.click() : locator.tap();
          const fits = async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
              file + " @ " + width,
            );
          const select = async (name, value) =>
            page.selectOption("#" + name, value);
          await press(page.locator("#again"));
          await select("metric", "shown");
          for (const [name, value] of Object.entries({
            mode: "all",
            join: "no",
            events: "strict",
            watches: "20",
            span: "21",
          }))
            await select(name, value);
          await page.evaluate(() => scrollTo(0, 0));
          await fits();
          assert.deepEqual(
            await page.locator("#quotes strong").allTextContents(),
            ["99,000원", "100,001원", "98,000원"],
          );
          assert.match(await page.textContent("#reason"), /1원 넘었습니다/);
          assert.match(
            await page.textContent("#estimate"),
            /8\.24배.*54\.82배.*8\.65배.*51\.35배/,
          );
          if (single && process.env.TAP_CAPTURE === "1")
            await page.screenshot({
              path: "/tmp/tap169-" + width + ".png",
              fullPage: true,
            });
          const chart = await page.textContent("#chart");
          for (const [budget, expected] of [
            ["100001", /이어졌습니다/],
            ["97000", /예산 밖/],
            ["98000", /새 기회/],
          ]) {
            await select("budget", budget);
            assert.match(await page.textContent("#headline"), expected);
            assert.match(await page.textContent("#scope"), /실측은 10만 원/);
            assert.equal(await page.textContent("#chart"), chart);
            await fits();
          }
          const detail = page.locator("summary").first();
          await press(detail);
          for (const [name, selector, text] of [
            ["inside", "#detail", /중복 표시/],
            ["free", "#price", /배송비 0원/],
            ["exact", "#reason", /정확히|예산과 같습니다/],
            ["timer", "#scope", /예정 종료/],
          ]) {
            await press(page.locator("#" + name));
            assert.equal(await page.inputValue("#budget"), "100000");
            assert.match(await page.textContent(selector), text);
            await fits();
          }
          for (const i of [0, 3, 5, 7, 11, 19, 20]) {
            const button = page.locator("#strip button").nth(i);
            await press(button);
            assert.equal(await button.getAttribute("aria-pressed"), "true");
            assert.equal(
              await page.locator("#strip [aria-pressed=true]").count(),
              1,
            );
            assert.ok(
              (await page.textContent("#price")).endsWith(
                prices[i].toLocaleString("ko-KR") + "원",
              ),
            );
            assert.deepEqual(
              await page.locator("#detail .card span").allTextContents(),
              keys.map((k) => {
                const r = trace[i].lanes[k];
                return r.duplicate
                  ? "중복 표시"
                  : r.shown
                    ? "새 기회 표시"
                    : trace[i].live
                      ? "놓침"
                      : r.read
                        ? "표시 없음"
                        : "수신 없음";
              }),
            );
            await fits();
          }
          await press(detail);
          for (const metric of metrics) {
            await select("metric", metric);
            const values = await page
              .locator("#chart .bar strong")
              .allTextContents();
            assert.deepEqual(
              values.map((v) => parseInt(v.replaceAll(",", ""), 10)),
              counts(trace, metric),
            );
            await fits();
          }
          for (const [name, value, pattern] of [
            ["join", "yes", /4\.05배.*4\.70배/],
            ["events", "extended", /2\.39배.*2\.21배/],
            ["mode", "group4", /4\.35배.*4\.13배/],
            ["mode", "item", /9\.04배.*6\.99배/],
            ["mode", "all", /2\.39배/],
            ["watches", "1", /많음/],
            ["watches", "20", /2\.39배/],
            ["span", "14", /2\.35배.*1\.55배/],
            ["span", "7", /1\.66배.*1\.50배/],
          ]) {
            await select(name, value);
            assert.match(await page.textContent("#estimate"), pattern);
            await fits();
          }
          for (const more of await page.locator("summary").all()) {
            await press(more);
            await fits();
            await press(more);
          }
        }
        assert.deepEqual(errors, []);
        assert.deepEqual(
          requests.sort(),
          (single
            ? [file]
            : [
                file,
                file.replace(".ko.html", "-data.js"),
                file.replace(".ko.html", ".js"),
              ]
          ).sort(),
        );
        await page.close();
      }
    } finally {
      await browser.close();
    }
  });
