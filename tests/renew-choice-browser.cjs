"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { Script, runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const source = path.resolve(__dirname, "../docs/renew-choice.ko.html");
const copy = process.env.OW_CHOICE_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
const script = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { simulate, parseFile, example, redacted } = runInNewContext(
  script + "\n;({simulate,parseFile,example,redacted})",
);
const plain = (x) => JSON.parse(JSON.stringify(x));
const demo = plain(example());
const first = { sku: "OW-A", cap: 100000, minimum: 1000, goal: "save" };
for (const [sku, save, back] of [
  ["OW-A", 3, 2],
  ["OW-B", 1, null],
  ["OW-C", null, 2],
  ["OW-D", 3, null],
]) {
  for (const goal of ["save", "return"]) {
    const result = simulate(demo, { ...first, sku, goal });
    assert.deepEqual(plain(result), {
      save,
      return: back,
      selected: goal === "save" ? save : back,
    });
    assert.deepEqual(plain(redacted(result)), {
      save: save !== null,
      return: back !== null,
    });
  }
}
assert.deepEqual(plain(parseFile(JSON.stringify(demo, null, 2))), demo);
assert.deepEqual(plain(simulate(demo.slice(0, 1), first)), {
  save: null,
  return: null,
  selected: null,
});
const reordered = plain(demo);
reordered[1].items.reverse();
assert.deepEqual(plain(simulate(reordered, first)), {
  save: 3,
  return: 2,
  selected: 3,
});
const maxSku = "s".repeat(64);
const many = Array.from({ length: 64 }, (_, i) => ({
  shop: "M".repeat(64),
  zone: "00123",
  at: 253402300799936 + i,
  items: Array.from({ length: 128 }, (_, j) => ({
    sku: j === 1 ? maxSku : "SKU-" + j,
    price: i === 63 ? 1 : 999999999,
    available: j !== 0,
  })),
}));
assert.deepEqual(
  plain(simulate(parseFile(JSON.stringify(many)), { ...first, sku: maxSku })),
  { save: 63, return: 63, selected: 63 },
);
for (const opt of [
  { goal: "SAVE" },
  { cap: 0 },
  { cap: 1000000000 },
  { minimum: 1.1 },
  { minimum: -1 },
  { minimum: 0 },
  { cap: true },
  { minimum: "1000" },
  { sku: "ow-a" },
  { extra: 1 },
])
  assert.throws(() => simulate(demo, { ...first, ...opt }));
for (const alter of [
  (r) => {
    r[0].items[0].available = false;
  },
  (r) => {
    r[0].shop = "bad\n";
  },
  (r) => {
    r[0].zone = "1234";
  },
  (r) => {
    r[1].zone = "12345";
  },
  (r) => {
    r[1].shop = "other";
  },
  (r) => {
    r[1].at = r[0].at;
  },
  (r) => {
    r[1].at = 999;
  },
  (r) => {
    r[3].at = 253402300800000;
  },
  (r) => {
    r[0].at = 0;
  },
  (r) => {
    r[0].at = true;
  },
  (r) => {
    r[0].at = 0.5;
  },
  (r) => {
    r[0].items = [];
  },
  (r) => {
    r[2].items.pop();
  },
  (r) => {
    r[1].extra = 1;
  },
  (r) => {
    r[1].items[1].sku = "ow-b";
  },
  (r) => {
    r.forEach((s) => (s.items[1].sku = "ow-a"));
  },
  (r) => {
    r.forEach((s) => (s.items[1].sku = "_X"));
  },
  (r) => {
    r.forEach((s) => (s.items[1].sku = maxSku + "o"));
  },
  (r) => {
    r[1].items[0].price = 1000000000;
  },
  (r) => {
    r[1].items[1].price = 0;
  },
  (r) => {
    r[1].items[0].available = "yes";
  },
  (r) => {
    r[0].items[0].note = "private";
  },
]) {
  const broken = plain(demo);
  alter(broken);
  assert.throws(() => simulate(broken, first));
}
const raw = JSON.stringify(demo);
for (const file of [
  "[]",
  "{}",
  "null",
  "",
  raw.replace('"at":1000', '"at":2000,"at":1000'),
  raw.replace("100000", "100000.0000000000001"),
  raw.replace("100000", "1e5"),
  raw.replace("OW-A", "<img>"),
  raw.replace("demo", "\\u0064emo"),
  raw + " ".repeat(2 * 1024 * 1024),
  JSON.stringify(many.concat(many[63])),
  JSON.stringify([
    {
      ...many[0],
      items: [...many[0].items, { sku: "Y", price: 1, available: true }],
    },
  ]),
])
  assert.throws(() => parseFile(file));

