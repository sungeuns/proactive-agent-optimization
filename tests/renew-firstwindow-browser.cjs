"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-firstwindow.ko.html");
const html = fs.readFileSync(file, "utf8");
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|sessionStorage|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
const m = {};
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  m,
  { timeout: 2000 },
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const copy = (x) => JSON.parse(JSON.stringify(x));
const t = 1900000000,
  ms = t * 1000,
  L = 100000;
const entry = (id, total, fee = 5000, at = t) => [
  id,
  at,
  total - fee,
  fee,
  at + 900,
];
const obj = (rows) => ({ sku: "INBOX-0", currency: "KRW", rows });
const data = (values) => obj(values.map((x, i) => entry(i + 1, x)));
const [long, older, won] = ["long", "older", "won"].map((name) =>
  copy(m.example(name, t)),
);
const giant = obj(
  Array.from({ length: 1024 }, (_, i) =>
    entry(Number.MAX_SAFE_INTEGER - 1023 + i, 1999999998, 999999999),
  ),
);
const inspect = (doc, i = 0, l = L, now = ms) =>
  copy(m.compare(doc, i, l, now));
const miss = inspect(long, 1);
assert.equal(miss.state, "candidate");
assert(!miss.short);
assert.deepEqual(miss.reply.peak, [3, 100300]);
assert.equal(miss.kept.length, 16);
assert(inspect(long, 2).short);
assert.equal(inspect(long, 3).state, "repeat");
assert.equal(inspect(older, 1).state, "repeat");
assert.equal(inspect(older).state, "candidate");
assert.equal(inspect(older, 1).reply.peak[0], 4);
assert.equal(inspect(won).state, "candidate");
assert.equal(inspect(won, 0, L - 1).state, "over");
assert.equal(inspect(won, 0, L + 1).state, "repeat");
assert.equal(inspect(won, 2).state, "same");
assert.deepEqual(inspect(won, 2).reply.peak, []);
assert.deepEqual(inspect(data([L, L + 2, L + 1, L + 2, L])).reply.peak, [
  4,
  L + 2,
]);
assert.equal(
  inspect(obj([entry(1, L), entry(2, L, 4000), entry(3, L)])).state,
  "repeat",
);
for (const [at, state] of [
  [ms - 1, "future"],
  [ms, "candidate"],
  [ms + 899999, "candidate"],
  [ms + 900000, "expired"],
])
  assert.equal(inspect(won, 0, L, at).state, state);
for (const n of [0, 2e9, null, true, 1.2])
  assert.equal(inspect(won, 0, n).state, "invalid");
for (const x of [-1, 0.5, 3]) assert.throws(() => inspect(won, x));
for (const n of [
  "",
  "0",
  "01",
  " 5",
  "0,000",
  "1,0000",
  "1000,000",
  "-7",
  "3.00",
  "5e2",
  "2,000,000,000",
])
  assert.equal(m.amount(n), null);
assert.equal(m.amount("1,999,999,999"), 1999999999);
assert.equal(m.amount("0", 0), 0);
const quote = {
  fee: 5000,
  totalAmount: L,
  stock: true,
  consent: true,
  visible: true,
  replay: false,
  checked: ms,
  ms,
};
const denied = [
  { fee: 4999 },
  { totalAmount: L + 1 },
  { fee: null },
  { totalAmount: null },
  { stock: false },
  { consent: false },
  { replay: true },
  { visible: false },
  { checked: ms - 1 },
  { ms: ms - 1 },
  { ms: ms + 2500 },
  { checked: ms + 899999, ms: ms + 900000 },
];
for (const x of denied) assert.ok(m.issue(inspect(won), { ...quote, ...x }));
for (const delay of [0, 1, 2499])
  assert.equal(m.issue(inspect(won), { ...quote, ms: ms + delay }), "");
assert.ok(m.issue(inspect(older, 1), quote));
for (const doc of [won, long, giant, obj([[1, 1, 1, 0, 2]])])
  assert.deepEqual(copy(m.read("\uFEFF " + JSON.stringify(doc, null, 2))), doc);
const r = entry(1, L),
  s = entry(2, L);
