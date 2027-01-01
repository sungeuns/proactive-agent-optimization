"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-pricecast.ko.html"),
  copy = process.env.OW_PRICECAST_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { DEFAULTS, SCENES, END, create, frame, encode, apply } = runInNewContext(
  model + "\n;({DEFAULTS,SCENES,END,create,frame,encode,apply})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const run = (opts = {}, t = 8000) => frame(create({ ...DEFAULTS, ...opts }), t);
const totals = (opts = {}, t = 8000) =>
  clean(run(opts, t).ways.map((w) => [w.hits.length, w.miss, w.bytes]));
assert.equal(END, 8000);
assert.deepEqual(totals(), [
  [2, 2, 10934],
  [3, 1, 9795],
  [3, 1, 3405],
  [4, 0, 9906],
]);
assert.deepEqual(totals({ scene: "normal" })[2], [4, 0, 2003]);
assert.deepEqual(totals({ scene: "gap" })[2], [3, 1, 3465]);
assert.deepEqual(totals({ scene: "offline" })[3], [3, 1, 8268]);
assert.deepEqual(totals({ scene: "fee" })[2], [3, 0, 2003]);
assert.deepEqual(totals({ scene: "revoke" })[2], [2, 0, 1757]);
assert.deepEqual(totals({ scene: "busy" })[2], [4, 0, 35894]);
const dense = totals({ scene: "busy", period: 500 });
assert.equal(dense[0][0], 4);
assert.ok(dense[0][2] < dense[2][2]);
assert.equal(run({}, 2499).ways[3].hits.length, 1);
assert.equal(run({}, 2500).ways[3].hits.length, 2);
assert.equal(run({}, 2999).ways[1].miss, 0);
assert.equal(run({}, 3000).ways[1].miss, 1);
// At 0.5s the first deal starts, and at 0.9s it ends. A 0.8s read
// delivered exactly at the boundary must not add a second capture.
assert.equal(
  run({ duration: 400, period: 200 }).ways[0].hits.filter(
    (h) => h.until === 900,
  ).length,
  1,
);
// The only poll inside [2.2s, 2.6s) leaves at 2.5s and returns at the cutoff.
assert.equal(
  run({ scene: "normal", duration: 400, period: 500 }, 2600).ways[0].states[1],
  "miss",
);
for (const bad of [
  { width: true },
  { scene: "__proto__" },
  { duration: 0 },
  { duration: 1000 },
  { period: "500" },
  { width: 65 },
])
  assert.throws(() => create({ ...DEFAULTS, ...bad }), /settings/);
for (const bad of [null, Infinity, NaN, 8001, -1, 1.1, "100"])
  assert.throws(() => run({}, bad), /time/);
const gap = create({ ...DEFAULTS, scene: "gap" });
const delta = encode(gap.books[2], gap.books[1]);
assert.equal(apply(null, delta), null);
assert.equal(apply(gap.books[0], delta), null);
assert.equal(apply(gap.books[2], delta), null);
assert.deepEqual(clean(gap.routes[2].skipped.map((x) => x.why)), [
  "gap",
  "base",
]);
assert.deepEqual(clean(gap.routes[3].skipped.map((x) => x.why)), ["gap"]);
assert.deepEqual(Object.keys(SCENES), [
  "stream",
  "normal",
  "gap",
  "offline",
  "fee",
  "revoke",
  "busy",
]);
function expectedWire(e, books) {
  if (e.kind === "keep") return 7;
  const book = books[e.seq - 1];
  const full = { seq: e.seq, rows: book.rows };
  if (["poll", "repair", "probe"].includes(e.kind))
    return (
      260 +
      Buffer.byteLength(
        JSON.stringify(e.kind === "probe" ? { seq: e.seq } : full),
      )
    );
  let payload = full;
  if (e.kind === "diff") {
    const previous = books[e.seq - 2];
    const pairs = [];
    book.rows.forEach(([id, total, until], i) => {
      if (total !== previous.rows[i][1] || until !== previous.rows[i][2])
        pairs.push([i, total, until]);
    });
    payload = { seq: e.seq, base: e.seq - 1, pairs };
  }
  return (
    (["open", "reconnect"].includes(e.kind) ? 400 : 0) +
    Buffer.byteLength(
      "id:" + e.seq + "\ndata:" + JSON.stringify(payload) + "\n\n",
    )
  );
}
function expectedArrival(scene, method, at, duration, period) {
  if ((scene === "fee" && at === 4100) || (scene === "revoke" && at >= 4000))
    return null;
  if (method === 0) {
    for (let t = 0; t < 8000; t += period) {
      if (t < at || t + 100 >= at + duration) continue;
      if (scene === "offline" && t >= 2100 && t < 3100) continue;
      return t + 100;
    }
    return null;
  }
  if (at !== 2200) return at + 100;
  if (["stream", "offline"].includes(scene)) {
    if (method === 3 && scene === "stream") return 2500;
    return duration === 1200 ? 3200 : null;
  }
  if (scene === "gap") return method === 3 ? 2500 : null;
  return at + 100;
}
let cases = 0,
  paths = 0;
for (const scene of Object.keys(SCENES))
  for (const duration of [400, 800, 1200])
    for (const period of [200, 500, 1000, 2000])
      for (const width of [1, 8, 64]) {
        cases++;
        const g = create({ scene, duration, period, width });
        const end = frame(g, 8000);
        const stop = scene === "revoke" ? 4000 : 8000;
        assert.equal(g.books[0].rows.length, 64);
        assert.deepEqual(
          clean(g.windows.map((d) => d.at)),
          [500, 2200, 4100, 6500],
        );
        for (const [i, b] of g.books.entries()) {
          assert.equal(b.seq, i + 1);
          const prev = g.books[i - 1],
            msg = encode(b, prev);
          assert.deepEqual(
            clean(apply(prev, msg)),
            clean({ seq: b.seq, rows: b.rows }),
          );
          if (i && scene !== "busy")
            assert.equal(msg.pairs?.length ?? 64, width);
        }
        for (const [i, r] of g.routes.entries()) {
          const w = end.ways[i];
          const kinds = (k) => r.events.filter((e) => e.kind === k);
          assert.equal(kinds("open").length, i === 0 ? 0 : 1);
          assert.equal(
            kinds("reconnect").length,
            Number(
              (i > 0 && ["stream", "offline"].includes(scene)) ||
                (i === 2 && scene === "gap"),
            ),
          );
          assert.equal(
            kinds("keep").length,
            i === 0
              ? 0
              : scene === "revoke"
                ? 3
                : ["offline", "stream"].includes(scene)
                  ? 6
                  : 7,
          );
          assert.equal(
            kinds("repair").length + kinds("probe").length,
            i === 3
              ? scene === "revoke"
                ? 8
                : scene === "offline"
                  ? 14
                  : 16
              : 0,
          );
          if (i !== 0) assert.ok(r.events.every((e) => e.kind !== "poll"));
          if (i === 1) assert.equal(kinds("diff").length, 0);
          for (const e of r.events) {
            assert.equal(e.bytes, expectedWire(e, g.books));
            assert.ok(e.t >= 0 && e.t < stop);
            if (e.t >= 2100 && e.t < 3100) {
              assert.notEqual(scene, "offline");
              if (scene === "stream")
                assert.ok(["poll", "probe", "repair"].includes(e.kind));
            }
            if (e.kind === "poll") assert.equal(e.t % period, 0);
            if (e.seq)
              assert.equal(e.seq, g.books.filter((b) => b.at <= e.t).length);
          }
          for (const d of g.windows) {
            const at = expectedArrival(scene, i, d.at, duration, period);
            const hits = r.hits.filter((h) => h.until === d.end);
            assert.equal(
              hits.length,
              Number(at !== null),
              [scene, duration, period, width, i, d.at, at].join("/"),
            );
            if (at !== null) {
              assert.equal(hits[0].t, at);
              assert.equal(hits[0].price, 100000);
              assert.ok(at < d.end && at < stop);
            }
          }
          assert.equal(
            w.hits.length + w.miss,
            scene === "fee" ? 3 : scene === "revoke" ? 2 : 4,
          );
          assert.equal(
            w.bytes,
            r.events.reduce((s, e) => s + e.bytes, 0),
          );
        }
        for (let t = 0; t <= 8000; t += 100) {
          const f = frame(g, t);
          for (const [i, w] of f.ways.entries()) {
            const r = g.routes[i];
            assert.equal(w.hits.length, r.hits.filter((h) => h.t <= t).length);
            assert.equal(
              w.bytes,
              r.events.filter((e) => e.t <= t).reduce((a, e) => a + e.bytes, 0),
            );
            assert.equal(
              w.miss,
              g.windows.filter((d, j) => d.end <= t && w.states[j] === "miss")
                .length,
            );
            paths++;
          }
        }
      }
assert.equal(cases, 252);
assert.equal(paths, 81648);
console.log(
  cases +
    " PriceCast configurations, " +
    paths +
    " time and method checks passed",
);

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 380, 381, 390, 411, 560, 561, 720, 721, 850, 851, 1280,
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
              "html,body,header,main,section,p,button,select,label,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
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
          const markers = [...document.querySelectorAll("#curve > span")].map(
            (x) => x.getBoundingClientRect(),
          );
          if (markers.some((r, i) => i && markers[i - 1].right > r.left))
            over.push("marker collision");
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
              "pricecast-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const data = () =>
        page
          .locator(".hits,.misses,.cost strong")
          .evaluateAll((xs) =>
            xs.map((x, i) =>
              Math.round(Number(x.textContent) * (i % 3 === 2 ? 1000 : 1)),
            ),
          );
      const expect = async (opts = {}, t = 8000) =>
        assert.deepEqual(
          await data(),
          totals(opts, t).flat(),
          width + "px " + JSON.stringify(opts),
        );
      const select = (k, v) => at(k).selectOption(String(v));
      const scrub = (t) =>
        at("time").evaluate((el, t) => {
          el.value = String(t);
          el.dispatchEvent(new Event("input", { bubbles: true }));
        }, t);
      await expect({}, 0);
      assert.equal(await at("curve").locator("b").count(), 4);
      await preview("start");
      await at("instant").press("Enter");
      await expect();
      assert.match(await content("trail"), /보조 조회/);
      assert.match(await content("point"), /1회 더 포착/);
      await preview("stream");
      await select("scene", "normal");
      await expect({ scene: "normal" });
      assert.ok(await at("failure").isHidden());
      await select("scene", "gap");
      await expect({ scene: "gap" });
      await select("scene", "fee");
      await select("choice", 2);
      await expect({ scene: "fee" });
      assert.match(await content("chosen"), /100,001/);
      assert.match(await content("trail"), /한도 초과/);
      await preview("fee");
      await select("scene", "revoke");
      await expect({ scene: "revoke" });
      assert.match(await content("condition"), /철회/);
      await select("scene", "offline");
      await expect({ scene: "offline" });
      assert.match(await content("point"), /보조 조회도 멈춥니다/);
      await select("duration", 1200);
      await expect({ scene: "offline", duration: 1200 });
      await select("period", 500);
      await select("width", 64);
      await select("scene", "busy");
      const settings = {
        scene: "busy",
        duration: 1200,
        period: 500,
        width: 64,
      };
      await expect(settings);
      assert.match(await content("point"), /정기 조회/);
      await preview("busy");
      for (const item of await page.locator("summary").all())
        await item.press("Enter");
      assert.match(await content("facts"), /유지 신호/);
      await fit();
      for (const item of await page.locator("summary").all())
        await item.press("Enter");
      await at("time").press("Home");
      await expect(settings, 0);
      for (const [k, v] of Object.entries(DEFAULTS)) await select(k, v);
      await select("choice", 1);
      await scrub(2400);
      await expect({}, 2400);
      assert.match(await content("price"), /100,000/);
      await at("time").press("ArrowRight");
      await expect({}, 2500);
      await preview("during");
      await at("time").press("End");
      await expect();
      await at("play").press("Space");
      for (const k of Object.keys(DEFAULTS))
        assert.ok(await at(k).isDisabled());
      await at("play").press("Enter");
      assert.match(await content("state"), /중단/);
      await expect({}, 0);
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
      await expect({}, 0);
      await click("play");
      await scrub(2600);
      assert.match(await content("state"), /시점 이동/);
      assert.ok(await at("period").isEnabled());
      await click("play");
      await click("instant");
      await expect();
      if (width === 1280) {
        await click("play");
        await page.waitForFunction(
          () =>
            document.getElementById("state").textContent.includes("재생 완료"),
          null,
          { timeout: 12000 },
        );
        assert.equal(await content("sec"), "8.0");
        await expect();
        await fit();
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-PriceCastTools.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px pricecast interaction checks passed");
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
