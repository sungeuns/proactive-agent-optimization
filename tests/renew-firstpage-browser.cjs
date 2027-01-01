"use strict";
const assert = require("node:assert/strict"),
  vm = require("node:vm"),
  fs = require("node:fs"),
  path = require("node:path");
const read = (f) => fs.readFileSync(path.resolve(__dirname, "..", f), "utf8");
const html = read("docs/renew-firstpage.ko.html");
const measured = JSON.parse(
  read("results/measured/catch-renew-firstpage.json"),
).rows;
const rows = JSON.parse(
  html.match(
    /<script type="application\/json" id="source">([\s\S]*?)<\/script>/,
  )[1],
);
const keys = ["html", "json", "first", "drain", "compact"];
const summary = measured.map(({ shop, rank, lag, state, limit, arms }) => ({
  shop,
  rank,
  lag,
  state,
  limit,
  arms: Object.fromEntries(
    keys.map((k) => {
      const { ms, bytes, pages } = arms[k];
      return [k, { ms, bytes, pages }];
    }),
  ),
}));
assert.deepEqual(rows, summary);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|fetch|WebSocket|XMLHttpRequest|sendBeacon|innerHTML|indexedDB)\b/,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  model,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const flow = JSON.parse(
  html.match(
    /<script type="application\/json" id="flow">([\s\S]*?)<\/script>/,
  )[1],
);
const storeRows = JSON.parse(
  read("results/measured/catch-renew-firstpage-flow.json"),
).stores.flatMap((s) => s.rows);
assert.equal(storeRows.length, rows.length);
const streams = ["1", "20", "101"];
const flowLimits = new Set([350]);
assert.deepEqual(
  flow,
  storeRows.map((r, i) => {
    for (const attr of ["shop", "lag", "limit", "state", "rank"])
      assert.equal(r[attr], rows[i][attr]);
    assert.equal(r.batch.saved, r.times[r.rank - 1]);
    return streams.map((k, j) => {
      const a = r.arms[k],
        off = r.state === "off";
      assert.equal(a.items, off ? 0 : 101);
      assert.equal(a.lines, off ? 0 : [101, 6, 1][j]);
      assert.equal(a.bytes, off ? 0 : [2414, 2224, 2214][j]);
      if (r.state !== "ok") {
        assert.equal(a.shown, undefined);
        return null;
      }
      assert.equal(a.text, k + " · OW-D · 110,000원");
      const elapsed = a.shown - r.batch.saved;
      assert.ok(elapsed > 0 && a.shown >= a.checked);
      flowLimits.add(elapsed);
      flowLimits.add(elapsed + 1);
      return elapsed;
    });
  }),
);
for (const d of flowLimits)
  for (const k of streams) {
    const expected = storeRows.filter(
      (r) => r.state === "ok" && r.arms[k].shown < r.batch.saved + d,
    ).length;
    assert.equal(model.flowHits(flow, k, d), expected);
  }
