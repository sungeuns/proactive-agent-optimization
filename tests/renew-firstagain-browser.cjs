"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const { spawnSync } = require("node:child_process");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-firstagain.ko.html");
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
const copy = (o) => JSON.parse(JSON.stringify(o));
const t = 1900000000,
  limit = 100000;
const obj = (rows) => ({ sku: "INBOX-0", currency: "KRW", rows });
const sample = copy(
  m.plan(
    [
      [95000, 5000],
      [95000, 5001],
      [95000, 5000],
    ],
    t,
    true,
  ),
);
assert.deepEqual(copy(m.read("\uFEFF" + JSON.stringify(sample))), sample);
const d = m.analyze(sample, 1, limit, limit, t);
assert.equal(d.state, "candidate");
assert.equal(d.current, false);
assert.equal(d.priceOnly, false);
assert.equal(d.separate, true);
for (const [at, status] of [
  [t - 1, "future"],
  [t, "candidate"],
  [t + 899, "candidate"],
  [t + 900, "expired"],
])
  assert.equal(m.analyze(sample, 1, limit, limit, at).state, status);
assert.equal(m.analyze(sample, 4, limit, limit, t).state, "older");
assert.equal(m.analyze(sample, 3, limit, limit, t).state, "same");
assert.throws(() => m.analyze(sample, 1, limit - 1, limit, t));
const opposite = m.analyze(
  m.plan(
    [
      [96000, 4000],
      [95000, 5000],
      [96000, 4000],
    ],
    t,
    true,
  ),
  1,
  limit,
  limit,
  t,
);
assert.equal(opposite.peak, 101000);
assert.equal(opposite.actual, 100000);
assert.equal(opposite.state, "repeat");
assert.equal(opposite.separate, true);
const noHistory = obj([sample.rows[2]]);
assert.equal(m.analyze(noHistory, 1, limit, limit, t).state, "gap");
assert.equal(m.analyze(noHistory, 1, limit + 1, limit, t).state, "candidate");
assert.equal(m.analyze(noHistory, 2, limit, limit, t).state, "repeat");
const q = {
  at: t * 1000,
  total: 100000,
  fee: 5000,
  visible: true,
  stock: true,
  consent: true,
  shown: false,
};
const expected = [
  [{}, "ok"],
  [{ fee: 5001 }, "different"],
  [{ fee: -5000 }, "different"],
  [{ total: 100001 }, "different"],
  [{ total: 99999 }, "different"],
  [{ total: null }, "empty"],
  [{ fee: null }, "empty"],
  [{ consent: false }, "consent"],
  [{ stock: false }, "stock"],
  [{ shown: true }, "shown"],
  [{ visible: false }, "hidden"],
  [{ at: t * 1000 + 1 }, "stale"],
];
for (const [v, state] of expected)
  assert.equal(m.check(d, { ...q, ...v }, t * 1000), state);
assert.equal(m.check(d, q, t * 1000 + 29999), "ok");
assert.equal(m.check(d, q, t * 1000 + 30000), "stale");
assert.equal(
  m.check(d, { ...q, at: (t + 899) * 1000 }, (t + 900) * 1000),
  "stale",
);
for (const raw of [
  " 01",
  "9,00",
  "00,000",
  "--1",
  "1e6",
  "0.1",
  "1_000",
  "-1",
  "0",
  "1,999,999,999",
  "₩200",
])
  assert.throws(() => m.num(raw, "amount"));