const invalid = [
  "",
  "{}",
  "[]",
  "null",
  " ".repeat(262145),
  "{",
  "true",
  "{" + '"sku":"INBOX-0",' + JSON.stringify(won).slice(1),
  JSON.stringify(won).replace("95000", "95e3"),
  JSON.stringify(won).replace("95000", "95000.0"),
  JSON.stringify(won).replace("95000", "95000.0000000000001"),
  JSON.stringify(won).replace("INBOX", "\\u0049NBOX"),
  ...[
    { ...won, currency: "USD" },
    { ...won, sku: "OTHER" },
    { ...won, limit: 1 },
    { ...won, rows: null },
    ...[
      [],
      [r, r],
      [r, entry(3, L)],
      [r, entry(2, L, 5000, t - 1)],
      [[1, 0, 10, 0, 2]],
      [[0, t, 10, 0, t + 1]],
      [[1, t, 10, 0, t]],
      [[1, t, 10, 0, 1e10]],
      [[1, t, 0, 0, t + 1]],
      [[1, t, 1e9, 0, t + 1]],
      [[1, t, 1, 1e9, t + 1]],
      [[1, t, 1, -1, t + 1]],
      [[1, t, 1, true, t + 1]],
      [[1, t, 1.5, 1, t + 1]],
      [[2 ** 53, t, 1, 0, t + 1]],
      [s.slice(1)],
      [[...s, 5]],
      Array.from({ length: 1025 }, (_, i) => entry(i + 1, L)),
    ].map(obj),
  ].map((x) => JSON.stringify(x)),
];
for (const v of invalid) assert.throws(() => m.read(v));
// Every last-seen revision in every ternary history through seven rows.
let checks = 0;
const outcomes = { newInLimit: 0, eligible: 0, allTime: 0, staleSignals: 0 };
const cases = [];
for (let n = 1; n <= 7; n++) {
  for (let j = 0; j < 3 ** n; j++) {
    const series = Array.from(
      { length: n },
      (_, k) => L + (Math.floor(j / 3 ** k) % 3) - 1,
    );
    const doc = data(series);
    for (let i = 0; i < n; i++) {
      const out = inspect(doc, i),
        expected = series.at(-1) <= L && series.slice(i, -1).some((v) => v > L);
      assert.equal(out.state === "candidate", expected);
      assert.equal(out.short, expected);
      if (i < n - 1 && series.at(-1) <= L) {
        const allTime = series.some((v) => v > L);
        outcomes.newInLimit++;
        if (expected) outcomes.eligible++;
        if (allTime) outcomes.allTime++;
        if (allTime && !expected) outcomes.staleSignals++;
      }
      checks++;
    }
    cases.push([doc, j % n, L]);
  }
}
assert.deepEqual(outcomes, {
  newInLimit: 12030,
  eligible: 8166,
  allTime: 10746,
  staleSignals: 2580,
});
console.log("All-time peak vs post-cursor target", JSON.stringify(outcomes));
for (let n = 1; n <= 40; n++) {
  const seq = [L, L + 1, ...Array.from({ length: n }, (_, i) => L - i - 1), L];
  const doc = data(seq);
  assert.equal(inspect(doc).short, n < 16);
  assert.equal(inspect(doc).state, "candidate");
  cases.push([doc, 0, L]);
}
let seed = 1729;
function random(n) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return seed % n;
}
for (let j = 0; j < 300; j++) {
  const count = random(140) + 1;
  const doc = obj(
    Array.from({ length: count }, (_, i) =>
      entry(i + 20, L + random(23) - 11, random(10000), t - count + i),
    ),
  );
  cases.push([doc, random(count), L + random(10) - 5]);
}
cases.push([giant, 0, 1999999998], [won, 0, L], [older, 1, L], [long, 1, L]);
const ref = spawnSync(
  "python3",
  [
    "-B",
    "-S",
    "-c",
    `
import json, sys
from tools import offerwatch_renew_firstwindow as w
from tools.offerwatch_renew_firstagain_totals import publish
for doc,i,limit in json.load(sys.stdin):
    rows=doc["rows"]
    prev=rows[i]
    rep=w.summarize(doc,prev[0])
    kept=[]
    for r in rows:
        kept=publish(kept,r)
    print(json.dumps([rep,w.eligible(prev,rep,limit),kept[:-1]+[[r[0],r[2]+r[3]]]]))
`,
  ],
  {
    cwd: root,
    input: JSON.stringify(cases),
    encoding: "utf8",
    maxBuffer: 16 << 20,
    timeout: 60000,
  },
);
assert.ifError(ref.error);
assert.equal(ref.status, 0, ref.stderr);
const replies = ref.stdout
  .trim()
  .split("\n")
  .map((x) => JSON.parse(x));
