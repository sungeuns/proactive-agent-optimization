"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-lotwake.ko.html"),
  copy = process.env.OW_LOTWAKE_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const {
  WINDOW,
  REQUIRED,
  CAP,
  LAST,
  CASES,
  DEFAULTS,
  compare,
  summary,
  evidence,
} = runInNewContext(
  model +
    ";({WINDOW,REQUIRED,CAP,LAST,CASES,DEFAULTS,compare,summary,evidence})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
assert.deepEqual([WINDOW, REQUIRED, CAP, LAST], [1240, 500, 292000, 740]);
const scenarios = ["rise", "rule", "denied", "error", "steady", "drop"];
assert.deepEqual(Object.keys(CASES), scenarios);
assert.deepEqual(clean(DEFAULTS), {
  scenario: "rise",
  delay: 360,
  ready: 80,
  work: 440,
  lost: false,
});
const defaults = clean(compare("rise", 360));
assert.deepEqual(
  defaults.cells.map((x) => x.result),
  ["miss", "short", "miss", "hit"],
);
assert.deepEqual(
  defaults.cells.map((x) => x.visible),
  [0, 440, 0, 720],
);
assert.equal(defaults.latest, 300);
assert.equal(compare("drop", 300).cells[0].result, "hit");
assert.equal(compare("drop", 301).cells[0].result, "short");
assert.equal(compare("drop", 800).cells[0].result, "closed");
assert.equal(compare("denied", 0).cells[3].visible, 800);
assert.equal(evidence(CASES.error, true), false);
assert.equal(evidence(CASES.denied, true), true);
for (const probes of [
  null,
  [],
  ["rejected"],
  ["error", "error"],
  ["error", "rejected"],
  ["rejected", "success"],
  ["rejected", "rejected", "rejected"],
]) {
  assert.equal(evidence({ ...CASES.denied, probes }, true), false);
}
let arms = 0;
for (const name of scenarios)
  for (const delay of [0, 80, 299, 300, 301, 360, 740, 850, 1240])
    for (const ready of [0, 80, 300, 360, 850, 1240])
      for (const work of [0, 100, 440, 740, 741, 1240])
        for (const lost of [false, true]) {
          const report = compare(name, delay, { ready, work, lost });
          const control = name === "steady" || name === "error";
          for (const [i, cell] of report.cells.entries()) {
            const history = i % 2 === 1,
              signal = i >= 2;
            const start = signal && !lost && delay > ready ? ready : delay;
            const finish = start + work;
            const eligible = !control && (history || name === "drop");
            const timely = eligible && finish <= 740;
            const result = control
              ? "hold"
              : !eligible
                ? "miss"
                : finish >= 1240
                  ? "closed"
                  : timely
                    ? "hit"
                    : "short";
            assert.deepEqual(clean(cell), {
              history,
              signal,
              used: start < delay,
              start,
              finish,
              canNotify: eligible,
              visible: eligible ? Math.max(0, 1240 - finish) : 0,
              timely,
              result,
            });
            arms++;
          }
          for (let i = 0; i < 2; i++) {
            assert.ok(report.cells[i].visible <= report.cells[i + 2].visible);
            assert.equal(
              report.cells[i].canNotify,
              report.cells[i + 2].canNotify,
            );
            assert.equal(
              report.cells[2 * i].start,
              report.cells[2 * i + 1].start,
            );
          }
        }
for (const [a, b, c] of [
  ["unknown", 0, {}],
  ["__proto__", 0, {}],
  ["drop", -1, {}],
  ["rise", 1241, {}],
  ["rule", 10, { ready: true }],
  ["steady", 50, { work: NaN }],
  ["rule", 0, { lost: 1 }],
])
  assert.throws(() => compare(a, b, c));
const count = clean(summary({})).map((x) => [
  x.hit,
  x.miss,
  x.short,
  x.closed,
  x.hold,
]);
assert.deepEqual(count, [
  [1, 9, 1, 1, 6],
  [4, 0, 4, 4, 6],
  [3, 9, 0, 0, 6],
  [12, 0, 0, 0, 6],
]);
const noSignal = clean(summary({ lost: true }));
assert.deepEqual(noSignal.slice(0, 2), noSignal.slice(2));
console.log(
  "LotWake " +
    arms +
    " arm checks including exact 500ms display and missed readiness verified",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 380, 381, 390, 430, 510, 560, 561, 680, 820, 821, 920, 990, 991,
      1070, 1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (k) => page.locator("#" + k),
        content = (k) => at(k).textContent(),
        click = (k) => at(k).click();

      const fit = async () => {
        const issues = await page.evaluate(() => {
          const over = [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,a,form,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
            ),
          ]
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
            ]);
          return over;
        });
        assert.deepEqual(
          issues,
          [],
          width + "px overflow " + JSON.stringify(issues),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "lotwake-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const pick = async (group, i) =>
        at(group).locator("button").nth(i).click();
      const states = () =>
        page
          .locator(".cell")
          .evaluateAll((items) => items.map((x) => x.dataset.result));
      const expected = (...s) =>
        clean(compare(...s).cells.map((c) => c.result));
      const setRange = async (id, n) =>
        at(id).evaluate((slider, value) => {
          slider.value = String(value);
          slider.dispatchEvent(new Event("input", { bubbles: true }));
        }, n);
      assert.deepEqual(await states(), expected("rise", 360));
      assert.match(await content("middle"), /295,000원/);
      assert.match(await content("deadline"), /300ms/);
      assert.match(await content("signal"), /720ms/);
      await preview("start");
      await pick("delays", 0);
      assert.deepEqual(await states(), expected("rise", 0));
      await pick("delays", 2);
      assert.deepEqual(await states(), expected("rise", 850));
      await at("lost").check();
      assert.deepEqual(await states(), expected("rise", 850, { lost: true }));
      await pick("scenarios", 5);
      assert.deepEqual(await states(), expected("drop", 850, { lost: true }));
      await at("lost").uncheck();
      assert.deepEqual(await states(), expected("drop", 850));
      await at("scenarios").locator("button").nth(3).press("Enter");
      assert.deepEqual(await states(), ["hold", "hold", "hold", "hold"]);
      assert.match(await content("explanation"), /오류/);
      for (const name of ["custom", "all", "guide", "method"])
        await at(name).locator("summary").click();
      assert.equal(await at("results").locator(".row").count(), 5);
      await pick("scenarios", 2);
      assert.ok(await at("probe").isVisible());
      assert.match(await content("probe"), /8회.*1회/);
      await preview("denial");
      await setRange("ready", 850);
      assert.deepEqual(await states(), expected("denied", 850, { ready: 850 }));
      await setRange("ready", 300);
      assert.deepEqual(await states(), expected("denied", 850, { ready: 300 }));
      await setRange("work", 450);
      assert.deepEqual(
        await states(),
        expected("denied", 850, { ready: 300, work: 450 }),
      );
      await setRange("work", 1000);
      assert.match(await content("deadline"), /곧바로/);
      await fit();
      await click("reset");
      assert.deepEqual(await states(), expected("rise", 360));
      assert.equal(await at("ready").inputValue(), "80");
      assert.equal(await at("work").inputValue(), "440");
      if (width === 320 || width === 390 || width === 1280) {
        const result = await page.evaluate(() => {
          const get = (id) => document.getElementById(id);
          const output = [];
          for (let i = 0; i < 6; i++)
            for (let j = 0; j < 3; j++) {
              get("scenarios").children[i].click();
              get("delays").children[j].click();
              for (let k = 0; k < 2; k++) {
                if (get("lost").checked !== !!k) get("lost").click();
                output.push(
                  Array.from(document.querySelectorAll(".cell")).map(
                    (x) => x.dataset.result,
                  ),
                );
              }
            }
          return output;
        });
        let i = 0;
        for (const name of scenarios)
          for (const delay of [0, 360, 850])
            for (const lost of [false, true]) {
              assert.deepEqual(result[i++], expected(name, delay, { lost }));
            }
      }
      await click("reset");
      await at("run").press("Enter");
      assert.match(await content("run"), /중지/);
      await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      assert.match(await content("run"), /재생/);
      await click("run");
      await click("run");
      assert.match(await content("run"), /재생/);
      if (width === 390) {
        await click("run");
        await page.waitForFunction(
          () => !document.querySelector(".board").classList.contains("running"),
        );
        assert.match(await content("run"), /재생/);
        assert.deepEqual(await states(), expected("rise", 360));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px LotWake checks passed");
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
