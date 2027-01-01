"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { Script, runInNewContext } = require("node:vm");
const read = (name) =>
  fs.readFileSync(path.resolve(__dirname, "..", name), "utf8");
const src = path.resolve(__dirname, "../docs/renew-rulefeed.ko.html");
const copy = process.env.OW_RULEFEED_COPY || src;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(src, "utf8"));
assert.match(
  html,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
const scripts = Array.from(
  html.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g),
);
assert.equal(scripts.length, 3);
const engine = scripts[0][2];
assert.equal(
  engine.replace(/^      /gm, "").trim(),
  read("tools/offerwatch_renew_rulefeed.js").trim(),
);
new Script(engine + "\n" + scripts[2][2]);
const feed = runInNewContext(engine + "\nRuleFeed", {
  TextEncoder,
  TextDecoder,
  Uint8Array,
});
const sample = JSON.parse(scripts[1][2]);
const capture = JSON.parse(
  read("results/measured/catch-renew-rulefeed-exports.json"),
);
const { product, other, before, after, large } = capture;
assert.deepEqual(sample, { product, before, after, large });
const pair = [before, after];
const opts = {
  product,
  count: 2,
  offset: 540,
  times: [1956441600000, 1956445200000],
};
const expected = feed.prepare(pair, opts, true);
assert.doesNotMatch(
  expected,
  /두 개|Local window|cart_label|discount_type|priority|%/,
);
assert.throws(() => feed.prepare(pair, opts, false), /approval/);
const report = (texts, overrides = {}) =>
  feed.analyze(texts, { ...opts, ...overrides });
assert.deepEqual(
  Array.from(report(pair).stats, (s) => s.counts.approved),
  [7, 4],
);
assert.deepEqual(
  Array.from(report(pair, { product: other }).stats, (s) => s.counts.approved),
  [1, 2],
);
assert.deepEqual(
  Array.from(report(pair, { count: 3 }).stats, (s) => s.counts.approved),
  [0, 1],
);
assert.equal(report([large]).events.length, 120);
assert.equal(expected.split("\n").length, 3);
console.log(
  "RuleFeed embedded engine and native samples match the local files.",
);
const widths = [
  320, 335, 360, 375, 390, 414, 480, 519, 520, 521, 580, 640, 768, 799, 800,
  801, 830, 922, 1024, 1160, 1280,
];

