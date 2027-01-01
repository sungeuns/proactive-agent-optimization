"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-firstcover.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const model = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  model,
  { timeout: 2000 },
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const flags = [
  "none",
  "session",
  "area",
  "items",
  "quantity",
  "stock",
  "duplicate",
  "cancel",
];
const policies = ["none", "ship", "target", "coupon"];
const plain = (r) => JSON.parse(JSON.stringify(r));
function* vectors() {
  for (const a of [59999, 60000, 60001])
    for (const b of [49999, 50000, 50001])
      for (const threshold of [109999, 110000, 110001])
        for (const delivery of [0, 4999, 5000, 5001])
          for (const ms of [0, 9999, 10000, 10001])
            for (const flag of flags) {
              const { raw, help, final } = model.evaluate(
                a,
                b,
                threshold,
                delivery,
                ms,
                flag,
              );
              yield [a, b, threshold, delivery, ms, flag, raw, help, final];
            }
}
if (process.argv.includes("--cases")) {
  for (const row of vectors()) console.log(JSON.stringify(row));
  return;
}
const all = [...vectors()];
assert.equal(all.length, 3456);
assert.equal(
  new Set(all.map((v) => JSON.stringify(v.slice(0, 6)))).size,
  all.length,
);
const board = plain(model.scenarios());
assert.deepEqual(board, {
  threshold: [60000, 50000, 110001, 5000],
  drop: [59999, 50000, 110000, 5000],
  same: [60000, 50000, 110000, 5000],
  lower: [55000, 50000, 110000, 5000],
  up: [60001, 50000, 110000, 5000],
  costly: [60000, 50000, 110001, 5001],
});
const tally = {
  vectors: all.length,
  rejected: 0,
  decisions: 0,
  hold: 0,
  over: 0,
  within: 0,
  cohorts: 0,
};
function reject(fn) {
  assert.throws(fn, /지원 범위|건수를 확인/);
  tally.rejected++;
}
for (let i = 0; i < 5; i++) {
  const base = [...board.threshold, 3000, "none"];
  for (const bad of [
    null,
    false,
    true,
    -1,
    "0",
    0.3,
    NaN,
    Infinity,
    undefined,
    {},
    [],
    i === 4 ? 12001 : 1000000001,
  ]) {
    const raw = base.slice();
    raw[i] = bad;
    reject(() => model.evaluate(...raw));
  }
  if (i < 3) {
    const raw = base.slice();
    raw[i] = 0;
    reject(() => model.evaluate(...raw));
  }
}
for (const b of ["", "all", "NONE", null, undefined, ["none"], 1, {}, false]) {
  reject(() => model.evaluate(...board.threshold, 0, b));
  if (b !== undefined)
    reject(() => model.evaluate(...board.threshold, 0, "none", b));
}
for (const v of [
  undefined,
  null,
  [],
  {},
  { length: 4 },
  [0, 1, 2],
  [0, 1, 2, 3, 4],
  Array(4),
])
  reject(() => model.summary(v));
for (let j = 0; j < 4; j++)
  for (const v of [-1, true, "0", null, 1.5, undefined, NaN, 10001, Infinity]) {
    const rows = [1, 1, 1, 1];
    rows[j] = v;
    reject(() => model.summary(rows));
  }
for (const a of [5000, 54999, 55000, 55001, 59999, 60000, 60001])
  for (const b of [5000, 44999, 45000, 45001, 49999, 50000, 50001])
    for (const threshold of [1, 109999, 110000, 110001, 1000000000])
      for (const delivery of [0, 1, 4999, 5000, 5001])
        for (const ms of [0, 1, 3000, 9000, 9999, 10000, 10001, 12000])
          for (const fault of flags)
            for (const policy of policies) {
              const gross = a + b,
                charged = gross < threshold ? delivery : 0,
                pre = gross + charged;
              const refusal = fault !== "none" || ms >= 10000;
              const tooMuch = a > 60000 || b > 50000 || charged > 5000;
              let after = pre;
              const held = refusal || (policy !== "none" && tooMuch);
              if (!held) {
                if (policy === "coupon") after = Math.max(0, pre - 5000);
                if (policy === "ship" || (policy === "target" && pre > 110000))
                  after = gross;
              }
              const state = held ? "hold" : after <= 110000 ? "within" : "over";
              const r = model.evaluate(
                a,
                b,
                threshold,
                delivery,
                ms,
                fault,
                policy,
              );
              assert.equal(r.subtotal, gross);
              assert.equal(r.raw, pre);
              assert.equal(r.charge, charged);
              assert.equal(r.final, after);
              assert.equal(r.help, pre - after);
              assert.equal(r.state, state);
              if (fault !== "none") assert.equal(r.reason, fault);
              else if (ms >= 10000) assert.equal(r.reason, "expired");
              else if (a > 60000 || b > 50000)
                assert.equal(r.reason, "increase");
              else assert.equal(r.reason, charged > 5000 ? "excess" : "ok");
              tally.decisions++;
              tally[state]++;
            }