assert.deepEqual(
  streams.map((k) => model.flowHits(flow, k, 350)),
  [23, 19, 8],
);
for (const cut of flowLimits) {
  const instant = storeRows.filter(
    (r) => r.state === "ok" && r.arms[1].shown < r.batch.saved + cut,
  );
  const full = storeRows.filter(
    (r) => r.state === "ok" && r.arms[101].shown < r.batch.saved + cut,
  );
  assert.deepEqual(Array.from(model.flowPair(flow, cut)), [
    instant.filter((r) => !full.includes(r)).length,
    full.filter((r) => !instant.includes(r)).length,
  ]);
}
assert.deepEqual(Array.from(model.flowPair(flow, 350)), [16, 1]);
console.log(
  "Stream verified 90 records,",
  flowLimits.size,
  "deadlines from product save.",
);
const limits = new Set([1, 350]);
assert.equal(rows.length, 30);
for (const shop of [1, 2]) {
  const shopRows = rows.filter((r) => r.shop === shop);
  for (const rank of [1, 20, 21, 60, 100, 101])
    for (const lag of [40, 120])
      assert.equal(
        shopRows.filter(
          (r) => r.state === "ok" && r.rank === rank && r.lag === lag,
        ).length,
        1,
      );
  for (const state of ["fee", "stock", "off"])
    assert.equal(shopRows.filter((r) => r.state === state).length, 1);
}
for (const [i, r] of rows.entries()) {
  assert.equal(r.limit, 350);
  const off = r.state === "off";
  for (const k of keys) {
    const { ms, bytes, pages } = r.arms[k];
    const { trace, text } = measured[i].arms[k];
    const missed = k === "first" && r.rank > 20;
    assert.equal(pages, off ? 0 : k === "drain" ? Math.ceil(r.rank / 20) : 1);
    assert.equal(ms === null, r.state !== "ok" || missed);
    assert.equal(bytes === 0, off);
    assert.ok(Number.isSafeInteger(bytes) && bytes >= 0);
    assert.equal(
      bytes,
      trace.reduce((s, e) => s + e[1], 0),
    );
    assert.equal(trace.length, pages + Number(!off && !missed));
    if (ms !== null) {
      assert.ok(Number.isSafeInteger(ms) && ms > 0 && ms >= trace.at(-1)[2]);
      assert.equal(text, k + " · OW-D · 1개 · 110,000원");
      assert.equal(model.classify(r, k, ms), "late");
      assert.equal(model.classify(r, k, ms + 1), "hit");
      limits.add(ms);
      limits.add(ms + 1);
    } else assert.equal(text, undefined);
  }
  const visible = keys.map((k) => r.arms[k].ms).filter((ms) => ms !== null);
  assert.equal(
    model.lastCard(r),
    visible.length ? Math.max(...visible) + 1 : null,
  );
}
const artifact = { state: "off", arms: { html: { ms: 1 } } };
assert.equal(model.classify(artifact, "html", 350), "false");
assert.equal(model.rollup([artifact], "html", 350).false, 1);
for (const x of [1.5, 0, -3, "100", NaN, Infinity, null])
  assert.throws(() => model.classify(rows[0], "first", x));