async function run() {
  const browser = await require("playwright").chromium.launch({
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
    args: ["--disable-gpu"],
  });
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: true,
      locale: "ko-KR",
      timezoneId: "America/New_York",
    });
    page.setDefaultTimeout(5000);
    const seen = [],
      errors = [],
      saved = [];
    const url = pathToFileURL(copy).href;
    page.on("request", (r) => seen.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("download", (d) => saved.push(d.suggestedFilename()));
    await page.goto(url);
    const at = (id) => page.locator("#" + id);
    const text = (id) => at(id).textContent();
    const fill = (id, value) => at(id).fill(String(value));
    const mode = (name) => page.locator('[data-mode="' + name + '"]');
    const view = (name) => page.locator('[data-view="' + name + '"]');
    const wait = (id, value) =>
      page.waitForFunction(
        ([id, v]) => document.getElementById(id).textContent.includes(v),
        [id, value],
      );
    const items = () => page.locator("#rows .item").count();
    const locked = async (disabled = true) => {
      assert.equal(await at("save").isDisabled(), true);
      assert.equal(await at("approve").isChecked(), false);
      assert.equal(await at("approve").isDisabled(), disabled);
    };
    const approve = async () => {
      await locked(false);
      await at("approve").press("Space");
      assert.ok(await at("save").isEnabled());
    };
    async function download(want) {
      await approve();
      const [d] = await Promise.all([
        page.waitForEvent("download"),
        at("save").press("Enter"),
      ]);
      assert.equal(d.suggestedFilename(), "OfferWatch-Item.jsonl");
      assert.equal(await d.failure(), null);
      const got = fs.readFileSync(await d.path(), "utf8");
      assert.equal(got, want);
      await d.delete();
      await locked(false);
    }
    const upload = (key, data, name = "private-test.csv") =>
      at(key).setInputFiles(
        data === null
          ? []
          : { name, mimeType: "text/csv", buffer: Buffer.from(data) },
      );
    async function fit(width, label) {
      const issues = await page.evaluate(() =>
        Array.from(
          document.querySelectorAll(
            "html,body,header,main,section,p,button,label,article,code,pre,div,small,b,span,h1,h2,h3,strong,footer,details,summary,select,aside,nav,output",
          ),
        )
          .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
          .map((e) => [
            e.tagName,
            e.id,
            e.className,
            e.scrollWidth,
            e.clientWidth,
          ]),
      );
      assert.deepEqual(
        issues,
        [],
        width + " " + label + " " + JSON.stringify(issues),
      );
    }
    async function layouts(label) {
      for (const width of widths) {
        await page.setViewportSize({ width, height: 900 });
        await fit(width, label);
        if (
          label === "pair" &&
          [320, 1280].includes(width) &&
          process.env.OW_PREVIEW
        ) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "rulefeed-" + width + ".png",
            ),
          });
        }
      }
    }

    assert.equal(await text("result"), "일정 7건 → 4건");
    assert.equal(
      await text("caption"),
      "추가 1건 · 제외 4건 · 시간 변경 1건 · 할인율 변경 1건 · 유지 1건",
    );
    assert.equal(await at("sku").inputValue(), String(product));
    assert.equal(await at("count").inputValue(), "2");
    assert.equal(await at("zone").inputValue(), "540");
    assert.equal(await mode("pair").getAttribute("aria-pressed"), "true");
    assert.equal(await items(), 8);
    assert.match(await text("rows"), /2032-01-01 09:00:00 ~ 09:10:00/);
    assert.match(await text("rows"), /10% → 15%/);
    assert.match(await text("rows"), /14:30:00.*이전.*14:00:00/s);
    await locked(false);
    await layouts("pair");
    await view("live").press("Enter");
    assert.equal(await items(), 4);
    assert.equal(await page.locator("#rows .left").count(), 0);
    await view("left").click();
    assert.equal(await page.locator("#rows .left").count(), 4);
    assert.equal(await items(), 4);
    // A screen filter must not silently narrow the exported schedule.
    await download(expected);
    await approve();
    await fill("count", 3);
    await locked(false);
    assert.equal(await text("result"), "일정 0건 → 1건");
    assert.equal(await view("all").getAttribute("aria-pressed"), "true");
    await fill("count", 2);
    await approve();
    await fill("sku", other);
    await locked(false);
    assert.equal(await text("result"), "일정 1건 → 2건");
    await approve();
    await at("zone").selectOption("0");
    await locked(false);
    await fill("sku", product);
    await download(feed.prepare(pair, { ...opts, offset: 0 }, true));
    for (const value of ["", 0, "01", "1e2", "2147483648"]) {
      await fill("sku", value);
      await locked();
      assert.equal(await items(), 0);
      assert.match(await text("caption"), /상품 번호/);
    }
    await fill("sku", product);
    await fill("count", "");
    await locked();
    assert.match(await text("caption"), /수량/);
    await fill("count", 99);
    await locked();
    assert.match(await text("alert"), /후보가 없습니다/);
    await fill("count", 2);
    await approve();
    await mode("many").click();
    await locked(false);
    assert.equal(await items(), 120);
    assert.match(await text("caption"), /123행/);
    await at("rows").press("End");
    await page.waitForFunction(() => {
      const rows = document.getElementById("rows");
      return (
        rows.scrollTop > 0 &&
        rows.scrollHeight - rows.clientHeight - rows.scrollTop < 2
      );
    });
    assert.equal(await page.locator("#rows .num").last().textContent(), "R120");
    await page.locator("#explain summary").click();
    await layouts("many");
    await approve();
    await mode("local").click();
    await locked();
    assert.equal(await items(), 0);
    assert.equal(await at("sku").inputValue(), "");
    assert.equal(await at("zone").inputValue(), "");
    await upload("prior", before);
    await locked();
    assert.ok(await at("priorDate").isVisible());
    await upload("current", after);
    await wait("caption", "상품 번호");
    await locked();
    await fill("sku", product);
    await locked();
    assert.match(await text("caption"), /시차/);
    await at("zone").selectOption("540");
    await wait("result", "7건 → 4건");
    const priorTime = "2031-12-31T00:00:05",
      currentTime = "2031-12-31T01:00:17";
    await fill("currentTime", currentTime);
    await fill("priorTime", "");
    await locked();
    await fill("priorTime", currentTime);
    await locked();
    assert.match(await text("alert"), /순서/);
    await fill("priorTime", priorTime);
    await approve();
    await fill("currentTime", priorTime);
    await locked();
    await fill("currentTime", currentTime);
    await approve();
    await fill("priorTime", "2031-12-31T02:00");
    await locked();
    await fill("priorTime", priorTime);
    await page.locator("#explain summary").click();
    await page.locator(".foot summary").click();
    assert.match(await text("breakdown"), /현재 13행 중 비활성 4/);
    await layouts("files");
    await page.setViewportSize({ width: 320, height: 880 });
    const times = [priorTime, currentTime].map((s) => Date.parse(s + "Z"));
    await download(feed.prepare(pair, { ...opts, times }, true));
    await approve();
    await upload("prior", null);
    await wait("result", "일정 4건");
    await locked(false);
    assert.ok(await at("priorDate").isHidden());
    await download(
      feed.prepare([after], { ...opts, times: times.slice(1) }, true),
    );

    const secret = after.replace(
      "Local window 5",
      "<img src=x onerror=private-test> 비공개행사",
    );
    assert.notEqual(secret, after);
    await upload("current", secret);
    await wait("result", "일정 4건");
    assert.doesNotMatch(
      await page.locator("body").innerText(),
      /private-test|비공개행사|Local window|두 개,|오전/,
    );
    assert.equal(await page.locator("img").count(), 0);
    for (const [bad, reason] of [
      [Buffer.from([0xc3, 0x28]), "UTF-8"],
      ["", "UTF-8"],
      [Buffer.alloc(2097153), "UTF-8"],
      [after.replace(/^id,/, "Id,"), "열 이름"],
      [after.slice(0, -1), "끝까지"],
      [after + after.split("\n")[1] + "\n", "중복"],
    ]) {
      await approve();
      await upload("current", bad);
      await wait("caption", reason);
      await locked();
      assert.equal(await items(), 0);
      assert.equal(await text("breakdown"), "");
      await upload("current", after);
      await wait("result", "일정 4건");
    }

    // Keep the old prior file read pending during a replacement and during a
    // mode switch. A late success or failure cannot overwrite newer results.
    await page.evaluate(() => {
      const load = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        if (this.name !== "slow.csv") return load.call(this);
        const file = this;
        return new Promise((resolve, reject) => {
          window.finishOld = async (fail) => {
            if (fail) reject(new Error("old file"));
            else resolve(await load.call(file));
            await new Promise((done) =>
              requestAnimationFrame(() => requestAnimationFrame(done)),
            );
          };
        });
      };
    });
    await approve();
    await upload("prior", before, "slow.csv");
    await locked();
    assert.equal(await items(), 0);
    await upload("prior", after);
    await wait("result", "일정 4건 → 4건");
    await fill("priorTime", "2000-01-01T01:02:03");
    await approve();
    await page.evaluate(() => window.finishOld(false));
    assert.equal(await text("result"), "일정 4건 → 4건");
    assert.equal(await items(), 4);
    assert.ok(await at("save").isEnabled());
    await upload("prior", before, "slow.csv");
    await locked();
    await mode("many").click();
    await page.evaluate(() => window.finishOld(true));
    assert.equal(await items(), 120);
    assert.equal(await at("current").inputValue(), "");
    assert.equal(await at("prior").inputValue(), "");
    await locked(false);
    assert.deepEqual(saved, Array(4).fill("OfferWatch-Item.jsonl"));
    assert.deepEqual(errors, []);
    assert.deepEqual(seen, [url]);
    console.log(
      "RuleFeed Chromium " +
        browser.version() +
        " · " +
        widths.length +
        " widths × 3 layouts · four byte-exact local downloads · stale reads rejected · no outbound requests",
    );
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
