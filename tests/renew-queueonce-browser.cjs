"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-queueonce.ko.html"),
  copy = process.env.OW_QUEUEONCE_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { SCENES, TIMES, METHODS, END, simulate, counts } = runInNewContext(
  model + "\n;({SCENES,TIMES,METHODS,END,simulate,counts})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
assert.equal(END, 8000);
assert.equal(METHODS.length, 3);
const valid = [1, 0, 0, 1],
  lost = [0, 0, 0, 1],
  invalid = [0, 0, 1, 1],
  extra = [1, 0, 0, 2];
const cases = {
  before: [lost, valid, extra],
  after: [valid, [1, 1, 0, 1], extra],
  normal: [valid, valid, extra],
  stock: [lost, invalid, [0, 0, 0, 2]],
  price: [lost, invalid, [0, 0, 0, 2]],
  revoke: [lost, lost, lost],
  near: [valid, valid, lost],
  lost: [lost, valid, [0, 0, 0, 2]],
  race: [valid, valid, [0, 0, 1, 2]],
};
assert.deepEqual(Object.keys(SCENES), Object.keys(cases));
for (const key of ["", null, "toString", "__proto__", true, 0, {}])
  assert.throws(() => simulate(key), /invalid/);
for (const t of [-1, 8001, NaN, Infinity, null, 56.5, "400"])
  assert.throws(() => simulate("normal", t), /invalid/);
const score = (w) => clean(Object.values(counts(w)));
let checked = 0;
for (const [key, expected] of Object.entries(cases)) {
  const end = simulate(key);
  assert.deepEqual(clean(end.ways.map(score)), expected, key);
  assert.ok(end.ways.every((w) => w.approved));
  assert.ok(end.ways[2].shows.length <= 1);
  assert.ok(end.ways[2].shows.every((x) => x.t === 4700));
  assert.ok(end.ways[0].shows.every((x) => x.t === 1900));
  const moments = new Set([
    ...Array.from({ length: 81 }, (_, i) => i * 100),
    ...Object.values(TIMES).flatMap((t) => [t - 1, t, t + 499, t + 500]),
  ]);
  for (const t of moments) {
    const f = simulate(key, t);
    assert.equal(f.item.consent, key !== "revoke" || t < 2600);
    assert.equal(
      f.item.stock,
      !((key === "stock" && t >= 2600) || (key === "race" && t >= 4500)),
    );
    assert.equal(f.item.cost, key === "price" && t >= 2600 ? 54000 : 49000);
    assert.equal(f.item.close, key === "near" ? 5000 : 7000);
    for (const [i, w] of f.ways.entries()) {
      const full = end.ways[i];
      assert.deepEqual(clean(w.log), clean(full.log.filter((e) => e.t <= t)));
      assert.deepEqual(
        clean(w.checks),
        clean(full.checks.filter((a) => a <= t)),
      );
      assert.equal(w.approved, t >= 1200);
      assert.equal(
        w.checks.length,
        Number(t >= 400) +
          Number(i === 2 && t >= 3400 && !["revoke", "near"].includes(key)),
      );
      assert.equal(
        w.reserved,
        i === 2 &&
          t >= 4400 &&
          ["before", "after", "normal", "lost", "race"].includes(key),
      );
      if (w.receipt) assert.ok(w.shows.length > 0);
      if (i === 2 && w.shows.length) assert.ok(w.reserved);
      if (i !== 1) assert.ok(w.shows.length <= 1);
      const shown = full.shows.filter((e) => e.t <= t);
      assert.deepEqual(
        clean(w.shows.map((x) => x.t)),
        clean(shown.map((x) => x.t)),
      );
      let eligible = 0,
        bad = 0;
      for (const x of w.shows) {
        const at = simulate(key, x.t).item;
        assert.ok(at.consent);
        assert.ok(x.t + 500 <= at.close);
        assert.equal(x.duration, Math.min(t - x.t, 1000));
        const error = !at.stock ? "품절" : at.cost > 50000 ? "한도 초과" : "";
        assert.equal(x.error, error);
        if (error) bad++;
        else if (x.duration >= 500) eligible = 1;
      }
      assert.deepEqual(score(w), [
        eligible,
        Math.max(0, shown.length - 1),
        bad,
        w.checks.length,
      ]);
      checked++;
    }
  }
}
assert.equal(simulate("after").ways[0].receipt, false);
assert.equal(simulate("after").ways[0].shows.length, 1);
assert.equal(simulate("after", 3600).ways[1].receipt, false);
assert.equal(simulate("lost").ways[2].reserved, true);
assert.equal(simulate("lost").ways[2].receipt, false);
assert.equal(simulate("lost").ways[2].shows.length, 0);
assert.equal(simulate("race", 4200).item.stock, true);
assert.equal(simulate("race", 4700).ways[2].shows[0].error, "품절");
assert.equal(counts(simulate("before", 5199).ways[2]).valid, 0);
assert.equal(counts(simulate("before", 5200).ways[2]).valid, 1);
console.log(checked + " QueueOnce path and exposure checks passed");
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 380, 381, 390, 411, 560, 720, 721, 860, 861, 1280,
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
          const markers = [...document.querySelectorAll("#markers span")].map(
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
              "queueonce-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      const totals = async () =>
        page
          .locator(".number")
          .evaluateAll((xs) => xs.map((x) => Number(x.textContent)));
      const expect = async (key) =>
        assert.deepEqual(await totals(), cases[key].flat(), key + " " + width);
      const scrub = async (t) =>
        at("time").evaluate((el, t) => {
          el.value = String(t);
          el.dispatchEvent(new Event("input", { bubbles: true }));
        }, t);
      const empty = Array(12).fill(0);
      assert.deepEqual(await totals(), empty);
      assert.equal(await at("scene").inputValue(), "before");
      await preview("start");
      await at("instant").press("Enter");
      await expect("before");
      await preview("before");
      await at("next").press("Space");
      assert.equal(await at("scene").inputValue(), "after");
      await expect("after");
      assert.match(await content("way0"), /기록 없음/);
      assert.match(await content("way1"), /2회 표시/);
      assert.match(await content("summary"), /두 번/);
      await preview("after");
      for (const key of Object.keys(cases)) {
        await at("scene").selectOption(key);
        await expect(key);
        assert.equal(
          await content("flag"),
          {
            stock: "품절",
            race: "품절",
            price: "한도 초과",
            revoke: "동의 철회",
          }[key] || "마감",
        );
        assert.equal(
          await content("deadline"),
          key === "near" ? "5초 마감" : "7초 마감",
        );
        if (["near", "lost", "stock"].includes(key)) await preview(key);
        else await fit();
      }
      await click("next");
      assert.equal(await at("scene").inputValue(), "before");
      await at("time").press("Home");
      assert.deepEqual(await totals(), empty);
      await scrub(4700);
      assert.match(await content("way2"), /49,000원/);
      assert.deepEqual((await totals()).slice(-4), [0, 0, 0, 2]);
      await preview("onscreen");
      await scrub(5100);
      assert.deepEqual((await totals()).slice(-4), [0, 0, 0, 2]);
      await at("time").press("ArrowRight");
      assert.deepEqual((await totals()).slice(-4), extra);
      await at("scene").selectOption("price");
      assert.equal(await content("cost"), "54,000원");
      assert.match(await content("way1"), /한도 초과/);
      await scrub(3700);
      assert.match(await content("way1"), /49,000원/);
      assert.equal(await content("cost"), "54,000원");
      await preview("price");
      await at("time").press("End");
      await expect("price");
      await at("scene").selectOption("lost");
      for (const el of await page.locator("summary").all())
        await el.press("Enter");
      assert.match(await content("log2"), /재시도 차단/);
      await fit();
      for (const el of await page.locator("summary").all())
        await el.press("Enter");
      await at("play").press("Space");
      assert.ok(await at("scene").isDisabled());
      assert.ok(await at("next").isDisabled());
      await at("play").press("Enter");
      assert.equal(await content("state"), "중단됨");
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
      assert.equal(await content("state"), "자동 중단");
      assert.deepEqual(await totals(), empty);
      assert.ok(await at("scene").isEnabled());
      await click("play");
      await scrub(1200);
      assert.equal(await content("state"), "시점 살펴보기");
      assert.ok(await at("scene").isEnabled());
      await click("play");
      await click("instant");
      await expect("lost");
      if (width === 1280) {
        await at("scene").selectOption("after");
        await click("play");
        await page.waitForFunction(
          () =>
            document.getElementById("state").textContent === "모의실험 완료",
          null,
          { timeout: 12000 },
        );
        assert.equal(await content("sec"), "8.0");
        assert.ok(await at("scene").isEnabled());
        await expect("after");
        await fit();
      }
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-QueueOnceTools.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px queueonce interaction checks passed");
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
