"use strict";
const assert = require("node:assert/strict"),
  { createHash } = require("node:crypto"),
  { isDeepStrictEqual } = require("node:util"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-quotepulse.ko.html"),
  copy = process.env.OW_QUOTEPULSE_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const rows = JSON.parse(
  html.match(
    /<script id="records" type="application\/json">([\s\S]*?)<\/script>/,
  )[1],
);
// Keep the UI and the saved, independently captured cart evidence in lockstep.
const raw = fs.readFileSync(
  path.resolve(
    __dirname,
    "../results/measured/catch-renew-quotepulse-plugin.json",
  ),
);
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "477098740f0732f415dc55b559d5da21d9dd5b8659083129e011e32f705d4a2d",
);
const { shops } = JSON.parse(raw);
assert.deepEqual(
  shops.map((s) => [s.tables, s.rows.length]),
  [
    [false, 16],
    [true, 16],
  ],
);
const replay = shops[0].rows.map((r, i, series) => {
  const prior = series[i - 1];
  const { units, carts, events } = r;
  const changed =
    !prior ||
    !isDeepStrictEqual(r.html, prior.html) ||
    !isDeepStrictEqual(units, prior.units);
  assert.equal(r.surface, "");
  const two = carts[0].lines[0][2];
  for (const cart of carts.slice(0, 2)) {
    assert.equal(cart.lines[0][0], 2);
    assert.equal(cart.lines[1][0], 1);
    assert.equal(two + units[1], cart.total);
  }
  return [units[0], units[1], two, changed, Boolean(events.rule)];
});
assert.deepEqual(rows, replay);
assert.match(html, /실험 매장 · 16판/);
assert.match(
  html,
  /두 번째 실험 매장에서는 예산 28만 원 기준으로\s+카트를 다시 열지 않고도 수량표에서 진입 6건/,
);
// Only the visible quantity table is public. A one-item row does not quote
// the two-item price. In this shop the ordinary unit applies in its absence.
const tableTotals = shops[1].rows.map(({ surface, units, carts }) => {
  const quote = surface.match(
    /^Title Range Discount QuotePulse local ([12]) [0-9]+% &#8361;([0-9,]+)$/,
  );
  assert.ok(!surface || quote);
  const a =
    quote?.[1] === "2" ? Number(quote[2].replaceAll(",", "")) : units[0];
  const total = a * 2 + units[1];
  for (const cart of carts.slice(0, 2)) assert.equal(total, cart.total);
  return total;
});
assert.equal(
  tableTotals.filter(
    (p, i) => i > 0 && tableTotals[i - 1] > 280000 && p <= 280000,
  ).length,
  6,
);
const { compare, permission, readCap, DEFAULT_CAP, MODES, AGENTS } =
  runInNewContext(
    model + "\n;({compare,permission,readCap,DEFAULT_CAP,MODES,AGENTS})",
  );
const clean = (x) => JSON.parse(JSON.stringify(x));
assert.equal(DEFAULT_CAP, 280000);
assert.deepEqual(clean(AGENTS), [1, 8, 64, 128]);
assert.deepEqual(clean(MODES), ["unit", "each", "shared", "html", "rule"]);
const keys = ["carts", "hits", "missed", "extra", "wrong"];
const scores = (r) =>
  Array.from(MODES, (k) => keys.map((x) => r.methods[k][x]));
const fmt = (n) => n.toLocaleString("ko-KR");
function oracle(data, cap, agents) {
  const carts = data.map(([, b, t]) => t + b),
    prices = data.map(([a, b]) => a * 2 + b);
  const crossings = (r) => r.map((x, i) => i > 0 && r[i - 1] > cap && x <= cap);
  const truth = crossings(carts),
    n = truth.filter(Boolean).length;
  const cached = (index) =>
    data.map(
      (_, i) => carts[data.slice(0, i + 1).findLastIndex((x) => x[index])],
    );
  function score(values, reads) {
    const flags = crossings(values);
    const hits = flags.filter(
      (v, i) => v && truth[i] && values[i] === carts[i],
    ).length;
    return [
      reads,
      hits,
      n - hits,
      flags.filter(Boolean).length - hits,
      values.filter((x, i) => x !== carts[i]).length,
    ];
  }
  return [
    score(prices, 0),
    score(carts, data.length * agents),
    score(carts, data.length),
    score(cached(3), data.filter((x) => x[3]).length),
    score(cached(4), data.filter((x) => x[4]).length),
  ];
}
let checks = 0;
function check(data, cap, agents) {
  const r = compare(data, cap, agents);
  assert.deepEqual(scores(r), oracle(data, cap, agents));
  assert.equal(r.opportunities, r.methods.shared.hits);
  assert.deepEqual(clean(r.methods.each.steps), clean(r.methods.shared.steps));
  for (const own of [true, false])
    for (const same of [true, false]) {
      const grant = permission(r, own, same);
      assert.equal(grant.status, same ? (own ? "enabled" : "preview") : "hold");
      assert.equal(grant.notices.length, own && same ? r.opportunities : 0);
      for (const n of grant.notices)
        assert.ok(n.revision > 1 && n.total <= cap);
    }
  checks++;
}
const points = rows.flatMap(([a, b, q]) => [2 * a + b, q + b]);
const caps = new Set([
  1,
  DEFAULT_CAP,
  4000000000,
  ...points.flatMap((x) => [x - 1, x, x + 1]),
]);
for (const cap of caps) for (const n of AGENTS) check(rows, cap, n);
// Exhaust all three transitions of visible and merchant signals as well as
// unadvertised changes at equal posted unit prices.
for (let mask = 0; mask < 512; mask++) {
  const data = [[20, 10, 40, true, true]];
  for (let j = 0; j < 3; j++) {
    const bits = (mask >> (3 * j)) & 7;
    data.push([20, 10, bits & 1 ? 30 : 40, !!(bits & 2), !!(bits & 4)]);
  }
  for (const cap of [39, 40, 49, 50]) check(data, cap, 8);
}
const fault = compare(
  [
    [20, 10, 40, true, true],
    [20, 10, 30, false, true],
    [20, 10, 30, true, false],
    [20, 10, 40, false, true],
  ],
  40,
  1,
);
assert.deepEqual(scores(fault), [
  [0, 0, 1, 0, 2],
  [4, 1, 0, 0, 0],
  [4, 1, 0, 0, 0],
  [2, 0, 1, 1, 2],
  [3, 1, 0, 0, 0],
]);
for (const bad of [
  "",
  " 1",
  "01",
  "-1",
  "0",
  "1.1",
  "1e3",
  "1,000",
  "4000000001",
])
  assert.equal(readCap(bad), null);
