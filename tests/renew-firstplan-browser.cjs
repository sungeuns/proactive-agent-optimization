"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { spawnSync } = require("node:child_process");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const vm = require("node:vm");
const { gzipSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-firstplan.ko.html");
const code = fs.readFileSync(file, "utf8");
assert.match(
  code,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  code,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|sessionStorage|eval|innerHTML|outerHTML|indexedDB|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const m = { TextEncoder };
vm.runInNewContext(
  code.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  m,
  { timeout: 2000 },
);
new vm.Script(code.match(/<script>([\s\S]*?)<\/script>/)[1]);
const copy = (v) => JSON.parse(JSON.stringify(v));
const t = 1900000000;
const p = copy(m.example(t));
const first = p.steps[0];
const hostile = "</script><img src=x onerror=prompt(1)>";
function sample(i, count) {
  const asof = t - 10;
  const steps = [];
  for (let j = 0; j < count; j++) {
    const from = asof + 30 * j;
    const coupon = (i + j) % 4 ? 1000 + i + j * 10 : 0;
    steps.push({
      from,
      freeFrom: 95000 + 1000 * ((i + j) % 10),
      delivery: 1000 * ((2 * i + j) % 6),
      coupon,
      through: coupon ? from + [-2, 0, 7, 19, 28, 29, 35][(i + j) % 7] : 0,
    });
  }
  return { store: "store_" + i, asof, until: asof + 30 * count, steps };
}
const large = {
  store: "A-b_1".repeat(9) + "ZZZ",
  asof: 1,
  until: 9999999999,
  steps: [
    { from: 1, freeFrom: 0, delivery: 0, coupon: 0, through: 0 },
    {
      from: 9999999998,
      freeFrom: 9999999999,
      delivery: 9999999999,
      coupon: 9999999999,
      through: 9999999999,
    },
  ],
};
const plans = [
  p,
  large,
  ...[1, 2, 3, 4, 7, 8, 16, 24, 32].map((n, i) => sample(i, n)),
];
let roundtrips = 0,
  checks = 0,
  bad = 0;
const passed = [];
for (const plan of plans) {
  const files = copy(m.build(plan));
  passed.push([plan, files]);
  assert.deepEqual(copy(m.readPlan(files["plan.json"])), plan);
  assert.deepEqual(copy(m.readPlan("\ufeff" + files["plan.json"])), plan);
  assert.doesNotMatch(
    files["plan.html"],
    /<(?:script|iframe|object|input|img|form|button|a |svg)|https?:\/\//i,
  );
  assert.equal(
    (files["plan.html"].match(/<p>/g) || []).length,
    plan.steps.length + 1,
  );
  for (const zone of [0, 9]) {
    for (const instant of [
      plan.asof,
      plan.until,
      ...plan.steps.flatMap((r) => [r.from, ...(r.through ? [r.through] : [])]),
    ]) {
      const text = m.local(instant, zone);
      assert.equal(m.epoch(text, zone), instant);
      roundtrips++;
    }
  }
}
function compare(rows) {
  const py = String.raw`import sys, json, base64, gzip, subprocess
from tools import offerwatch_renew_firstplan as model
rows, cases=json.loads(gzip.decompress(base64.b64decode(sys.argv[1])))
for plan,files in rows:
    assert files['agent.html'].encode()==model.render(plan,'html').encode()
    for name in ('plan.html','plan.json','agent.html'):
        kind=name.split('.')[-1]
        b=files[name].encode()
        result=subprocess.run([sys.executable,'-B','-S','tools/offerwatch_renew_firstplan.py','read',kind],input=b,stdout=subprocess.PIPE,check=True,timeout=5)
        assert json.loads(result.stdout)==plan
for index,price,limit,owned,expected in cases:
    plan=rows[index][0]
    now=plan["asof"]
    decisions=model.checks(plan,plan['store'],now,[{"price":price,"limit":limit,"prior":limit+1,"coupon":owned}])
    seen=[now] if decisions["check"] else []
    seen.extend(q["at"] for q in decisions["later"] if q["check"])
    assert seen==expected,(seen,expected)
`;
  const args = gzipSync(
    JSON.stringify([rows, rows === passed ? agreement : []]),
  ).toString("base64");
  assert(args.length < 120000);
  const processResult = spawnSync(
    process.env.FIRSTPLAN_PYTHON || "python3",
    ["-B", "-S", "-c", py, args],
    { cwd: root, encoding: "utf8", timeout: 45000 },
  );
  assert.equal(
    processResult.status,
    0,
    processResult.error?.message || processResult.stderr,
  );
}
for (const plan of plans) {
  for (const at of new Set([
    plan.asof + 1,
    plan.until - 1,
    ...plan.steps.slice(1).map((step) => step.from),
  ])) {
    const original = copy(plan);
    const x = copy(m.issue(plan, at));
    assert.deepEqual(plan, original);
    assert.equal(x.asof, at);
    assert.equal(x.steps[0].from, at);
    assert.deepEqual(
      x.steps.slice(1),
      plan.steps.filter((r) => r.from > at),
    );
    assert.deepEqual(
      copy(m.forecast(x, at, 100000, 100000, true)),
      copy(m.forecast(plan, at, 100000, 100000, true)),
    );
  }
}
const agreement = [];
for (const [i, plan] of plans.entries()) {
  for (const price of [
    0, 1, 3000, 94999, 97000, 99999, 100000, 105000, 9999999999,
  ]) {
    for (const limit of [0, 1, 96000, 100000, 105000, 9999999998]) {
      for (const own of [false, true]) {
        const events = copy(m.forecast(plan, plan.asof, price, limit, own));
        const opportunities = events
          .filter((q, j) => q.ok && (!j || !events[j - 1].ok))
          .map((q) => q.at);
        agreement.push([i, price, limit, own, opportunities]);
        // Check every elapsed second of the small calendars, including scheduled
        // replacements, expiry on the last valid second and overlapping intervals.
        const instants =
          i < 2
            ? [plan.asof, plan.until - 1, ...plan.steps.map((r) => r.from)]
            : Array.from(
                { length: plan.until - plan.asof },
                (_, j) => plan.asof + j,
              );
        for (const at of instants) {
          const row = plan.steps.findLast((s) => s.from <= at);
          let value = price;
          if (own && row.through >= at) value = Math.max(0, price - row.coupon);
          if (value < row.freeFrom) value += row.delivery;
          const state = events.findLast((e) => e.at <= at);
          assert.deepEqual([state.total, state.ok], [value, value <= limit]);
          checks++;
        }
      }
    }
  }
}
compare(passed);
function reject(fn) {
  assert.throws(fn);
  bad++;
}
for (const stamp of [p.asof, p.asof - 1, p.until, p.until + 1])
  reject(() => m.issue(p, stamp));
for (const [key, values] of Object.entries({
  store: ["", hostile, "x".repeat(49), null, 1, "한글", "a.b", "a\n", "a "],
  asof: ["1", null, true, 0, p.asof - 1, 1.1],
  until: [0, 1, p.asof, p.steps[1].from, 1e10, NaN],
  steps: [
    [],
    null,
    Array(33).fill(first),
    [first, first],
    [first, { ...first, from: first.from - 1 }],
  ],
  privatePrice: [100000],
}))
  for (const v of [...values, undefined])
    reject(() => m.build({ ...p, [key]: v }));
for (const key of ["from", "freeFrom", "delivery", "coupon", "through"]) {
  for (const v of [undefined, "1", 1e10, -1, true, null, 1.5])
    reject(() => m.build({ ...p, steps: [{ ...first, [key]: v }] }));
}
for (const row of [
  { ...first, coupon: 0 },
  { ...first, through: 0 },
  { ...first, private: true },
]) {
  reject(() => m.build({ ...p, steps: [row] }));
}
for (const doc of [
  "",
  "[]",
  "{}",
  "\0",
  JSON.stringify(p) + "{}",
  "a".repeat(131073),
  JSON.stringify(p).replace('"store":', '"\\u0073tore":"x","store":'),
  JSON.stringify(p).replace('"delivery":', '"delivery":0,"delivery":'),
  JSON.stringify(p).replace('"store":', '"__proto__":"a","store":'),
  ...["05", "5e3", "5000.0", "1e500", "null", "false", "-0"].map((x) =>
    JSON.stringify(p).replace("5000", x),
  ),
])
  reject(() => m.readPlan(doc));
for (const amount of [
  "1e3",
  "-1",
  "-0",
  "1.0",
  "000",
  "0,001",
  "1,2",
  "12,34",
  "",
  "한글",
  "+1",
  "1 000",
  "1,000,000,000,000",
  "10,000,000,000",
])
  reject(() => m.amount(amount));
for (const raw of [
  "2027-02-29 09:00:00",
  "2028-01-01 25:00:00",
  "2026-00-00 00:00",
  "1970-01-01 09:00:00",
  "00:00:00",
  "2028-02-29 09:00:60",
  "2028-02-29 09:00:00Z",
])
  reject(() => m.epoch(raw, 9));
assert.equal(m.epoch("2028-02-29 09:00", 9), m.epoch("2028-02-29T00:00:00", 0));
assert.equal(m.amount("9,999,999,999"), 9999999999);
reject(() => m.forecast(p, p.until, 100000, 100000, true));
assert.deepEqual(
  copy(m.forecast(p, t, 100000, 100000, true)).map((e) => [e.at, e.total]),
  [
    [t, 102000],
    [t + 600, 100000],
    [t + 1800, 105000],
  ],
);
assert.equal(m.forecast(p, t + 599, 100000, 100000, true)[0].total, 102000);
assert.equal(m.forecast(p, t + 600, 100000, 100000, true)[0].total, 100000);
console.log(
  "FirstPlan verified",
  passed.length * 3,
  "HTML/JSON CLI reads,",
  agreement.length,
  "paired transition sets,",
  checks,
  "amount and budget pairs,",
  roundtrips,
  "UTC/KST round trips and",
  bad,
  "rejections.",
);
if (process.argv[2] !== "--data-only")
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const url = pathToFileURL(file).href;
    const page = await browser.newPage({
      locale: "ko-KR",
      timezoneId: "America/Los_Angeles",
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: true,
      viewport: { width: 1160, height: 920 },
    });
    const fail = [];
    await page.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    page.on("request", (r) => {
      if (r.url() !== url) fail.push(r.url());
    });
    page.on("pageerror", (e) => fail.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") fail.push(msg.text());
    });
    page.on("dialog", async (d) => {
      fail.push(d.message());
      await d.dismiss();
    });
    page.setDefaultTimeout(4500);
    await page.clock.install({ time: t * 1000 });
    await page.clock.setFixedTime(t * 1000);
    await page.goto(url);
    const el = (id) => page.locator("#" + id),
      text = (id) => el(id).textContent(),
      press = (id) => el(id).press("Enter");
    const downloaded = [];
    const saveShot = async (name) => {
      if (process.env.OW_FIRSTPLAN_SHOTS === "1") {
        const out = path.join(root, "artifacts", "ow-firstplan-ui");
        fs.mkdirSync(out, { recursive: true });
        await page.screenshot({
          path: path.join(out, name + ".png"),
          fullPage: true,
        });
      }
    };
    let layouts = 0;
    const widths = [
      320, 340, 360, 375, 390, 391, 400, 430, 450, 468, 469, 510, 560, 561, 600,
      720, 810, 896, 900, 901, 924, 960, 1000, 1001, 1024, 1050, 1051, 1100,
      1199, 1280, 1440,
    ];
    async function layout(stage) {
      for (const width of widths) {
        await page.setViewportSize({ width, height: 870 });
        const result = await page.evaluate(() => {
          const list = [
            ...document.querySelectorAll(
              "input:not([type=checkbox]),select,textarea,button,a,summary",
            ),
          ].filter(
            (v) =>
              v.getClientRects().length &&
              (!v.closest("details:not([open])") || v.matches("summary")),
          );
          const area = (a) => a.getBoundingClientRect();
          const rects = list.map(area);
          const id = (i) => list[i].id || list[i].textContent.trim();
          const errors = [];
          for (let i = 0; i < rects.length; i++) {
            const a = rects[i];
            if (a.left < 0 || a.right > innerWidth + 1 || a.width < 36)
              errors.push("bounds " + id(i));
            if (list[i].matches("button,select,input,summary") && a.height < 44)
              errors.push("tiny " + id(i));
            if (
              list[i].matches("#through,#from,#until,button,a") &&
              list[i].scrollWidth > list[i].clientWidth + 1
            )
              errors.push("clipped " + id(i));
            for (let j = 0; j < i; j++) {
              const b = rects[j];
              if (
                Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.1 &&
                Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.1
              )
                errors.push("overlap " + id(i) + " " + id(j));
            }
          }
          return [document.documentElement.scrollWidth, errors];
        });
        assert.deepEqual(
          result,
          [width, []],
          stage + " " + width + " " + JSON.stringify(result),
        );
        layouts++;
        if ([1160, 390, 1280].includes(width))
          await saveShot(stage + "-" + width);
      }
      await page.setViewportSize({ width: 1140, height: 840 });
    }
    async function files(plan, tag) {
      // Space the three manual downloads to avoid flooding the browser.
      await new Promise((resolve) => setTimeout(resolve, 650));
      assert(await el("json").isEnabled(), tag);
      const out = {};
      for (const kind of ["json", "html", "agent"]) {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          press(kind),
        ]);
        const n = kind === "agent" ? "agent.html" : "plan." + kind;
        assert.equal(file.suggestedFilename(), n);
        out[n] = fs.readFileSync(await file.path(), "utf8");
        await file.delete();
      }
      assert.deepEqual(out, copy(m.build(plan)), tag);
      downloaded.push([plan, out]);
      return out;
    }
    const blocked = async () => {
      assert(await el("agent").isDisabled());
      assert(await el("html").isDisabled());
      assert(await el("json").isDisabled());
      assert(await el("result").isHidden());
      assert.equal(await text("focus"), "");
    };
    const importData = async (value) => {
      if (!(await el("import").evaluate((e) => e.open)))
        await page.locator("#import summary").press("Enter");
      await el("paste").fill(value);
      await blocked();
      await press("replace");
    };
    const at = async (instant) => {
      await page.clock.setFixedTime(instant * 1000);
      await page.evaluate(() =>
        document.dispatchEvent(new Event("visibilitychange")),
      );
    };
    assert.equal(await text("focus"), "100,000원");
    assert.equal(await text("flag"), "다음 확인 시점");
    assert.equal(await text("sum"), "102,000원");
    assert.equal(await text("charge"), "5,000원");
    assert.equal(await el("from").inputValue(), m.local(p.asof, 9));
    assert.match(await text("explanation"), /무료배송/);
    await layout("example");
    const publicOnly = await files(p, "sample");
    await el("price").fill("93,472");
    await el("limit").fill("119,743");
    await el("hasCoupon").uncheck();
    assert.equal(await text("sum"), "98,472원");
    assert.equal(await text("discount"), "0원");
    assert.equal(await text("flag"), "지금 예산 안");
    assert.deepEqual(await files(p, "private inputs excluded"), publicOnly);
    await el("price").fill("bad");
    assert(await el("result").isHidden());
    assert(await el("json").isEnabled());
    await el("price").fill("100000");
    await el("limit").fill("100000");
    await el("hasCoupon").check();
    await page.locator("#totals summary").press("Enter");
    await el("zone").selectOption("0");
    assert.equal(await el("through").inputValue(), m.local(first.through, 0));
    assert.deepEqual(await files(p, "time zone"), publicOnly);
    await el("zone").selectOption("9");
    await el("store").fill(hostile);
    await blocked();
    assert.equal(await page.locator("img").count(), 0);
    await layout("invalid");
    await press("undo");
    assert.equal(await el("store").inputValue(), p.store);
    await el("through").fill("2027-02-29 19:00:00");
    await blocked();
    await press("undo");
    await el("coupon").fill("0");
    await blocked();
    await el("through").fill("");
    assert.equal(await text("sum"), "100,000원");
    await press("restore");
    await press("add");
    assert.equal(await text("stepCount"), "2 / 3 구간");
    await el("from").fill(m.local(t + 900, 9));
    await el("freeFrom").fill("80,000");
    await el("delivery").fill("2,000");
    const plus = copy(p);
    plus.steps.splice(1, 0, {
      ...first,
      from: t + 900,
      freeFrom: 80000,
      delivery: 2000,
    });
    await files(plus, "added");
    await press("remove");
    await files(p, "removed");
    await press("undo");
    await files(plus, "undo");
    await el("picker").selectOption("0");
    await press("remove");
    const trimmed = { ...p, steps: plus.steps.slice(1), asof: t + 900 };
    await files(trimmed, "first removed");
    assert.equal(await text("state"), "시작 전 예측");
    assert(await el("totals").isHidden());
    await layout("future");
    await press("undo");
    await importData(JSON.stringify({ ...p, limit: 5000 }));
    await blocked();
    assert.match(await text("importError"), /필드/);
    await press("clear");
    await files(plus, "paste cancelled");
    await importData(
      JSON.stringify(p).replace('"store":', '"st\\u006fre":"x","store":'),
    );
    await blocked();
    await press("clear");
    await importData(publicOnly["plan.json"]);
    await files(p, "pasted own download");
    await at(t + 599);
    assert.equal(await text("sum"), "102,000원");
    await at(t + 600);
    assert.equal(await text("sum"), "100,000원");
    assert.equal(await text("flag"), "지금 예산 안");
    await layout("boundary");
    await page.locator("#revision summary").press("Enter");
    await press("reissue");
    assert.equal(await el("from").inputValue(), m.local(t + 600, 9));
    await press("reissue");
    assert.match(await text("editStatus"), /기준보다 늦고/);
    await files(copy(m.issue(p, t + 600)), "current issue");
    await press("undo");
    await at(t + 1800);
    assert.equal(await text("sum"), "105,000원");
    assert.equal(await text("flag"), "한도 초과");
    await press("reissue");
    assert.equal(await text("stepCount"), "1 / 1 구간");
    await el("delivery").fill("4900");
    const fixed = copy(m.issue(p, t + 1800));
    fixed.steps[0].delivery = 4900;
    await files(fixed, "updated fee");
    assert.equal(await text("sum"), "104,900원");
    await press("undo");
    await at(p.until);
    await blocked();
    assert.equal(await text("exportState"), "종료됨");
    await layout("expired");
    await at(t);
    await importData(publicOnly["plan.json"]);
    assert.equal(await text("sum"), "102,000원");
    const full = plans.at(-1);
    await importData(JSON.stringify(full));
    assert(await el("add").isDisabled());
    await el("price").fill("9,999,999,999");
    await el("limit").fill("9,999,999,999");
    await press("showAll");
    assert.equal(
      await el("timeline").locator("li").count(),
      m.forecast(full, t, 9999999999, 9999999999, true).length,
    );
    await el("picker").selectOption("31");
    await files(full, "full");
    await layout("all");
    await press("showAll");
    await importData(JSON.stringify(large));
    await el("picker").selectOption("1");
    await layout("range");
    await files(large, "max");
    await el("from").fill(m.local(large.steps[0].from, 9));
    await blocked();
    await press("undo");
    await el("picker").selectOption("0");
    await el("from").fill(m.local(1, 9));
    await press("restore");
    assert.equal(await el("limit").inputValue(), "9,999,999,999");
    await el("price").fill("100,000");
    await el("limit").fill("100,000");
    await el("freeFrom").fill("100,001");
    assert.equal(await text("flag"), "한도 초과");
    await press("undo");
    await importData(JSON.stringify({ ...p, steps: [first] }));
    assert(await el("remove").isDisabled());
    await el("store").fill("other");
    await el("from").fill(m.local(t - 1, 9));
    await el("until").fill(m.local(t + 1, 9));
    await page.clock.setFixedTime((t + 1) * 1000);
    await el("html").evaluate((e) => e.click());
    await blocked();
    assert.equal(await text("downloadStatus"), "");
    assert.deepEqual(fail, []);
    compare(downloaded);
    console.log(
      "FirstPlan validated",
      downloaded.length * 3,
      "browser downloads via Python,",
      layouts,
      "responsive layouts, hidden private fields, pasted plans, calendar boundaries and offline controls.",
    );
  } finally {
    await browser.close();
  }
}