assert.equal(m.num("0", "amount", 1e9 - 1, 0), 0);
assert.equal(m.num("1,999,999,998", "amount"), 1999999998);
const line = sample.rows[0];
const bad = [
  null,
  {},
  [],
  { ...sample, customer: "omit" },
  { ...sample, sku: "INBOX-1" },
  { ...sample, currency: "USD" },
  { extensions: { "offerwatch-firstagain": sample } },
  obj([]),
  obj([line, line]),
  obj([line, sample.rows[2]]),
  obj([
    [1, t, 1, 0, t + 1],
    [2, t - 1, 1, 0, t + 1],
  ]),
  obj(Array.from({ length: 9 }, (_, i) => [i + 1, ...line.slice(1)])),
  obj([line.slice(0, 4)]),
  obj([line.concat(0)]),
];
for (const [i, v] of [
  [0, 0],
  [0, 2 ** 53],
  [1, 0],
  [1, 1e10],
  [2, 0],
  [2, 1e9],
  [3, -1],
  [3, 1e9],
  [4, line[1]],
  [4, 1e10],
  [2, true],
  [3, "1"],
  [2, 3.5],
  [4, null],
]) {
  const r = line.slice();
  r[i] = v;
  bad.push(obj([r]));
}
const str = JSON.stringify(sample);
const refused = [
  ...bad.map((b) => JSON.stringify(b)),
  str.replace("{", '{"sku":"INBOX-0",'),
  str.replace("95000", "9.5e4"),
  str.replace("95000", "95000.0"),
  " ".repeat(4097),
  "<html>",
  "not json",
];
for (const s of refused) assert.throws(() => m.read(s));
const cases = [];
for (let n = 1; n <= 8; n++) {
  for (let bits = 0; bits < 2 ** n; bits++) {
    const rows = Array.from({ length: n }, (_, i) => [
      i + 1,
      t,
      95000,
      5000 + ((bits >> i) & 1),
      t + 200,
    ]);
    for (const [first, previous] of [
      [1, 1],
      [2, 1],
      [4, 1],
      [1, n],
      [1, Math.ceil(n / 2)],
    ]) {
      if (first > n) continue;
      const old = rows[previous - 1],
        doc = obj(rows.slice(first - 1));
      const decision = m.analyze(doc, old[0], m.total(old), limit, t);
      const expected =
        previous === n
          ? "same"
          : (bits >> (n - 1)) & 1
            ? "over"
            : (bits >> (previous - 1)) & 1 ||
                rows
                  .slice(Math.max(first - 1, previous))
                  .some((r) => r[3] === 5001)
              ? "candidate"
              : first > previous + 1
                ? "gap"
                : "repeat";
      assert.equal(decision.state, expected);
      cases.push([old, doc.rows, decision.state]);
    }
  }
}
const py = spawnSync(
  "python3",
  [
    "-B",
    "-S",
    "-c",
    `
import json,sys,gzip,base64
from tools import offerwatch_renew_firstagain as api
watch,_,cart=api.sample()
sample=cart["extensions"][api.EXT]
rows=json.loads(gzip.decompress(base64.b64decode(sys.argv[1])))
names={"seen":"same","above":"over","continuous":"repeat"}
for prev,series,expected in rows:
 _,at,p,f,_=series[-1]
 inp=cart|{"price":p,"fee":f,"total":p+f,"extensions":{api.EXT:sample|{"rows":series}},"checked_ms":1000*at}
 outcome=api.evaluate(watch,prev,inp,1000*at)["action"]
 assert names.get(outcome,outcome)==expected
print(json.dumps(sample))
`,
    require("node:zlib").gzipSync(JSON.stringify(cases)).toString("base64"),
  ],
  { cwd: root, encoding: "utf8", timeout: 5000 },
);
assert.equal(py.status, 0, py.stderr);
const kit = m.read(py.stdout);
assert.equal(m.analyze(kit, 1, 100000, limit, t + 3).state, "candidate");
console.log(
  "FirstAgain verified",
  cases.length,
  "price and shipping histories against Python,",
  refused.length,
  "invalid files,",
  expected.length,
  "display cases and time boundaries.",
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
    const local = pathToFileURL(file).href;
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
      if (r.url() !== local) errors.push(r.url());
    });
    await b.route("**/*", (r) =>
      r.request().url() === local ? r.continue() : r.abort(),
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
    p.setDefaultTimeout(3000);
    await p.addInitScript((base) => {
      let now = base * 1000;
      const wall = Date.now;
      window.realClock = () => {
        Date.now = wall;
      };
      Date.now = () => now;
      window.simulate = (ms, hidden) => {
        now = ms;
        Object.defineProperty(document, "visibilityState", {
          value: hidden ? "hidden" : "visible",
          configurable: true,
        });
        document.dispatchEvent(new Event("visibilitychange"));
      };
    }, t);
    const time = (ms, hidden = false) =>
      p.evaluate(([ms, h]) => window.simulate(ms, h), [ms, hidden]);
    const el = (id) => p.locator("#" + id),
      click = (id) => el(id).click(),
      text = (id) => el(id).innerText(),
      fill = (id, v) => el(id).fill(String(v)),
      verdict = () => el("result").getAttribute("data-verdict");
    const shot = async (name) => {
      if (process.env.OW_FIRSTAGAIN_SHOTS !== "1") return;
      const dir = path.join(root, "artifacts/ow-firstagain-ui");
      fs.mkdirSync(dir, { recursive: true });
      await p.screenshot({
        path: path.join(dir, name + ".png"),
        fullPage: true,
      });
    };
    const widths = [
      320, 340, 360, 369, 370, 390, 411, 430, 540, 610, 611, 660, 719, 820, 840,
      841, 960, 996, 997, 1024, 1180, 1440,
    ];
    let count = 0;
    async function layouts() {
      for (const width of widths) {
        await p.setViewportSize({ width, height: 840 });
        const bad = await p.evaluate(() =>
          [
            document.documentElement,
            ...document.querySelectorAll(
              "body,header,main,footer,section,h1,h2,h3,label,p,div,button,select,output,table,details,dt,dd",
            ),
          ]
            .filter(
              (n) => n.clientWidth > 0 && n.scrollWidth > n.clientWidth + 1,
            )
            .map((n) => [n.id || n.tagName, n.clientWidth, n.scrollWidth]),
        );
        assert.deepEqual(
          bad,
          [],
          "overflow at " + width + " " + JSON.stringify(bad),
        );
        count++;
      }
    }
    async function download() {
      const wait = p.waitForEvent("download");
      await click("download");
      const d = await wait;
      assert.equal(d.suggestedFilename(), "snippet.json");
      return JSON.parse(fs.readFileSync(await d.path(), "utf8"));
    }
    const upload = async (doc) => {
      await el("file").setInputFiles({
        name: "snippet.json",
        mimeType: "application/json",
        buffer: Buffer.from(
          typeof doc === "string" ? doc : JSON.stringify(doc),
        ),
      });
      await p.waitForFunction(
        () =>
          !document.querySelector("#alert").hidden ||
          !document.querySelector("#imported").hidden,
      );
    };
    const setPrior = async () => {
      await fill("seen", 1);
      await fill("old", 100000);
    };
    const hidden = async () => {
      assert.equal(await el("card").isVisible(), false);
      assert.equal(await el("show").isDisabled(), true);
    };
    await p.goto(local);
    assert.equal(await verdict(), "candidate");
    await hidden();
    await shot("desktop");
    await layouts();
    await p.setViewportSize({ width: 390, height: 820 });
    await shot("phone");
    const record = await download();
    assert.deepEqual(record, sample);
    await click("fill");
    await el("stock").check();
    await hidden();
    await el("consent").check();
    assert.equal(await el("show").isEnabled(), true);
    await fill("cart", 100001);
    assert.equal(await el("stock").isChecked(), false);
    await hidden();
    await fill("cart", 100000);
    await fill("cartFee", 4999);
    await el("stock").check();
    await hidden();
    await click("fill");
    await el("stock").check();
    await click("show");
    assert.equal(await el("card").isVisible(), true);
    assert.match(await text("message"), /100,000원/);
    await shot("card");
    await el("consent").uncheck();
    await hidden();
    await el("consent").check();
    await hidden();
    await click("reset");
    await el("connect").selectOption("live");
    assert.equal(await text("current"), "새 진입");
    await el("connect").selectOption("gap");
    assert.equal(await verdict(), "gap");
    assert.deepEqual(await download(), noHistory);
    await click("unchanged");
    assert.equal(await verdict(), "repeat");
    await hidden();
    await click("crossed");
    assert.equal(await verdict(), "repeat");
    assert.match(await text("mistake"), /101,000원/);
    await layouts();
    await fill("price2", 96001);
    assert.equal(await verdict(), "candidate");
    await fill("fee2", "5,00");
    assert.equal(await verdict(), "invalid");
    assert.equal(await el("download").isDisabled(), true);
    await click("shipping");
    await fill("limit", 99999);
    assert.equal(await verdict(), "over");
    await click("reset");
    await click("fill");
    await el("stock").check();
    await el("consent").check();
    await time(t * 1000 + 29999);
    assert.equal(await el("show").isEnabled(), true);
    await time(t * 1000 + 30000);
    await hidden();
    assert.equal(await el("cart").inputValue(), "");
    await time(t * 1000);
    await click("fill");
    await el("stock").check();
    await time(t * 1000, true);
    await time(t * 1000, false);
    await hidden();
    assert.equal(await el("cartFee").inputValue(), "");
    await upload(kit);
    await setPrior();
    assert.equal(await verdict(), "future");
    await el("replay").check();
    assert.equal(await verdict(), "candidate");
    assert.equal(await el("show").isVisible(), false);
    await p.setViewportSize({ width: 390, height: 820 });
    await shot("replay");
    await el("replay").uncheck();
    assert.equal(await verdict(), "future");
    await time((t + 3) * 1000);
    assert.equal(await verdict(), "candidate");
    await layouts();
    await fill("old", 99999);
    assert.equal(await verdict(), "invalid");
    await fill("old", 100000);
    await time((t + 119) * 1000);
    await fill("cartFee", 5000);
    await fill("cart", 100000);
    await el("stock").check();
    await el("consent").check();
    await click("show");
    assert.equal(await el("card").isVisible(), true);
    await time((t + 120) * 1000);
    assert.equal(await verdict(), "expired");
    await hidden();
    await time((t + 119) * 1000);
    await upload(kit);
    await setPrior();
    await fill("cartFee", 5000);
    await fill("cart", 100000);
    await el("stock").check();
    await el("consent").check();
    await hidden();
    const altered = copy(kit);
    altered.rows[2][4] += 10;
    await upload(altered);
    assert.equal(await verdict(), "invalid");
    await hidden();
    const continued = copy(kit);
    continued.rows.push([4, t + 100, 95000, 5000, t + 200]);
    await upload(continued);
    assert.equal(await el("seen").inputValue(), "3");
    assert.equal(await verdict(), "repeat");
    await hidden();
    await setPrior();
    assert.equal(await verdict(), "invalid");
    const next = copy(continued);
    next.rows.push(
      [5, t + 101, 95000, 5001, t + 201],
      [6, t + 102, 95000, 5000, t + 202],
    );
    await upload(next);
    assert.equal(await verdict(), "candidate");
    await hidden();
    await click("reset");
    for (const b of [
      JSON.stringify({ extensions: { "offerwatch-firstagain": sample } }),
      str.replace("{", '{"sku":"INBOX-0",'),
      " ".repeat(4097),
    ]) {
      await upload(b);
      assert.equal(await el("alert").isVisible(), true);
      await hidden();
      assert.equal(await el("stock").isChecked(), false);
      assert.equal(await el("consent").isChecked(), false);
    }
    const extremes = obj(
      Array.from({ length: 8 }, (_, i) => [
        9007199254740980 + i,
        t,
        999999999,
        999999999,
        t + 500,
      ]),
    );
    await upload(extremes);
    await fill("seen", 1);
    await fill("old", 1);
    assert.equal(await verdict(), "over");
    await p.locator("details summary").click();
    await layouts();
    await click("reset");
    assert.equal(await verdict(), "candidate");
    await p.evaluate(() => window.realClock());
    await p.setViewportSize({ width: 390, height: 844 });
    const wall = await p.evaluate(() => Math.floor(Date.now() / 1000));
    const actual = copy(
      m.plan(
        [
          [95000, 5000],
          [95000, 5001],
          [95000, 5000],
        ],
        wall,
        true,
      ),
    );
    for (const row of actual.rows) row[4] = wall + 4;
    await upload(actual);
    await setPrior();
    await fill("cartFee", 5000);
    await fill("cart", 100000);
    await el("stock").check();
    await el("consent").check();
    await click("show");
    const visible = await p.evaluate(async () => {
      await new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(done)),
      );
      const card = document.getElementById("card"),
        rect = card.getBoundingClientRect();
      window.firstHide = new Promise((resolve) => {
        const o = new MutationObserver(() => {
          if (card.hidden) {
            resolve(Date.now());
            o.disconnect();
          }
        });
        o.observe(card, { attributes: true, attributeFilter: ["hidden"] });
        setTimeout(() => {
          o.disconnect();
          resolve(0);
        }, 5500);
      });
      return {
        now: Date.now(),
        visible:
          card.checkVisibility() &&
          rect.top >= 0 &&
          rect.bottom <= innerHeight &&
          card.contains(document.elementFromPoint(rect.x + 8, rect.y + 8)),
      };
    });
    const edge = (wall + 4) * 1000;
    assert.ok(visible.visible && visible.now < edge, JSON.stringify(visible));
    const closed = await p.evaluate(() => window.firstHide);
    await p.waitForFunction(
      () => document.getElementById("result").dataset.verdict === "expired",
    );

    assert.ok(closed >= edge);
    await hidden();
    console.log(
      "Wall clock foreground check. Card visible",
      edge - visible.now,
      "ms before deadline and hidden at observation",
      closed - edge,
      "ms after deadline via MutationObserver.",
    );
    assert.deepEqual(errors, []);
    console.log(
      "FirstAgain Chromium",
      browser.version(),
      count,
      "layouts. Consent, visibility, deadlines, import, export, duplicates and replay verified. No external requests.",
    );
  } finally {
    await browser.close();
  }
}
