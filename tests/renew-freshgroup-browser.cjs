"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-freshgroup.ko.html"),
  copy = process.env.OW_FRESHGROUP_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { DEFAULTS, CHANGES, END, create, frame, route } = runInNewContext(
  model + "\n;({DEFAULTS,CHANGES,END,create,frame,route})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const run = (opts = {}, t = END) => frame(create({ ...DEFAULTS, ...opts }), t);
const totals = (opts = {}, t = END) =>
  clean(run(opts, t).ways.map((w) => [w.reads, w.checks, w.errors, w.valid]));
assert.equal(END, 8000);
assert.deepEqual(totals(), [
  [16, 0, 0, 8],
  [4, 0, 0, 8],
  [2, 0, 4, 8],
  [2, 11, 0, 8],
]);
assert.deepEqual(totals({ change: "early" }), [
  [16, 0, 3, 0],
  [4, 0, 4, 0],
  [2, 0, 12, 0],
  [2, 14, 0, 0],
]);
assert.deepEqual(totals({ change: "silent" })[3], [2, 10, 4, 8]);
assert.deepEqual(totals({ change: "none" })[2], [2, 0, 0, 16]);
assert.deepEqual(totals({ profile: "mixed" })[2], [2, 0, 3, 6]);
assert.equal(run({ n: 64, arrivals: "same" }).ways[1].reads, 1);
assert.equal(run({ n: 64, arrivals: "same", zones: 4 }).ways[1].reads, 4);
assert.equal(run({ n: 64, arrivals: "waves" }).ways[1].reads, 4);
assert.equal(run({ n: 16, zones: 4 }).ways[1].reads, 16);
assert.equal(run({}, 999).ways[1].done, 0);
assert.equal(run({}, 1000).ways[1].done, 4);
assert.equal(run({}, 2599).rev, 1);
assert.equal(run({}, 2600).rev, 2);
assert.equal(run({}, 2899).ways[2].errors, 0);
assert.equal(run({}, 2900).ways[2].errors, 1);
assert.equal(run({ change: "early" }, 1699).ways[3].done, 0);
assert.equal(run({ change: "early" }, 1700).ways[3].done, 4);
assert.equal(run({ change: "early" }).ways[3].wait, 1200);
for (const bad of [
  { n: true },
  { n: 0 },
  { n: 3 },
  { n: 65 },
  { zones: 3 },
  { arrivals: "x" },
  { change: "__proto__" },
  { profile: "x" },
])
  assert.throws(() => create({ ...DEFAULTS, ...bad }), /settings/);
for (const t of [null, NaN, 1.1, Infinity, "50", -1, 8001])
  assert.throws(() => run({}, t), /time/);
// Completion is exclusive. A cache hit never refreshes the original expiry.
const arrivals = [500, 999, 1000, 3999, 4000].map((at, i) => ({
  id: i + 1,
  at,
  zone: 0,
  active: true,
  limit: 100000,
}));
assert.deepEqual(
  clean(route(1, arrivals, CHANGES.none).result.map((x) => x.read)),
  [500, 500, 1000, 3999, 3999],
);
assert.deepEqual(
  clean(route(2, arrivals, CHANGES.none).result.map((x) => x.read)),
  [500, 500, 500, 500, 4000],
);
assert.equal(
  route(
    1,
    arrivals.map((u, i) => ({ ...u, zone: i % 2 })),
    CHANGES.none,
  ).result[1].joined,
  false,
);
// The independent estimate groups only overlapping arrivals within a zone.
function expectedReads(active) {
  const busy = new Map();
  let n = 0;
  for (const u of active.slice().sort((a, b) => a.at - b.at)) {
    if (u.at < (busy.get(u.zone) ?? 0)) continue;
    busy.set(u.zone, u.at + 500);
    n++;
  }
  return n;
}
let cases = 0,
  paths = 0;
for (const n of [1, 4, 16, 64])
  for (const arrivals of ["same", "waves", "spread"])
    for (const zones of [1, 2, 4])
      for (const change of ["fee", "held", "early", "none", "silent"])
        for (const profile of ["same", "mixed"]) {
          cases++;
          const ctx = create({ n, arrivals, zones, change, profile });
          const active = ctx.users.filter((u) => u.active),
            f = frame(ctx, END);
          assert.equal(
            active.length,
            n - (profile === "mixed" ? Math.floor(n / 8) : 0),
          );
          assert.equal(f.ways[0].reads, active.length);
          assert.equal(f.ways[1].reads, expectedReads(active));
          assert.equal(f.ways[1].reads + f.ways[1].joined, active.length);
          if (change !== "silent") assert.equal(f.ways[3].errors, 0);
          const switchAt =
            change === "none" ? Infinity : change === "early" ? 800 : 2600;
          for (const [method, r] of ctx.routes.entries()) {
            const w = f.ways[method];
            assert.equal(w.done, active.length);
            assert.equal(w.done, new Set(r.result.map((x) => x.id)).size);
            assert.equal(w.reads + w.checks, r.ops.length);
            if (method < 3) assert.equal(w.checks, 0);
            if (change === "none") assert.equal(w.errors, 0);
            for (const op of r.ops) {
              assert.deepEqual(Object.keys(op).sort(), [
                "end",
                "kind",
                "rev",
                "start",
                "zone",
              ]);
              assert.equal(op.end - op.start, op.kind === "read" ? 500 : 100);
              assert.ok(op.end <= END);
            }
            for (const [index, job] of r.tasks.entries()) {
              const members = r.result.filter((x) => x.task === index);
              assert.ok(members.length > 0);
              assert.equal(job.quote.data.items.length, 64);
              assert.deepEqual(Object.keys(job.quote.data).sort(), [
                "items",
                "rev",
                "zone",
              ]);
              assert.equal(job.quote.data.zone, job.zone);
              if (method === 3) {
                assert.equal(job.ops.at(-1).kind, "head");
                assert.equal(job.ops.at(-1).rev, job.quote.data.rev);
                assert.equal(job.ops.at(-1).end, job.end);
              }
              if (method === 2 && job.cache)
                assert.ok(job.start < job.quote.read + 3500);
            }
            for (const d of r.result) {
              const worker = ctx.users[d.id - 1],
                task = r.tasks[d.task];
              assert.ok(worker.active);
              assert.equal(d.zone, worker.zone);
              assert.equal(d.zone, task.zone);
              assert.equal(d.at, worker.at);
              assert.ok(d.at <= d.end && d.end === task.end);
              if (d.joined)
                assert.ok(method > 0 && d.at >= task.start && d.at < task.end);
              if (method === 0) assert.equal(d.read, d.at);
              if (method === 1)
                assert.ok(d.at >= d.read && d.at < d.read + 500);
              const quote = (t) => ({
                sku: "Q08",
                available: change !== "held" || t < switchAt,
                total:
                  100000 +
                  d.zone * 1000 +
                  Number(change !== "held" && t >= switchAt),
              });
              const observed = quote(d.read),
                actual = quote(d.end);
              assert.deepEqual(clean(d.offered), observed);
              assert.deepEqual(clean(d.truth), actual);
              const shouldShow =
                actual.available && actual.total <= worker.limit;
              assert.equal(
                d.show,
                observed.available && observed.total <= worker.limit,
              );
              assert.equal(d.eligible, shouldShow);
              assert.equal(
                d.hit,
                d.show && shouldShow && observed.total === actual.total,
              );
              assert.equal(d.error, d.show && !d.hit);
            }
            assert.equal(w.errors, r.result.filter((x) => x.error).length);
            assert.equal(
              w.fast,
              r.result.filter((x) => x.end - x.at < 700).length,
            );
          }
          for (const t of [
            0, 499, 500, 799, 800, 999, 1000, 1100, 1700, 2599, 2600, 2900,
            3499, 3600, 4099, 4100, 5200, 7200, 8000,
          ]) {
            const f = frame(ctx, t);
            for (const [i, w] of f.ways.entries()) {
              const r = ctx.routes[i];
              assert.equal(
                w.reads + w.checks,
                r.ops.filter((x) => x.start <= t).length,
              );
              assert.equal(w.done, r.result.filter((x) => x.end <= t).length);
              assert.equal(
                w.errors,
                r.result.filter((x) => x.end <= t && x.error).length,
              );
              paths++;
            }
          }
        }
assert.equal(cases, 360);
assert.equal(paths, 27360);
console.log(
  cases +
    " FreshGroup configurations, " +
    paths +
    " timing and route checks passed",
);

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 380, 381, 390, 411, 560, 561, 760, 761, 930, 931, 1280,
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
          const markers = [
            ...document.querySelectorAll("#markers span:not([hidden])"),
          ].map((x) => x.getBoundingClientRect());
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
              "freshgroup-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const data = () =>
        page
          .locator(".metric b")
          .evaluateAll((xs) => xs.map((x) => Number(x.textContent)));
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
      assert.equal(await at("visitor").locator("option").count(), 16);
      await preview("start");
      await at("instant").press("Enter");
      await expect();
      assert.equal(await at("visitor").inputValue(), "9");
      assert.match(await content("trail"), /잘못 안내/);
      assert.match(await content("trail"), /판 변경 · 재조회/);
      assert.match(await content("price"), /100,001/);
      await preview("fee");
      await select("change", "held");
      await expect({ change: "held" });
      assert.match(await content("stock"), /선점/);
      await select("change", "early");
      await expect({ change: "early" });
      assert.match(await content("summary"), /재조회/);
      await preview("early");
      await select("change", "silent");
      await expect({ change: "silent" });
      assert.match(await content("point"), /판 번호/);
      await preview("silent");
      await select("change", "none");
      await expect({ change: "none" });
      await select("n", 1);
      await expect({ change: "none", n: 1 });
      await select("n", 64);
      await select("arrivals", "same");
      await expect({ change: "none", n: 64, arrivals: "same" });
      assert.match(await content("visits"), /최대 64명/);
      await preview("same");
      await select("zones", 4);
      await expect({ change: "none", n: 64, arrivals: "same", zones: 4 });
      await select("arrivals", "spread");
      await select("profile", "mixed");
      await select("change", "fee");
      const opts = { n: 64, arrivals: "spread", zones: 4, profile: "mixed" };
      await expect(opts);
      await select("visitor", 8);
      assert.match(await content("profileText"), /철회/);
      assert.equal(
        await at("trail")
          .locator("strong")
          .allTextContents()
          .then((a) => a.filter((s) => s === "요청 없음").length),
        4,
      );
      await preview("mixed");
      for (const item of await page.locator("summary").all())
        await item.press("Enter");
      assert.match(await content("facts"), /700ms/);
      await fit();
      for (const item of await page.locator("summary").all())
        await item.press("Enter");
      await at("time").press("Home");
      await expect(opts, 0);
      await scrub(2600);
      await expect(opts, 2600);
      await at("time").press("ArrowRight");
      await expect(opts, 2700);
      await at("time").press("End");
      await expect(opts);
      await at("play").press("Space");
      for (const k of Object.keys(DEFAULTS))
        assert.ok(await at(k).isDisabled());
      await at("play").press("Enter");
      assert.match(await content("state"), /중단/);
      await expect(opts, 0);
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
      await expect(opts, 0);
      await click("play");
      await scrub(2100);
      assert.match(await content("state"), /시점 이동/);
      assert.ok(await at("profile").isEnabled());
      await click("play");
      await click("instant");
      await expect(opts);
      if (width === 1280) {
        await click("play");
        await page.waitForFunction(
          () =>
            document.getElementById("state").textContent.includes("재생 완료"),
          null,
          { timeout: 12000 },
        );
        assert.equal(await content("sec"), "8.0");
        await expect(opts);
        await fit();
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(
          file.suggestedFilename(),
          "OfferWatch-FreshGroupTools.zip",
        );
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px freshgroup interaction checks passed");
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
