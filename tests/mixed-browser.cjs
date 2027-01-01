"use strict";
const { chromium } = require("playwright"),
  assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const { fixture, input } = require("../optional/mixed_live.cjs");
const url = pathToFileURL(path.resolve(__dirname, "../docs/aisle.ko.html")).href;
const woo = require("../results/mixed-feed.json").trials[0].phases.before;
const t = 1800000000;
const file = (kind, source) => ({
  name: "products." + kind,
  mimeType: "application/octet-stream",
  buffer: Buffer.from(source),
});
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [1280, 360, 800]) {
      const p = await browser.newPage({
        viewport: { width, height: 960 },
        offline: true,
        serviceWorkers: "block",
        timezoneId: "Asia/Seoul",
      });
      p.setDefaultTimeout(5000);
      const errors = [],
        net = [];
      p.on("pageerror", (e) => {
        errors.push(e.message);
        console.error(e.message);
      });
      p.on("request", (r) => net.push(r.url()));
      await p.clock.install({ time: new Date(t * 1000) });
      await p.clock.setFixedTime(new Date(t * 1000));
      await p.goto(url + "#mixed");
      const fit = async () =>
        assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const count = async (n) => {
        await p.waitForSelector("#mxRows tr");
        assert.equal(await p.textContent("#mxReady"), n + "개");
      };
      await count(3);
      await fit();
      assert.equal(await p.textContent("#mxHeld"), "4개");
      assert.deepEqual(await p.locator("#mxMethods tr").allTextContents(), [
        "첫날 우선2·8일째3개0개",
        "예고 보존3·9일째3개3개",
        "두 경우 합산3·9일째3개3개",
      ]);
      if (width === 1280 && process.argv.includes("--preview"))
        await p.screenshot({ path: "artifacts/OfferWatch-mixed.ko.png", fullPage: true });
      await p.selectOption("#mxBudget", "1");
      assert.match(await p.textContent("#mxInsight"), /2개/);
      await p.click("#mxOwn");
      assert.ok(await p.isHidden("#mxReview"));
      await p.fill("#mxStore", "test");
      await p.fill("#mxEdition", "withfee");
      const load = async (kind, source) => {
        await p.setInputFiles("#mxFile", file(kind, source));
        assert.ok(await p.isDisabled("#mxSave"));
        await p.click("#mxRead");
        await p.waitForFunction(
          () =>
            document.getElementById("mxStatus").textContent ||
            !document.getElementById("mxReview").hidden,
        );
      };
      const save = async () => {
        await p.check("#mxApprove");
        assert.ok(await p.isDisabled("#mxSave"));
        await p.check("#mxHold");
        assert.ok(await p.isEnabled("#mxSave"));
        const [d] = await Promise.all([p.waitForEvent("download"), p.click("#mxSave")]);
        return fs.readFileSync(await d.path(), "utf8");
      };
      const sources = fixture("A", true),
        expected = input("A", true);
      for (const [kind, source] of Object.entries(sources)) {
        await load(kind, source);
        assert.equal(await p.textContent("#mxStatus"), "");
        await count(4);
        assert.equal(await p.textContent("#mxHeld"), "3개");
        assert.doesNotMatch(await p.textContent("#mxRows"), /A2|AX|AY|Local Item/);
        await fit();
        assert.equal(await save(), expected.text);
      }
      await p.fill("#mxEdition", "new");
      assert.ok(await p.isHidden("#mxReview"));
      assert.ok(await p.isDisabled("#mxSave"));
      const plain = sources.xml
        .replaceAll("<g:feed_label>KR</g:feed_label>", "")
        .replaceAll("<g:content_language>ko</g:content_language>", "");
      await load("xml", plain.replace("<item>", "<item><g:pause>all</g:pause>"));
      await count(3);
      assert.match(await p.textContent("#mxRows"), /노출 중지/);
      await load("xml", plain);
      await count(4);
      await p.check("#mxApprove");
      await p.check("#mxHold");
      assert.ok(await p.isEnabled("#mxSave"));
      await p.clock.setFixedTime(new Date((t + 3601) * 1000));
      await p.clock.fastForward(3601000);
      assert.ok(await p.isHidden("#mxReview"));
      assert.ok(await p.isDisabled("#mxSave"));
      const broken = [
        plain.replace("http://base.google.com/ns/1.0", "https://not.invalid"),
        plain.replace(
          "<item>",
          "<item><wrapper><g:disclosure_date>2099-01-01T00:00:00Z</g:disclosure_date></wrapper>",
        ),
        plain.replace("<item>", "<item><g:id>extra</g:id>"),
        '<!DOCTYPE rss [<!ENTITY sender SYSTEM "https://bad.invalid/">]>' + plain,
        '<?xml-stylesheet href="https://bad.invalid/"?>' + plain,
        plain.replace("<channel>", '<channel><link rel="next">https://bad.invalid</link>'),
      ];
      for (const s of broken) {
        await load("xml", s);
        assert.ok(await p.isHidden("#mxReview"));
        assert.ok(await p.textContent("#mxStatus"));
      }
      await load("csv", Buffer.from([0x80, 0x61]));
      assert.ok(await p.isHidden("#mxReview"));
      await load("json", Buffer.alloc(4 * 1024 * 1024 + 1));
      assert.ok(await p.isHidden("#mxReview"));
      await p.clock.setFixedTime(new Date(woo.at * 1000));
      await p.selectOption("#mxIdentity", "woo");
      await p.fill("#mxLanguage", "en");
      await p.fill("#mxOrigin", "https://offerwatch.invalid");
      await p.setInputFiles("#mxSaved", file("json", JSON.stringify(woo.admin)));
      await load("json", JSON.stringify({ products: woo.products }));
      await count(3);
      await fit();
      assert.equal(await p.textContent("#mxHeld"), "11개");
      const out = await save();
      assert.deepEqual(
        JSON.parse(out).windows.map((w) => w[0]),
        [5, 6, 7].map(
          (n) => woo.admin.find((x) => x.id === Number(woo.products[n - 1].offerId.slice(4))).sku,
        ),
      );
      assert.doesNotMatch(out, /gla_|https:|admin|price|password|title/);
      await p.click("#whenTab");
      await p.waitForSelector("#when");
      assert.equal(await p.inputValue("#mxSaved"), "");
      assert.equal(await p.inputValue("#mxFile"), "");
      assert.equal(await p.textContent("#mxRows"), "");
      await p.click("#mixedTab");
      await count(3);
      await p.click("#mxOwn");
      await p.fill("#mxStore", "reset");
      await p.click("#mxClear");
      assert.equal(await p.inputValue("#mxStore"), "");
      assert.deepEqual(errors, []);
      assert.deepEqual(
        net.map((x) => x.split("#")[0]),
        [url],
      );
      console.log(width, "mixed feed, privacy, expiry, downloads and WooCommerce checks passed");
      await p.close();
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