assert.equal(cases.length, replies.length);
cases.forEach(([doc, i, limit], index) => {
  const { reply, state, kept } = inspect(doc, i, limit);
  assert.deepEqual([reply, state === "candidate", kept], replies[index]);
});
console.log(
  "FirstWindow verified",
  checks,
  "ternary cuts,",
  cases.length,
  "Python comparisons,",
  invalid.length,
  "invalid files,",
  denied.length,
  "display refusals.",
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
    const b = await browser.newContext({
      offline: true,
      acceptDownloads: true,
      serviceWorkers: "block",
      locale: "ko-KR",
      timezoneId: "America/Los_Angeles",
      viewport: { width: 1180, height: 900 },
    });
    const errors = [];
    b.on("request", (r) => {
      if (r.url() !== url) errors.push(r.url());
    });
    await b.route("**/*", (r) =>
      r.request().url() === url ? r.continue() : r.abort(),
    );
    const p = await b.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    p.on("dialog", async (d) => {
      errors.push(d.message());
      await d.dismiss();
    });
    p.setDefaultTimeout(4000);
    await p.addInitScript((base) => {
      let now = base;
      const real = Date.now;
      window.realtime = () => {
        Date.now = real;
      };
      Date.now = () => now;
      window.simulate = (time, hidden) => {
        now = time;
        Object.defineProperty(document, "visibilityState", {
          value: hidden ? "hidden" : "visible",
          configurable: true,
        });
        document.dispatchEvent(new Event("visibilitychange"));
      };
    }, ms);
    await p.goto(url);
    assert.deepEqual(errors, []);
    const time = (n, hidden = false) =>
      p.evaluate(([n, h]) => window.simulate(n, h), [n, hidden]);
    const el = (id) => p.locator("#" + id),
      click = (id) => el(id).click(),
      text = (id) => el(id).innerText(),
      fill = (id, v) => el(id).fill(String(v));
    const state = () => el("summary").getAttribute("data-state");
    const waitAck = () =>
      p.waitForFunction(
        () =>
          !document.querySelector("#ack").disabled &&
          !document.querySelector("#card").hidden,
      );
    const shot = async (name) => {
      if (process.env.OW_FIRSTWINDOW_SHOTS !== "1") return;
      const dir = path.join(root, "artifacts/ow-firstwindow-ui");
      fs.mkdirSync(dir, { recursive: true });
      await p.screenshot({
        path: path.join(dir, name + ".png"),
        fullPage: true,
      });
    };
    const upload = async (data, bad = false) => {
      await el("file").setInputFiles({
        name: "confirmed.json",
        mimeType: "application/json",
        buffer: Buffer.from(
          typeof data === "string" ? data : JSON.stringify(data),
        ),
      });
      await p.waitForFunction(
        (bad) =>
          bad
            ? !document.querySelector("#fileError").hidden
            : document
                .querySelector("#source")
                .textContent.includes("내 기록") &&
              !document.querySelector("#save").disabled,
        bad,
      );
    };
    const download = async () => {
      const wait = p.waitForEvent("download");
      await click("save");
      const d = await wait;
      assert.equal(d.suggestedFilename(), "INBOX-0-confirmed.json");
      return JSON.parse(fs.readFileSync(await d.path(), "utf8"));
    };
    const widths = [
      320, 340, 360, 369, 370, 390, 411, 430, 540, 580, 581, 610, 719, 820, 840,
      841, 860, 960, 997, 1024, 1180, 1440,
    ];
    let checked = 0;
    async function layouts() {
      for (const width of widths) {
        await p.setViewportSize({ width, height: 840 });
        await p.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() =>
                requestAnimationFrame(() => resolve()),
              ),
            ),
        );
        const bad = await p.evaluate(() => {
          const overflow = [
            document.documentElement,
            ...document.querySelectorAll(
              "body,header,main,footer,section,h1,h2,h3,label,p,div,button,select,output,table,details,dt,dd,pre",
            ),
          ]
            .filter(
              (n) => n.clientWidth > 0 && n.scrollWidth > n.clientWidth + 1,
            )
            .map((n) => [n.id || n.tagName, n.clientWidth, n.scrollWidth]);
          const bounds = document
            .querySelector("#graph")
            .getBoundingClientRect();
          for (const item of document.querySelectorAll("#graph text")) {
            const r = item.getBoundingClientRect();
            if (r.left < bounds.left - 1 || r.right > bounds.right + 1)
              overflow.push(["graph", item.textContent]);
          }
          return overflow;
        });
        assert.deepEqual(
          bad,
          [],
          "overflow at " + width + " " + JSON.stringify(bad),
        );
        checked++;
      }
    }
    assert.equal(await state(), "candidate");
    assert.equal(await text("shortVerdict"), "근거 누락");
    assert.equal(await text("exactVerdict"), "새 진입 후보");
    assert.equal(await text("request"), "OfferWatch-After: 2");
    assert.equal(await el("bodyRows").locator("tr").count(), 22);
    await shot("desktop");
    await p.setViewportSize({ width: 390, height: 810 });
    await p.waitForFunction(
      () =>
        document.querySelector("#graph rect").getBoundingClientRect().width <
        40,
    );
    await shot("phone");
    assert(await el("quick").isVisible());
    await el("drops").press("Home");
    for (let i = 1; i <= 40; i++) {
      assert.equal(await text("dropCount"), i + "회");
      assert.equal(
        await text("shortVerdict"),
        i < 16 ? "새 진입 후보" : "근거 누락",
      );
      assert.equal(await text("exactVerdict"), "새 진입 후보");
      assert.equal(await text("request"), "OfferWatch-After: 2");
      if (i < 40) await el("drops").press("ArrowRight");
    }
    await click("long");
    await layouts();
    await click("fill");
    await click("stock");
    await click("consent");
    await click("show");
    await waitAck();
    assert.match(await text("cardText"), /^22판/);
    await el("drops").press("ArrowRight");
    assert(await el("card").isHidden());
    assert.equal(await text("request"), "OfferWatch-After: 2");
    await click("fill");
    await click("stock");
    await click("consent");
    await click("show");
    await waitAck();
    assert.match(await text("cardText"), /^23판/);
    await click("long");
    await el("after").press("ArrowRight");
    assert.equal(await text("cursor"), "3판");
    assert.equal(await text("shortVerdict"), "새 진입 후보");
    await el("after").press("ArrowRight");
    assert.equal(await state(), "repeat");
    await el("graph").click({ position: { x: 18, y: 26 } });
    assert.equal(await text("cursor"), "1판");
    await click("older");
    assert.equal(await state(), "repeat");
    await el("after").press("Home");
    assert.equal(await state(), "candidate");
    await click("won");
    await fill("limit", "99,999");
    assert.equal(await state(), "over");
    await fill("limit", "100,000.0");
    assert.equal(await state(), "invalid");
    await fill("limit", L + 1);
    assert.equal(await state(), "repeat");
    await fill("limit", L);
    assert.equal(await state(), "candidate");
    await click("fill");
    await click("show");
    assert.match(await text("note"), /동의/);
    await click("stock");
    await click("consent");
    await fill("fee", "4999");
    await click("show");
    assert.match(await text("note"), /합계/);
    await fill("fee", "5000");
    await fill("total", "99999");
    await click("show");
    assert(await el("card").isHidden());
    await click("fill");
    await click("show");
    await waitAck();
    assert.equal(await text("cursor"), "1판");
    await click("consent");
    assert(await el("card").isHidden());
    await click("consent");
    await p.evaluate((base) => {
      document.getElementById("show").click();
      window.simulate(base + 2500, false);
    }, ms);
    assert(await el("card").isHidden());
    assert.equal(await text("cursor"), "1판");
    await time(ms);
    await click("fill");
    await click("stock");
    await click("consent");
    await click("show");
    await waitAck();
    await time(ms + 1, true);
    assert(await el("card").isHidden());
    await time(ms + 2);
    assert(!(await el("stock").isChecked()));
    assert(!(await el("consent").isChecked()));
    await click("fill");
    await click("stock");
    await click("consent");
    await click("show");
    await waitAck();
    await time(ms + 60000);
    assert.equal(await text("cursor"), "1판");
    await click("ack");
    assert.equal(await state(), "same");
    assert.equal(await text("cursor"), "3판");
    assert(await el("show").isDisabled());
    assert(await el("after").isDisabled());
    assert.deepEqual(await download(), won);
    await upload(won);
    assert(await el("fill").isHidden());
    assert(!(await el("stock").isChecked()));
    await fill("total", L);
    await fill("fee", 5000);
    await click("stock");
    await click("consent");
    await click("show");
    await waitAck();
    await time(ms + 900000);
    assert.equal(await state(), "expired");
    assert(await el("card").isHidden());
    await click("replay");
    assert.equal(await state(), "candidate");
    assert(await el("show").isDisabled());
    await shot("replay");
    await click("replay");
    await time(ms - 1);
    assert.equal(await state(), "future");
    await time(ms);
    assert.equal(await state(), "candidate");
    await click("responseBox");
    await click("rowsBox");
    assert.deepEqual(JSON.parse(await text("reply")), inspect(won).reply);
    await upload(giant);
    await fill("limit", "1,999,999,998");
    assert.equal(await state(), "repeat");
    assert.equal(await el("bodyRows").locator("tr").count(), 1024);
    assert.deepEqual(await download(), giant);
    await layouts();
    await upload("{}".padEnd(262145), true);
    assert(await el("save").isDisabled());
    assert(await el("show").isDisabled());
    await upload(won);
    assert(await el("fileError").isHidden());
    await upload("{", true);
    assert(await el("show").isDisabled());
    await click("reset");
    assert.equal(await text("cursor"), "2판");
    assert.equal(await state(), "candidate");
    assert.deepEqual(await download(), long);
    // Reject obscured cards before accepting a local receipt.
    await p.setViewportSize({ width: 390, height: 810 });
    await click("fill");
    await click("stock");
    await click("consent");
    await p.evaluate(() => {
      const overlay = document.createElement("div");
      overlay.style.cssText =
        "position:fixed;inset:0;z-index:99;background:white";
      overlay.id = "cover";
      document.body.append(overlay);
      document.getElementById("show").click();
    });
    await p.waitForFunction(() =>
      document.querySelector("#note").textContent.includes("온전히"),
    );
    await p.evaluate(() => document.querySelector("#cover").remove());
    assert(await el("card").isHidden());
    assert.equal(await text("cursor"), "2판");
    // Fresh short-lived merchant data with the real browser clock and a 390 px viewport.
    const clock = await p.evaluate(() => {
      window.realtime();
      return Math.floor(Date.now() / 1000);
    });
    const end = clock + 5;
    const active = copy(m.example("long", clock));
    active.rows.forEach((row) => (row[4] = end));
    await upload(active);
    await el("after").press("ArrowRight");
    await fill("total", m.total(active.rows.at(-1)));
    await fill("fee", 5000);
    await click("stock");
    await click("consent");
    await p.evaluate(() => {
      const card = document.querySelector("#card");
      new MutationObserver(() => {
        if (card.hidden) window.observedEnd = Date.now();
      }).observe(card, { attributes: true, attributeFilter: ["hidden"] });
    });
    await click("show");
    await waitAck();
    const elapsed = await p.evaluate(() => ({
      displayed: pending.shown - pending.checked,
      lead: pending.row[4] * 1000 - pending.shown,
      visible: readable(),
    }));
    assert(
      elapsed.displayed >= 0 &&
        elapsed.displayed < 2500 &&
        elapsed.lead > 0 &&
        elapsed.visible,
    );
    await p.waitForFunction(() => window.observedEnd !== undefined, undefined, {
      timeout: 7000,
    });
    const delay = (await p.evaluate(() => window.observedEnd)) - end * 1000;
    assert(delay >= 0);
    assert.equal(await text("cursor"), "2판");
    assert(await el("card").isHidden());
    console.log(
      "Chromium",
      browser.version(),
      "real clock ms",
      JSON.stringify({ ...elapsed, delay }),
    );
    assert.deepEqual(errors, []);
    console.log(
      "FirstWindow Chromium passed",
      checked,
      "layouts, 40 live cutoff checks, local upload/download, replay, visibility, consent, quote, expiry, receipt and zero external requests.",
    );
  } finally {
    await browser.close();
  }
}