const volumes = [0, 1, 2, 5, 90, 100, 10000];
for (const same of volumes)
  for (const rise of volumes)
    for (const drop of volumes)
      for (const lower of volumes) {
        const n = same + rise + drop + lower;
        const got = plain(model.summary([same, rise, drop, lower]));
        assert.deepEqual(got, {
          n,
          none: { eligible: same + lower, burden: 0 },
          ship: { eligible: n, burden: (n - same) * 5000 },
          target: { eligible: n, burden: (rise + drop) * 5000 },
          coupon: { eligible: n, burden: n * 5000 },
        });
        const matchingCredit = [same, rise, drop, lower].reduce(
          (amount, count, index) => {
            const sample = board[["same", "threshold", "drop", "lower"][index]];
            const fee = sample[0] + sample[1] < sample[2] ? sample[3] : 0;
            return amount + (fee ? 5000 * count : 0);
          },
          0,
        );
        assert.equal(got.ship.burden, matchingCredit);
        tally.cohorts++;
      }
assert.equal(tally.decisions, 313600);
assert.equal(tally.cohorts, 2401);
console.log("FirstCover", JSON.stringify(tally));
if (!process.argv.includes("--data-only"))
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
      timezoneId: "Asia/Seoul",
    });
    const url = pathToFileURL(file).href;
    const errors = [];
    context.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await context.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    const p = await context.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    p.on("dialog", (d) => {
      errors.push(d.message());
      void d.dismiss();
    });
    p.setDefaultTimeout(4000);
    await p.goto(url);
    const txt = (id) => p.textContent("#" + id);
    const ticket = async (state, reason) => {
      assert.equal(await p.getAttribute("#ticket", "data-state"), state);
      assert.equal(await p.getAttribute("#ticket", "data-reason"), reason);
      assert((await txt("repeat")).includes(await txt("sum")));
      assert((await txt("repeat")).includes(await txt("message")));
    };
    const select = (name, value) =>
      p.locator('input[name="' + name + '"][value="' + value + '"]').check();
    const scene = (s) => select("scenario", s);
    const policy = (s) => select("policy", s);
    const active = () => p.evaluate(() => document.activeElement.id);
    let layouts = 0;
    async function layout() {
      const s = await p.evaluate(() => {
        const visible = (selector) =>
          [...document.querySelectorAll(selector)].filter(
            (n) => n.getBoundingClientRect().width > 0,
          );
        const text = (n) => [
          n.id,
          n.tagName,
          n.className,
          n.textContent.trim().slice(0, 24),
          n.scrollWidth,
          n.clientWidth,
        ];
        return {
          width: innerWidth,
          overflow: document.documentElement.scrollWidth - innerWidth,
          clipped: visible(
            "button,select,label,dd,dt,.panel,h1,h2,h3,summary,p,li,.cost-head > *,#badge,#sum,#finding",
          )
            .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 2)
            .map(text),
          tiny: visible("input,select,button,summary")
            .filter((n) => n.offsetHeight < 44)
            .map((n) => [text(n), n.offsetHeight]),
          unnamed: visible("input,select")
            .filter((n) => !n.labels?.length)
            .map(text),
        };
      });
      assert.deepEqual(
        s,
        { width: s.width, overflow: 0, clipped: [], tiny: [], unnamed: [] },
        JSON.stringify(s),
      );
      layouts++;
    }
    async function sweep() {
      for (const width of [
        320, 349, 360, 375, 380, 381, 390, 412, 480, 576, 620, 621, 740, 850,
        851, 920, 1024, 1280, 1440,
      ]) {
        await p.setViewportSize({ width, height: 830 });
        await layout();
      }
    }
    await ticket("within", "ok");
    assert.equal(await txt("subtotal"), "110,000원");
    assert.equal(await txt("freight"), "5,000원");
    assert.equal(await txt("sum"), "110,000원");
    assert.equal(await txt("paid"), "−5,000원");
    assert.equal(await txt("raw"), "115,000원");
    assert.equal(await txt("timeLabel"), "3초");
    assert.equal(await txt("left"), "7초 남음");
    assert.match(await txt("finding"), /4건 중 배송비 면제로 2건/);
    assert.equal(await p.getByRole("table").count(), 1);
    assert.equal(await p.getByRole("columnheader").count(), 3);
    assert.equal(await p.getByRole("rowheader").count(), 4);
    assert.equal(await p.getByRole("cell").count(), 8);
    await sweep();
    await p.keyboard.press("Tab");
    assert.equal(await active(), "reset");
    await p.keyboard.press("Tab");
    assert.equal(await active(), "threshold");
    await p.keyboard.press("ArrowRight");
    assert.equal(await txt("sum"), "109,999원");
    assert.equal(await txt("raw"), "114,999원");
    await p.keyboard.press("Tab");
    assert.equal(await p.evaluate(() => document.activeElement.value), "ship");
    await p.keyboard.press("ArrowLeft");
    await ticket("over", "ok");
    assert.equal(await txt("sum"), "114,999원");
    assert.equal(await txt("paid"), "0원");
    assert.match(await txt("message"), /4,999원/);
    await p.keyboard.press("Tab");
    assert.equal(await active(), "elapsed");
    await p.keyboard.press("Home");
    assert.equal(await txt("left"), "10초 남음");
    await p.keyboard.press("End");
    await ticket("hold", "expired");
    await p.click('[data-time="9999"]');
    await ticket("over", "ok");
    assert.equal(await txt("left"), "0.001초 남음");
    await p.locator("#elapsed").focus();
    await p.keyboard.press("ArrowRight");
    assert.equal(await txt("timeLabel"), "10초");
    await ticket("hold", "expired");
    await p.click('[data-time="3000"]');
    await scene("lower");
    await ticket("within", "ok");
    assert.equal(await txt("sum"), "110,000원");
    assert.equal(await txt("freight"), "5,000원");
    await policy("ship");
    assert.equal(await txt("sum"), "105,000원");
    await scene("same");
    assert.equal(await txt("paid"), "0원");
    await policy("coupon");
    assert.equal(await txt("paid"), "−5,000원");
    assert.equal(await txt("sum"), "105,000원");
    await sweep();
    await scene("up");
    await ticket("hold", "increase");
    await scene("costly");
    await ticket("hold", "excess");
    assert.equal(await txt("paid"), "—");
    assert.equal(await txt("raw"), "115,001원");
    await policy("none");
    await ticket("over", "excess");
    assert.equal(await txt("sum"), "115,001원");
    await policy("ship");
    await p.click('[data-time="10000"]');
    await ticket("hold", "expired");
    assert.equal(await txt("sum"), "확인 보류");
    await sweep();
    await p.click("#reset");
    for (const fault of flags.slice(1)) {
      await p.selectOption("#fault", fault);
      await ticket("hold", fault);
      assert.equal(await txt("raw"), "—");
      assert.equal(await txt("paid"), "—");
      if (fault === "duplicate")
        assert.match(await txt("message"), /기존 혜택/);
    }
    await scene("same");
    await policy("coupon");
    await ticket("hold", "cancel");
    await p.click("summary");
    assert.equal(await p.locator("details").getAttribute("open"), "");
    await p.click("#small");
    await ticket("hold", "cancel");
    const cost = (policy) =>
      p.locator("#row-" + policy + " .cost-head span").allTextContents();
    assert.deepEqual(await cost("none"), ["지원 없음", "90건", "0원"]);
    assert.deepEqual(await cost("ship"), ["배송비 면제", "100건", "50,000원"]);
    assert.deepEqual(await cost("coupon"), ["정액 쿠폰", "100건", "500,000원"]);
    await sweep();
    for (const invalid of ["-1", "10001", "1.25", "1e3", ""]) {
      await p.fill("#count0", invalid);
      assert.equal(await p.getAttribute("#count0", "aria-invalid"), "true");
      assert.equal(await txt("costList"), "");
      assert.equal(await txt("finding"), "");
      assert.match(await txt("error"), /정수/);
    }
    for (let i = 0; i < 4; i++) await p.fill("#count" + i, "0");
    assert.match(await txt("finding"), /비교할 건수가 없습니다/);
    for (let i = 0; i < 4; i++) await p.fill("#count" + i, "10000");
    assert.deepEqual(await cost("target"), [
      "예산 초과 때만",
      "40,000건",
      "100,000,000원",
    ]);
    assert.deepEqual(await cost("coupon"), [
      "정액 쿠폰",
      "40,000건",
      "200,000,000원",
    ]);
    await sweep();
    await p.click("#reset");
    await ticket("within", "ok");
    assert.equal(await p.inputValue("#count0"), "1");
    await p.setViewportSize({ width: 390, height: 780 });
    await p.emulateMedia({ forcedColors: "active" });
    await layout();
    await p.emulateMedia({ forcedColors: "none" });
    await p.addStyleTag({ content: "html {font-size: 20px;}" });
    await layout();
    await p.reload();
    await ticket("within", "ok");
    assert.deepEqual(errors, []);
    console.log(
      "Chromium " +
        browser.version() +
        ", " +
        layouts +
        " offline layouts, keyboard, 1 ms boundary, cart identity, changed item, amount, stock, price increase, withdrawal, duplicate, coupon, merchant volume, reset and no external requests.",
    );
  } finally {
    await browser.close();
  }
}
