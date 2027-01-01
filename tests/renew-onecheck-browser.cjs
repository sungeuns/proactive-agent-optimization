"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-onecheck.ko.html"),
  copy = process.env.OW_ONECHECK_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { CONFIG, create, advance, simulate, stats, keyFor, BOARDS } =
  runInNewContext(
    model + "\n;({CONFIG,create,advance,simulate,stats,keyFor,BOARDS})",
  );
const clean = (x) => JSON.parse(JSON.stringify(x));
const testRun = (opts = {}, t = 8000) => simulate({ ...CONFIG, ...opts }, t);
const totals = (opts) =>
  clean(testRun(opts).ways.map((w) => Object.values(stats(w))));
assert.deepEqual(totals({}), [
  [6, 4, 6, 4, 2],
  [1, 0, 1, 0, 1],
  [3, 1, 3, 1, 2],
  [2, 0, 2, 0, 2],
]);
assert.deepEqual(totals({ mode: "crash" })[3], [3, 1, 2, 0, 2]);
assert.deepEqual(totals({ mode: "crash", lease: 4300 })[3], [2, 0, 1, 0, 1]);
assert.deepEqual(totals({ mode: "silent" })[3], [2, 0, 1, 0, 1]);
assert.deepEqual(totals({ mode: "silent" })[2], [3, 1, 2, 0, 2]);
assert.deepEqual(totals({ mode: "revoke" })[3], [1, 0, 0, 0, 0]);
assert.deepEqual(totals({ lease: 400 })[3], [9, 7, 0, 0, 0]);
assert.deepEqual(totals({ lease: 400, check: 300 })[3], [2, 0, 2, 0, 2]);
assert.equal(
  keyFor("episode", BOARDS[0], "A"),
  keyFor("episode", BOARDS[1], "B"),
);
assert.notEqual(
  keyFor("episode", BOARDS[0], "A"),
  keyFor("episode", BOARDS[2], "A"),
);
assert.notEqual(keyFor("solo", BOARDS[0], "A"), keyFor("solo", BOARDS[0], "B"));
const crash = testRun({ mode: "crash" }, 1699);
assert.equal(crash.ways[3].checks.length, 1);
advance(crash, 1700);
assert.deepEqual(clean(crash.ways[3].checks[1]), {
  id: "B",
  t: 1700,
  rev: "r1",
  episode: "H7",
});
advance(crash, 2500);
assert.equal(crash.ways[3].workers[1].job.recorded, 2500);
assert.equal(crash.ways[3].shows.length, 0);
advance(crash, 2700);
assert.equal(crash.ways[3].shows[0].t, 2700);
assert.throws(() => advance(crash, 100));
assert.throws(() => advance(crash, 8001));
assert.throws(() => advance(crash, NaN));
for (const [key, val] of [
  ["workers", 0],
  ["workers", true],
  ["mode", "other"],
  ["lease", -50],
  ["check", "800"],
])
  assert.throws(() => create({ ...CONFIG, [key]: val }));
let checked = 0;
for (const workers of [2, 3, 5])
  for (const lease of [400, 1300, 4300])
    for (const check of [300, 800, 1500])
      for (const mode of ["normal", "crash", "silent", "revoke"]) {
        const opts = { workers, lease, check, mode };
        const direct = testRun(opts);
        const replay = create(opts);
        for (let t = 0; t < 8000; t += 217) advance(replay, t);
        advance(replay, 8000);
        for (let index = 0; index < 4; index++) {
          const w = direct.ways[index],
            cost = stats(w);
          assert.deepEqual(clean(w.log), clean(replay.ways[index].log));
          assert.equal(w.workers.length, workers);
          const runs = w.workers.flatMap((worker) => worker.runs);
          assert.equal(cost.starts, runs.length);
          assert.equal(
            cost.shown,
            runs.filter((job) => job.result === "show").length,
          );
          assert.equal(cost.valid, new Set(w.shows.map((v) => v.episode)).size);
          assert.equal(cost.duplicates, cost.shown - cost.valid);
          assert.equal(
            cost.repeats,
            cost.starts - new Set(w.checks.map((v) => v.episode)).size,
          );
          assert.ok(w.workers.every((worker) => !worker.job));
          const finished = new Set();
          for (const job of [...runs].sort((a, b) => a.started - b.started)) {
            const b = job.board;
            assert.ok(job.started >= b.at && job.started + check < b.close);
            assert.equal(
              job.expires,
              Math.min(b.close, index === 0 ? Infinity : job.started + lease),
            );
            assert.ok(job.end <= b.close);
            if (job.recorded !== null) {
              assert.ok(job.recorded < job.expires);
              assert.equal(job.recorded, job.started + check);
              assert.ok(!finished.has(job.key));
              finished.add(job.key);
            }
            if (job.result === "show") {
              assert.ok(job.end < b.close);
              assert.equal(job.end, job.recorded + 200);
            }
            if (job.result === "denied") assert.ok(job.end >= job.expires);
          }
          if (index === 3) assert.equal(cost.duplicates, 0);
          if (index === 1) assert.ok(cost.valid <= 1);
          if (mode === "revoke") {
            assert.equal(cost.valid, 0);
            assert.ok(w.checks.every((x) => x.t < 600));
          }
          if (index > 0 && lease <= check) assert.equal(cost.shown, 0);
          if (index === 3 && mode === "silent")
            assert.ok(w.shows.every((x) => x.episode !== "H7"));
          if (index === 3 && mode === "normal" && lease > check)
            assert.equal(cost.valid, 2);
          checked++;
        }
      }