const ok = rows.filter((r) => r.state === "ok");
const pairs = keys.flatMap((k, i) =>
  keys.slice(i + 1).map((other) => [k, other]),
);
let cases = 0;
for (const cut of limits) {
  const onTime = (k) =>
    new Set(
      rows.flatMap((r, i) =>
        r.state === "ok" &&
        Number.isInteger(r.arms[k].ms) &&
        r.arms[k].ms <= cut - 1
          ? [i]
          : [],
      ),
    );
  for (const k of keys) {
    const sum = model.rollup(rows, k, cut);
    const n = onTime(k).size;
    const missing = ok.filter((r) => r.arms[k].ms === null).length;
    assert.equal(sum.hit, n);
    assert.equal(sum.missing, missing);
    assert.equal(sum.late, 24 - n - missing);
    assert.equal(sum.excluded, 6);
    assert.equal(sum.false, 0);
    assert.equal(
      sum.bytes,
      rows.reduce((s, r) => s + r.arms[k].bytes, 0),
    );
  }
  for (const [left, right] of pairs) {
    const a = onTime(left),
      b = onTime(right);
    const common = [...a].filter((i) => b.has(i)).length;
    const p = model.paired(rows, left, right, cut);
    assert.equal(p.both, common);
    assert.equal(p.left, a.size - common);
    assert.equal(p.right, b.size - common);
    assert.equal(p.neither, 24 - new Set([...a, ...b]).size);
    assert.deepEqual(
      Array.from(p.different),
      rows.flatMap((r, i) => (a.has(i) !== b.has(i) ? [i] : [])),
    );
    cases++;
  }
}
console.log(
  "FirstPage verified 30 scenes, 150 traces,",
  limits.size,
  "deadlines and",
  cases,
  "pair comparisons.",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function browser() {
  const b = await require("playwright").chromium.launch({
    args: ["--disable-gpu"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await b.newPage({
      offline: true,
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => errors.push(r.url()));
    page.setDefaultTimeout(4000);
    await page.setContent(html);
    const el = (id) => page.locator("#" + id),
      txt = (id) => el(id).textContent(),
      click = (id) => el(id).click(),
      select = (id) => el("scene").selectOption(String(id));
    const fmt = (n) => n.toLocaleString("ko-KR");
    const init = rows.findIndex(
      (r) =>
        r.shop === 1 && r.state === "ok" && r.rank === 101 && r.lag === 120,
    );
    const inspect = async (index, cut) => {
      const r = rows[index];
      assert.equal(await el("scene").inputValue(), String(index));
      assert.equal(await el("limit").inputValue(), String(cut));
      assert.equal(await txt("deadline"), fmt(cut) + "ms");
      assert.equal(await el("streamRange").inputValue(), String(cut));
      assert.deepEqual(
        await page
          .locator("#plans progress")
          .evaluateAll((bars) => bars.map((bar) => bar.value)),
        streams.map((k) => model.flowHits(flow, k, cut)),
      );
      assert.deepEqual(await page.locator("#plans .desc").allTextContents(), [
        "연결당 101줄 · 2,414B",
        "연결당 6줄 · 2,224B",
        "연결당 1줄 · 2,214B",
      ]);
      if (r.state === "ok") {
        const text = await txt("streamText");
        for (const t of flow[index])
          assert.ok(
            text.includes(t + "ms (" + (t < cut ? "성공" : "지각") + ")"),
          );
      } else assert.match(await txt("streamText"), /제외/);
      assert.equal(await el("last").isDisabled(), r.state !== "ok");
      const shown = await page
        .locator(".trace")
        .evaluateAll((traces) =>
          traces.map((t) => [
            t.dataset.arm,
            t.querySelector(".stamp").textContent,
            t.querySelector(".result").textContent,
            t.querySelector(".bar").hidden,
            t.querySelector(".meta").textContent,
          ]),
        );
      const totals = await page
        .locator("#records tr")
        .evaluateAll((trs) =>
          trs.map((tr) => [
            tr.dataset.arm,
            ...Array.from(tr.querySelectorAll("td"), (c) => c.textContent),
          ]),
        );
      assert.deepEqual(
        shown,
        keys.map((k) => {
          const a = r.arms[k];
          const labels = {
            excluded: "제외",
            hit: "마감 전",
            late: "마감 이후",
            missing: "미표시",
          };
          return [
            k,
            a.ms === null ? "—" : fmt(a.ms) + "ms",
            labels[model.classify(r, k, cut)],
            a.ms === null,
            a.pages + "회 · " + fmt(a.bytes) + "B",
          ];
        }),
      );
      assert.deepEqual(
        totals,
        keys.map((k) => {
          const s = model.rollup(rows, k, cut);
          return [
            k,
            ...[s.hit, s.late, s.missing, s.false].map(String),
            fmt(s.bytes) + "B",
          ];
        }),
      );
    };
    await inspect(init, 350);
    await click("plus");
    await inspect(init, 351);
    await click("plus");
    await inspect(init, 352);
    await click("minus");
    await inspect(init, 351);
    await click("original");
    for (const [i, r] of rows.entries()) {
      await select(i);
      await inspect(i, 350);
      if (r.state === "ok") {
        await click("last");
        const t = model.lastCard(r);
        await inspect(i, t);
        await el("limit").press("ArrowLeft");
        await inspect(i, t - 1);
        await click("original");
      }
    }
    await click("reset");
    await el("edge").press("Enter");
    assert.match(await txt("where"), /21번째/);
    await click("edge");
    assert.match(await txt("where"), /20번째/);
    for (const i of rows.flatMap((r, i) => (r.state !== "ok" ? [i] : []))) {
      await click("ineligible");
      await inspect(i, 350);
    }
    await click("reset");
    for (const [a, b] of pairs) {
      await el("pair").selectOption(a + "-" + b);
      const p = model.paired(rows, a, b, 350);
      for (const id of ["both", "left", "right", "neither"])
        assert.equal(await txt(id), p[id] + "건");
      assert.equal(await el("find").isDisabled(), !p.different.length);
      if (p.different.length) {
        const i = Number(await el("scene").inputValue());
        await click("find");
        await inspect(p.different.find((x) => x > i) ?? p.different[0], 350);
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "scene",
        );
      }
    }
    await el("limit").press("Home");
    assert.equal(await txt("deadline"), "1ms");
    assert.equal(await el("minus").isDisabled(), true);
    assert.equal(await el("find").isDisabled(), true);
    await click("reset");
    await page.locator(".streamLink").click();
    await click("streamExample");
    await inspect(0, 350);
    assert.match(await txt("flowDelta"), /16건.* 1건/);
    assert.match(
      await txt("streamText"),
      /282ms .성공.*365ms .지각.*732ms .지각/,
    );
    await click("streamReverse");
    await inspect(18, 350);
    assert.match(
      await txt("streamText"),
      /368ms .지각.*335ms .성공.*302ms .성공/,
    );
    await el("streamRange").press("Home");
    await inspect(18, 1);
    await el("streamRange").press("End");
    await inspect(18, 1000);
    const widths = [
      280, 300, 320, 321, 360, 370, 375, 390, 411, 445, 446, 550, 630, 631, 700,
      701, 740, 820, 870, 871, 920, 980, 1060, 1061, 1120, 1280, 1440,
    ];
    for (const state of ["default", "end", "off"]) {
      await click("reset");
      if (state === "end") {
        await el("limit").press("End");
        assert.equal(await el("plus").isDisabled(), true);
        await el("pair").selectOption("drain-compact");
      }
      if (state === "off")
        await select(rows.findIndex((r) => r.state === "off"));
      for (const width of widths) {
        await page.setViewportSize({ width, height: 810 });
        const broken = await page.evaluate(() =>
          [
            document.documentElement,
            ...document.querySelectorAll(
              "header,main,section,.streamControls,.plans,article,.buttons,.subhead,.chart,.figure,.trace,.key,.label,.meta,.time,button,select,.steps,label,footer,.spread,table,tbody,td,dl",
            ),
          ]
            .filter(
              (el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth,
            )
            .map((el) => [
              el.id || el.className || el.tagName,
              el.scrollWidth,
              el.clientWidth,
            ]),
        );
        const badBars = await page.evaluate(
          () =>
            Array.from(document.querySelectorAll(".bar:not([hidden])")).filter(
              (bar) => {
                const box = bar.getBoundingClientRect();
                const time = bar
                  .closest(".trace")
                  .querySelector(".time")
                  .getBoundingClientRect();
                const width = bar.parentElement.getBoundingClientRect().width;
                const max = Number(document.querySelector("#limit").max);
                const stamp = parseInt(
                  bar
                    .closest(".trace")
                    .querySelector(".stamp")
                    .textContent.replaceAll(",", ""),
                  10,
                );
                return (
                  Math.abs(box.width - (width * stamp) / max) > 0.1 ||
                  (time.top < box.bottom &&
                    time.bottom > box.top &&
                    box.right + 5 > time.left)
                );
              },
            ).length,
        );
        assert.equal(badBars, 0, state + " bar alignment " + width);
        assert.deepEqual(
          broken,
          [],
          state + " " + width + "px " + JSON.stringify(broken),
        );
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      "Offline Chromium verified 30 scenes, 10 pairs, strict boundary, keyboard, and 3 states at",
      widths.length,
      "widths.",
    );
  } finally {
    await b.close();
  }
}
browser().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
