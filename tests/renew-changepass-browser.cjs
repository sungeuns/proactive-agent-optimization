"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-changepass.ko.html"),
  copy = process.env.OW_CHANGEPASS_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { END, WAKE, SETTINGS, TITLES, create, frame, choose } = runInNewContext(
  model + "\n;({END,WAKE,SETTINGS,TITLES,create,frame,choose})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const defaults = create(SETTINGS);
const summary = (game) =>
  clean(
    game.ways.map((w) => [
      w.requests.length,
      w.quotes,
      w.bad,
      w.hit,
      w.correct,
    ]),
  );
const run = (opts = {}, t = END) => frame(create({ ...SETTINGS, ...opts }), t);
const ids = (n) => Array.from({ length: n }, (_, i) => i + 1);
assert.equal(END, 8000);
assert.equal(WAKE, 4000);
assert.deepEqual(summary(run()), [
  [0, 0, 4, 36, 57],
  [64, 64, 0, 40, 64],
  [1, 64, 0, 40, 64],
  [10, 8, 0, 40, 64],
]);
assert.deepEqual(summary(run({ watch: 8 }))[3], [5, 3, 0, 6, 8]);
assert.deepEqual(summary(run({ watch: 1 }))[3], [3, 1, 0, 1, 1]);
assert.deepEqual(summary(run({ scene: "flat" }))[3], [2, 0, 0, 40, 64]);
assert.deepEqual(summary(run({ scene: "full" }))[3], [66, 64, 0, 41, 64]);
assert.deepEqual(summary(run({ scene: "blind" }))[3], [7, 5, 2, 39, 61]);
assert.deepEqual(
  clean(defaults.rows.map((r) => r[4].total)),
  [49000, 54000, 54000, 49000],
);
assert.ok(defaults.plan.verify.includes(5));
assert.equal(run({}, 3999).ways[3].requests.length, 0);
assert.equal(run({}, 4000).ways[3].requests.length, 2);
assert.equal(run({}, 4099).ways[3].decisions.length, 0);
assert.equal(run({}, 4100).ways[3].reused, 56);
assert.equal(run({}, 4499).ways[3].correct, 60);
assert.equal(run({}, 4500).ways[3].correct, 64);
assert.equal(run({}, 4899).ways[2].correct, 0);
assert.equal(run({}, 4900).ways[2].correct, 64);
const packet = defaults.packet;
for (const input of [
  null,
  { ...packet, from: 2 },
  { ...packet, scope: "other" },
  { ...packet, bits: "00" },
  { ...packet, bits: "Z".repeat(16) },
  { ...packet, complete: 1 },
  { ...packet, complete: false },
  { ...packet, to: 3 },
  { ...packet, through: 2999 },
]) {
  assert.deepEqual(clean(choose([1], 4, input, "cart")), {
    mode: "cart",
    reuse: [],
    verify: [1],
  });
  assert.deepEqual(clean(choose([1], 4, input, "hold")), {
    mode: "hold",
    reuse: [],
    verify: [],
  });
}
assert.equal(
  choose([1], 2, { ...packet, to: 2, through: 1000 }, "cart").mode,
  "cart",
);
for (const now of [-1, 8001, 0.5, NaN, Infinity, "400", false])
  assert.throws(() => frame(defaults, now), /time/);
for (const bad of [
  { watch: true },
  { watch: 0 },
  { watch: 65 },
  { budget: "700" },
  { scene: "__proto__" },
  { fallback: "reuse" },
])
  assert.throws(() => create({ ...SETTINGS, ...bad }), /settings/);
const sparse = [1, 3, 5, 14, 37, 47, 58, 63],
  earlier = [5, 14, 37, 47, 63];
assert.deepEqual(Object.keys(TITLES), [
  "sparse",
  "flat",
  "full",
  "missing",
  "lag",
  "blind",
]);
let cases = 0,
  paths = 0;
for (const scene of Object.keys(TITLES))
  for (const watch of [1, 8, 64])
    for (const budget of [700, 1100, 3500])
      for (const fallback of ["bundle", "cart", "hold"]) {
        cases++;
        const c = create({ scene, watch, budget, fallback });
        const all = ids(watch);
        const actual =
          scene === "flat" ? [] : scene === "full" ? ids(64) : sparse;
        const signal =
          scene === "missing"
            ? []
            : ["lag", "blind"].includes(scene)
              ? earlier
              : actual;
        const mismatched = ["missing", "lag"].includes(scene);
        const changed = signal.filter((x) => x <= watch);
        const mode = mismatched ? fallback : "matched";
        const last = frame(c, 8000);
        assert.deepEqual(clean(last.actual), actual);
        assert.deepEqual(clean(last.pub.changed), signal);
        assert.equal(c.plan.mode, mode);
        assert.deepEqual(
          clean(c.plan.verify),
          mode === "matched" ? changed : mode === "cart" ? all : [],
        );
        assert.deepEqual(
          clean(c.plan.reuse),
          mode === "matched" ? all.filter((id) => !changed.includes(id)) : [],
        );
        if (c.packet) {
          const expectedMask = signal.reduce(
            (m, i) => m + (1n << BigInt(i - 1)),
            0n,
          );
          assert.equal(
            c.packet.bits,
            expectedMask.toString(16).padStart(16, "0"),
          );
        }
        const final = c.rows[3];
        const good = (p) => p.ok && p.total <= 50000;
        assert.equal(c.target, all.filter((i) => good(final[i - 1])).length);
        for (const [i, w] of last.ways.entries()) {
          const carts = w.requests.filter((r) => r.type === "cart");
          const full = w.requests.filter((r) => r.type === "bundle");
          assert.equal(
            w.requests.length,
            carts.length + full.length + (i === 3 ? 2 : 0),
          );
          assert.equal(
            full.length,
            Number((i === 2 || (i === 3 && mode === "bundle")) && budget > 900),
          );
          const wanted = i === 1 ? all : i === 3 ? c.plan.verify : [];
          const cap = 4 * Math.floor((budget - (i === 3 ? 100 : 0) - 1) / 200);
          assert.deepEqual(
            clean(carts.flatMap((r) => r.ids)),
            clean(wanted.slice(0, cap)),
          );
          if (i === 3)
            assert.deepEqual(clean(w.requests.slice(0, 2).map((r) => r.type)), [
              "mask",
              "head",
            ]);
          assert.equal(w.quotes, carts.length + full.length * 64);
          assert.equal(w.replies.length, w.requests.length);
          assert.equal(
            w.decisions.length,
            new Set(w.decisions.map((d) => d.id)).size,
          );
          assert.equal(
            w.decisions.length,
            w.reused + (full.length ? watch : carts.length),
          );
          for (const req of w.requests) {
            assert.ok(
              req.t >= 4000 &&
                req.t < req.done &&
                req.done < 4000 + budget &&
                req.bytes > 0,
            );
            assert.equal(
              req.done - req.t,
              req.type === "cart" ? 200 : req.type === "bundle" ? 900 : 100,
            );
            if (req.type === "cart")
              assert.ok(carts.filter((r) => r.t === req.t).length <= 4);
          }
          for (const d of w.decisions) {
            assert.ok(all.includes(d.id) && d.at >= 4000 && d.at < c.close);
            const real = final[d.id - 1],
              p = d.read ? real : c.rows[0][d.id - 1];
            const correct =
              good(p) === good(real) && (!good(p) || real.total === p.total);
            assert.equal(d.correct, correct);
            assert.equal(d.bad, !correct && good(p));
            assert.equal(d.hit, correct && good(p));
            if (i !== 0 && scene !== "blind") assert.ok(correct);
          }
          if (i === 3 && !mismatched && scene !== "blind" && budget === 3500)
            assert.equal(w.correct, watch);
          if (i === 3 && mismatched) assert.equal(w.reused, 0);
        }
        for (const t of [
          0, 999, 1200, 2200, 3000, 3999, 4000, 4099, 4100, 4299, 4300, 4500,
          4700, 4900, 5099, 5100, 7100, 7500, 8000,
        ]) {
          const f = frame(c, t);
          for (const [i, w] of f.ways.entries()) {
            const final = last.ways[i];
            assert.equal(
              w.requests.length,
              final.requests.filter((r) => r.t <= t).length,
            );
            assert.equal(
              w.bytes,
              final.requests
                .filter((r) => r.done <= t)
                .reduce((a, r) => a + r.bytes, 0),
            );
            assert.equal(
              w.correct,
              final.decisions.filter((d) => d.at <= t && d.correct).length,
            );
            paths++;
          }
        }
      }
assert.equal(cases, 162);
assert.equal(paths, 12312);
console.log(
  cases +
    " ChangePass configurations, " +
    paths +
    " time and method checks passed",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 370, 371, 390, 411, 560, 561, 860, 861, 1000, 1001, 1280,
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
          const markers = [...document.querySelectorAll(".marks span")].map(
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
              "changepass-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const totals = () =>
        page
          .locator(".row>span b")
          .evaluateAll((xs) => xs.map((x) => Number(x.textContent)));
      const expect = async (opts) =>
        assert.deepEqual(
          await totals(),
          summary(run(opts)).flat(),
          width + "px " + JSON.stringify(opts),
        );
      const select = async (k, v) => at(k).selectOption(String(v));
      const scrub = async (t) =>
        at("time").evaluate((el, t) => {
          el.value = String(t);
          el.dispatchEvent(new Event("input", { bubbles: true }));
        }, t);
      const empty = Array(20).fill(0);
      assert.deepEqual(await totals(), empty);
      assert.equal(await at("cells").locator("button").count(), 64);
      assert.equal(await at("item5").getAttribute("aria-pressed"), "true");
      await preview("start");
      await at("instant").press("Enter");
      await expect({});
      assert.match(await content("count"), /8개 표시/);
      assert.match(await content("why"), /돌아와도/);
      assert.match(await at("item5").getAttribute("aria-label"), /원복/);
      assert.equal(await at("cells").locator(".hit,.back").count(), 8);
      await preview("sparse");
      await at("item5").press("ArrowRight");
      assert.equal(await at("item6").getAttribute("aria-pressed"), "true");
      await at("item6").press("ArrowDown");
      assert.match(await content("prices"), /품절/);
      await at("item14").press("End");
      assert.equal(await at("item64").getAttribute("aria-pressed"), "true");
      await at("item64").press("Home");
      assert.equal(await at("item1").getAttribute("aria-pressed"), "true");
      await select("watch", 1);
      await expect({ watch: 1 });
      await click("item5");
      assert.match(await content("watchTag"), /관심 밖/);
      await select("watch", 8);
      await expect({ watch: 8 });
      await preview("eight");
      await select("watch", 64);
      await select("scene", "flat");
      await expect({ scene: "flat" });
      await select("scene", "full");
      await expect({ scene: "full" });
      assert.match(await content("point"), /요청만 늘어/);
      await select("scene", "blind");
      await expect({ scene: "blind" });
      assert.match(await content("point"), /일치해도/);
      assert.equal(await at("cells").locator(".skip").count(), 3);
      await click("item3");
      assert.match(await content("why"), /놓쳤/);
      await preview("blind");
      await select("scene", "lag");
      await expect({ scene: "lag" });
      assert.match(await content("sheet"), /표 3판 · 별도 확인 4판/);
      await select("scene", "missing");
      await expect({ scene: "missing" });
      assert.match(await content("count"), /응답 없음/);
      await select("fallback", "hold");
      await expect({ scene: "missing", fallback: "hold" });
      assert.match(await content("summary"), /멈췄/);
      await select("fallback", "cart");
      await select("budget", 1100);
      await expect({ scene: "missing", fallback: "cart", budget: 1100 });
      await fit();
      await select("scene", "sparse");
      await select("budget", 700);
      await expect({ scene: "sparse", budget: 700 });
      await preview("short");
      for (const item of await page.locator("summary").all())
        await item.press("Enter");
      assert.match(await content("facts"), /놓친 적격 상품/);
      await fit();
      for (const item of await page.locator("summary").all())
        await item.press("Enter");
      await select("budget", 3500);
      await at("time").press("Home");
      assert.deepEqual(await totals(), empty);
      await scrub(4100);
      assert.deepEqual(await totals(), summary(run({}, 4100)).flat());
      await at("time").press("ArrowRight");
      assert.deepEqual(await totals(), summary(run({}, 4200)).flat());
      await at("time").press("End");
      await expect({});
      await at("play").press("Space");
      for (const k of ["scene", "watch", "fallback", "budget"])
        assert.ok(await at(k).isDisabled());
      await at("play").press("Enter");
      assert.match(await content("state"), /중단/);
      assert.deepEqual(await totals(), empty);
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
      assert.deepEqual(await totals(), empty);
      await click("play");
      await scrub(2200);
      assert.match(await content("state"), /시점 이동/);
      assert.ok(await at("watch").isEnabled());
      await click("play");
      await click("instant");
      await expect({});
      if (width === 1280) {
        await click("play");
        await page.waitForFunction(
          () =>
            document.getElementById("state").textContent.includes("재생 완료"),
          null,
          { timeout: 12000 },
        );
        assert.equal(await content("sec"), "8.0");
        await expect({});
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
          "OfferWatch-ChangePassTools.zip",
        );
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px changepass interaction checks passed");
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