assert.equal(checked, 432);
console.log(
  checked + " ownership, retry, consent, and deadline scenarios passed",
);

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [320, 360, 390, 411, 650, 651, 850, 851, 1280]) {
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
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,select,label,ol,li,div,small,b,span,h1,h2,strong,footer",
            ),
          ]
            .filter(
              (x) =>
                x.scrollWidth > x.clientWidth + 1 &&
                getComputedStyle(x).display !== "inline",
            )
            .map((x) => [x.tagName, x.id, x.className]),
        );
        assert.deepEqual(
          over,
          [],
          width + "px overflow " + JSON.stringify(over),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "onecheck-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      const counts = async (i) =>
        at("way" + i)
          .locator(".starts,.repeats,.duplicates,.valid")
          .allTextContents();
      assert.deepEqual(await counts(3), ["0", "0", "0", "0"]);
      assert.equal(await at("way3").getAttribute("aria-pressed"), "true");
      await preview("start");
      await at("instant").press("Enter");
      assert.deepEqual(await counts(3), ["2", "0", "0", "2"]);
      assert.deepEqual(await counts(0), ["6", "4", "4", "2"]);
      await preview("result");
      await at("way1").press("Space");
      assert.match(await content("summary"), /구별/);
      await click("way2");
      assert.match(await content("summary"), /같은 행사/);
      await click("way3");
      await click("crash");
      assert.deepEqual(await counts(3), ["3", "1", "0", "2"]);
      assert.match(await content("trail"), /비서 B가 이어받아/);
      assert.match(await content("total"), /인계 1회/);
      await preview("crash");
      await at("lease").selectOption("4300");
      assert.deepEqual(await counts(3), ["2", "0", "0", "1"]);
      assert.match(await content("summary"), /인계받지 못/);
      await at("lease").selectOption("400");
      assert.match(await content("summary"), /짧아/);
      await at("check").selectOption("300");
      assert.deepEqual(await counts(3), ["3", "1", "0", "2"]);
      await at("workers").selectOption("5");
      assert.equal(await at("people").locator(".person").count(), 5);
      await click("silent");
      assert.deepEqual(await counts(3), ["2", "0", "0", "1"]);
      assert.match(await content("summary"), /표시되지 않았/);
      await click("revoke");
      assert.deepEqual(await counts(3), ["1", "0", "0", "0"]);
      assert.match(await content("people"), /철회/);
      for (const s of await page.locator("summary").all()) await s.click();
      await fit();
      await click("reset");
      assert.equal(await at("workers").inputValue(), "3");
      await at("play").press("Enter");
      assert.ok(await at("check").isDisabled());
      await at("play").press("Enter");
      assert.match(await content("state"), /중단/);
      await click("play");
      await page.evaluate(() => {
        Object.defineProperty(document, "hidden", {
          configurable: true,
          value: true,
        });
        document.dispatchEvent(new Event("visibilitychange"));
        delete document.hidden;
      });
      assert.match(await content("state"), /자동 중단/);
      assert.deepEqual(await counts(3), ["0", "0", "0", "0"]);
      await click("play");
      await click("instant");
      assert.deepEqual(await counts(3), ["2", "0", "0", "2"]);
      if (width === 1280) {
        await click("crash");
        await click("play");
        await page.waitForFunction(
          () =>
            document.getElementById("state").textContent === "모의실험 완료",
          null,
          { timeout: 12000 },
        );
        assert.equal(await content("sec"), "8.0");
        assert.deepEqual(await counts(3), ["3", "1", "0", "2"]);
        assert.ok(await at("lease").isEnabled());
        await fit();
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-OneCheckTools.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px onecheck interaction checks passed");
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