for (const bad of [
  null,
  {},
  [],
  rows.slice(0, 1),
  [[1, 1, 2, false, true], rows[0]],
  [rows[0], [1, 1, 1, 1, 0]],
  [rows[0], [0, 1, 2, true, true]],
])
  assert.throws(() => compare(bad));
for (const [cap, n] of [
  [0, 1],
  [4000000001, 8],
  [1, 0],
  [1, 3],
  [NaN, 1],
  ["1", 8],
])
  assert.throws(() => compare(rows, cap, n));
console.log(
  "QuotePulse",
  checks,
  "independent cases passed",
  rows.length,
  "revisions",
  JSON.stringify(scores(compare(rows))),
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 335, 355, 356, 375, 390, 420, 480, 515, 516, 590, 740, 741, 820, 920,
      940, 941, 1070, 1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [];
      page.setDefaultTimeout(4000);
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (id) => page.locator("#" + id),
        content = (id) => at(id).textContent(),
        pick = (name, i) => at(name).locator("button").nth(i).click();
      const report = async (cap, n, steps = rows) => {
        const cells = await at("summary")
          .locator("tr")
          .evaluateAll((items) =>
            items.map((r) =>
              Array.from(r.querySelectorAll("td"), (x) =>
                Number(x.textContent.replaceAll(",", "")),
              ),
            ),
          );
        assert.deepEqual(cells, oracle(steps, cap, n));
      };
      const fit = async (label) => {
        const issue = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,pre,div,small,b,span,h1,h2,h3,strong,footer,details,summary,dl,dd,dt,table,th,td,aside",
            ),
          )
            .filter(
              (x) =>
                getComputedStyle(x).display !== "inline" &&
                x.scrollWidth > x.clientWidth + 1,
            )
            .map((x) => [
              x.tagName,
              x.id,
              x.className,
              x.scrollWidth,
              x.clientWidth,
            ]),
        );
        assert.deepEqual(
          issue,
          [],
          width + "px overflow " + JSON.stringify(issue),
        );
        if (
          label &&
          process.env.OW_PREVIEW &&
          [320, 390, 1280].includes(width)
        ) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "quotepulse-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      await report(DEFAULT_CAP, 8);
      assert.equal(await content("candidates"), "");
      await fit("start");
      const drop = rows.findIndex((x, i) => i > 0 && x[4]);
      if (drop > 0) {
        await at("loss").selectOption(String(drop));
        const modified = rows.map((r, i) =>
          i === drop ? [...r.slice(0, 4), false] : r,
        );
        await report(DEFAULT_CAP, 8, modified);
        assert.match(await content("signals"), /누락 가정/);
        await fit("miss");
        await at("loss").selectOption("-1");
        await report(DEFAULT_CAP, 8);
      }
      await pick("agents", 0);
      await report(DEFAULT_CAP, 1);
      assert.match(await content("lead"), /줄일 계산이 없/);
      await pick("agents", 3);
      await report(DEFAULT_CAP, 128);
      await at("consent").press("Space");
      const count = compare(rows).opportunities;
      assert.match(await content("policy"), new RegExp(fmt(count) + "건"));
      await at("cap").fill("4000000000");
      await report(4000000000, 128);
      assert.ok(!(await at("consent").isChecked()));
      await at("consent").check();
      assert.match(await content("candidates"), /진입이 없/);
      await at("cap").fill(String(DEFAULT_CAP));
      await report(DEFAULT_CAP, 128);
      await at("consent").check();
      await at("consent").uncheck();
      assert.equal(await content("candidates"), "");
      await at("consent").check();
      await at("mismatch").check();
      assert.ok(await at("hold").isVisible());
      assert.ok(await at("analysis").isHidden());
      assert.ok(await at("consent").isDisabled());
      assert.equal(await content("candidates"), "");
      await fit("hold");
      await at("mismatch").uncheck();
      assert.ok(!(await at("consent").isChecked()));
      await at("cap").fill("0");
      assert.ok(await at("analysis").isHidden());
      assert.ok(await at("trace").isHidden());
      await at("reset").click();
      await report(DEFAULT_CAP, 8);
      await pick("track", 0);
      assert.ok(await at("prev").isDisabled());
      await at("next").click();
      assert.match(await content("current"), /^2 /);
      await pick("track", rows.length - 1);
      assert.ok(await at("next").isDisabled());
      await at("method").locator("summary").click();
      await fit();
      if ([320, 390, 1280].includes(width)) {
        for (const [i, [a, b, q]] of rows.entries()) {
          await pick("track", i);
          assert.ok((await content("amount1")).includes(fmt(2 * a + b) + "원"));
          assert.ok((await content("amount2")).includes(fmt(q + b) + "원"));
        }
        await at("consent").check();
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        assert.equal(await content("candidates"), "");
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px QuotePulse passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