// Independent state machine. Every continuation includes stock gaps as well as
// above, equal and below cap offers, including repeated qualifying observations.
let checks = 0;
const choices = [98000, 99000, 100000, 101000].flatMap((price) =>
  [true, false].map((available) => ({ sku: "OW-A", price, available })),
);
for (const a of choices)
  for (const b of choices)
    for (const c of choices) {
      const rows = [demo[0].items[0], a, b, c].map((p, i) => ({
        ...demo[i],
        items: [p],
      }));
      for (const cap of [99000, 100000, 101000])
        for (const minimum of [1, 1000, 2000]) {
          let arm = false,
            back = null,
            save = null;
          for (const [
            i,
            {
              items: [p],
            },
          ] of rows.entries()) {
            if (!p.available) {
              arm = false;
              continue;
            }
            if (p.price > cap) {
              arm = true;
              continue;
            }
            if (arm) back ??= i;
            if (i && p.price <= 100000 - minimum) save ??= i;
            arm = false;
          }
          for (const goal of ["save", "return"]) {
            const result = simulate(rows, { ...first, cap, minimum, goal });
            assert.deepEqual(plain(result), {
              save,
              return: back,
              selected: goal === "save" ? save : back,
            });
            checks++;
          }
        }
    }
assert.equal(checks, 9216);
assert.deepEqual(plain(example()), demo);
console.log(
  "Choice data checks passed, including " +
    checks +
    " stock/price/goal combinations",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 385, 386, 390, 600, 601, 820, 821, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 840 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const url = pathToFileURL(copy).href,
        errors = [];
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.setDefaultTimeout(5000);
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const content = (id) => at(id).textContent();
      const fit = async () => {
        const scale = await page
          .locator("#graph text")
          .evaluateAll((labels) => labels.map((el) => el.getBBox().x));
        assert(
          scale.length && scale.every((x) => x >= 0),
          "price labels clipped at " + width + "px",
        );
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "body,main,header,section,details,footer,div,button,label,span,b,small,p,h1,h2,li,fieldset",
            ),
          ]
            .filter(
              (el) => el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 2,
            )
            .map((el) => [
              el.id,
              el.className,
              el.textContent.slice(0, 30),
              el.clientWidth,
              el.scrollWidth,
            ]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const snap = async (name) => {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "choice-" + name + "-" + width + ".png",
            ),
          });
      };
      const download = async (id, filename, expected) => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          at(id).press("Enter"),
        ]);
        assert.equal(file.suggestedFilename(), filename);
        assert.equal(
          fs.readFileSync(await file.path(), "utf8"),
          JSON.stringify(expected) + "\n",
        );
      };
      const upload = async (rows) => {
        const [selector] = await Promise.all([
          page.waitForEvent("filechooser"),
          at("open").press("Enter"),
        ]);
        await selector.setFiles({
          name: "private.json",
          mimeType: "application/json",
          buffer: Buffer.isBuffer(rows)
            ? rows
            : Buffer.from(JSON.stringify(rows)),
        });
      };
      const isDefault = async () => {
        assert.equal(await content("saveAt"), "4차 · 99,000원");
        assert.equal(await content("returnAt"), "3차 · 100,000원");
        assert.equal(await at("step").inputValue(), "4");
        assert.equal(await at("sku").inputValue(), "OW-A");
        assert.equal(await at("save").isChecked(), true);
        assert.equal(await page.locator("#graph circle").count(), 4);
        assert.deepEqual(await page.locator("#graph text").allTextContents(), [
          "105,000원",
          "99,000원",
        ]);
        assert.equal(await at("undo").isDisabled(), true);
        assert.equal(await at("next").isDisabled(), true);
      };
      await isDefault();
      await fit();
      await snap("start");
      await at("back").click();
      assert.equal(await content("delta"), "등록가와 같음");
      await at("step").press("ArrowLeft");
      assert.equal(await content("now"), "2차 · 105,000원");
      await at("save").press("ArrowRight");
      assert.equal(await at("return").isChecked(), true);
      assert.equal(await at("step").inputValue(), "3");
      assert.match(await content("reason"), /절약액은 0원/);
      await at("undo").click();
      assert.equal(await at("step").inputValue(), "2");
      assert.equal(await at("save").isChecked(), true);
      await at("next").click();
      assert.equal(await at("step").inputValue(), "3");
      await at("sku").selectOption("OW-B");
      assert.equal(await content("returnAt"), "후보 없음");
      assert.equal(await content("saveAt"), "2차 · 99,000원");
      await at("minimum").fill("3,000");
      assert.equal(await content("saveAt"), "4차 · 97,000원");
      await at("cap").fill("98,000");
      assert.equal(await content("returnAt"), "3차 · 98,000원");
      for (const value of [
        "0",
        "-1000",
        "1e3",
        "1,00",
        "1000.5",
        "1000000000",
        "",
      ]) {
        await at("cap").fill(value);
        assert.equal(await at("cap").getAttribute("aria-invalid"), "true");
        assert.equal(await at("export").isDisabled(), true);
        assert.equal(await content("returnAt"), "계산 대기");
      }
      await fit();
      await at("reset").click();
      await isDefault();
      await at("sku").selectOption("OW-C");
      assert.equal(await content("saveAt"), "후보 없음");
      await at("return").check();
      assert.match(await content("reason"), /0원/);
      await snap("equal");
      await at("sku").selectOption("OW-D");
      assert.equal(await content("returnAt"), "후보 없음");
      const events = page.locator("#events li button");
      await events.nth(2).press("Enter");
      assert.match(await content("explain"), /품절/);
      assert.equal(await events.nth(2).getAttribute("aria-pressed"), "true");
      await events.first().click();
      assert.equal(await at("back").isDisabled(), true);
      await page.locator("summary").click();
      await fit();

      await upload(many);
      await page.waitForFunction(
        () => document.getElementById("sku").options.length === 128,
      );
      assert.equal(await at("sku").inputValue(), maxSku);
      assert.equal(await page.locator("#sku option:disabled").count(), 1);
      assert.equal(await at("undo").isDisabled(), true);
      assert.equal(await content("saveAt"), "64차 · 1원");
      assert.equal(await content("returnAt"), "후보 없음");
      assert.equal(await events.count(), 64);
      assert.equal(await page.locator("#graph circle").count(), 64);
      assert.deepEqual(await page.locator("#graph text").allTextContents(), [
        "999,999,999원",
        "1원",
      ]);
      assert.match(await events.last().textContent(), /KST/);
      await fit();
      await download("export", "offerwatch-choice.json", {
        save: true,
        return: false,
      });
      await download("sample", "snapshots.json", demo);
      const [kit] = await Promise.all([
        page.waitForEvent("download"),
        at("kit").click(),
      ]);
      assert.equal(kit.suggestedFilename(), "OfferWatch-ChoiceAgent.zip");
      const binary = fs.readFileSync(await kit.path());
      assert.equal(binary.readUInt32LE(0), 0x04034b50);
      assert.deepEqual(
        binary,
        Buffer.from(
          html.match(/const kit =\s*"([A-Za-z0-9+/=]+)"/)[1],
          "base64",
        ),
      );
      await upload(Buffer.from([0xff, 0xff]));
      await at("fileError").waitFor({ state: "visible" });
      assert.match(await content("fileError"), /UTF-8/);
      assert.equal(await at("sku").inputValue(), maxSku);
      assert.equal(await events.count(), 64);
      await upload(demo.slice(0, 1));
      await page.waitForFunction(
        () => document.getElementById("step").disabled,
      );
      assert.equal(await content("fileError"), "");
      assert.equal(await content("saveAt"), "후보 없음");
      assert.equal(await content("returnAt"), "후보 없음");
      assert.match(await content("reason"), /한 장 더/);
      assert.deepEqual(await page.locator("#graph text").allTextContents(), [
        "100,000원",
      ]);
      await fit();
      const none = plain(demo);
      for (const p of none[0].items) p.available = false;
      await upload(none);
      await at("fileError").waitFor({ state: "visible" });
      assert.match(await content("fileError"), /등록할 수 있는 상품/);
      assert.equal(await events.count(), 1);
      await at("reset").click();
      await isDefault();
      await upload(many);
      await page.waitForFunction(
        () => document.getElementById("sku").options.length === 128,
      );
      await page.reload();
      await isDefault();
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width + "px offline goal choice, undo, local JSON and export passed",
      );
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
