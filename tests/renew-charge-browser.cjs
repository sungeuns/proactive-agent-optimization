"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-charge.ko.html");
const copy = process.env.OW_CHARGE_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, run, example, csv } = runInNewContext(
  model + "\n;({parse,run,example,csv})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const methods = ["listed", "recheck", "posted", "both"];
const goals = {
  default: [2, 2, 3, 3],
  adjust: [2, 3, 2, 3],
  stale: [3, 3, 2, 2],
  stock: [2, 2, 2, 2],
};
const text = csv(example());
for (const mode in goals) {
  const rows = example(mode),
    copy = clean(rows);
  assert.deepEqual(
    methods.map((m) => run(rows, m).confirmed),
    goals[mode],
  );
  assert.deepEqual(clean(rows), copy);
  assert.deepEqual(clean(parse(csv(rows))), copy);
}
assert.equal(
  csv(parse("\ufeff" + text.replace(/\n/g, "\r\n").replace("OW-F", '"OW-F"'))),
  text,
);
assert.equal(csv(parse(text.trimEnd())), text);
assert.throws(() => run(example(), "unlisted"));
const hostile = text.replace("OW-F", '<img src="https://invalid.invalid/">');
const wrong = [
  hostile,
  text + "\n",
  text + text,
  text.replace("OW-A", "=1+1"),
  text.replace("OW-B", "ow-a"),
  text.replace("OW-C", "Z".repeat(65)),
  text.replace("OW-B", " "),
  text.replace("unit", "units"),
  text.replace("95000", "95000.0"),
  text.replace("100000", "0"),
  text.replace("95000", "999999999"),
  text.replace("95000", "095000"),
  text.replace("4000", "-1"),
  text.replace(",1,6", ",2,6"),
  text.replace(",1,6", ",1,0"),
  text.replace(",1,6", ",1,86401"),
  text.replace("95000", '"95000'),
  text.replace("sku", "sku,"),
  "z".repeat(65537),
];
for (const s of wrong) assert.throws(() => parse(s));
const long = text
  .replace("OW-A", "W".repeat(64))
  .replace("100000,100000", "999999999,999999999");
assert.equal(csv(parse(long)), long);
function oracle(rows, m) {
  const valid = (r, sum) => sum <= r.cap && r.start - sum >= r.minimum;
  const earlier = (r, l) =>
    r.end_s === l.end_s ? r.sku < l.sku : r.end_s < l.end_s;
  let selected = [],
    checks = 0,
    confirmed = 0,
    revised = 0,
    eligible = 0;
  const pool = new Set(rows);
  const trueTotal = (r) => r.unit + r.shipping + r.actual_fee;
  for (const r of rows)
    eligible += Number(r.available && r.end_s >= 2 && valid(r, trueTotal(r)));
  for (let t = 0; t <= 4; t += 2) {
    let next = null,
      estimate = 0;
    for (const r of pool) {
      const price =
        r.unit +
        r.shipping +
        (["posted", "both"].includes(m) ? r.posted_fee : 0);
      if (r.end_s >= t + 2 && valid(r, price) && (!next || earlier(r, next))) {
        next = r;
        estimate = price;
      }
    }
    selected.push(next?.sku ?? null);
    if (next) {
      checks++;
      pool.delete(next);
      const charged = trueTotal(next);
      if (
        next.available &&
        valid(next, charged) &&
        (charged === estimate || m === "recheck" || m === "both")
      ) {
        confirmed++;
        revised += Number(charged !== estimate);
      }
    }
  }
  return {
    selected,
    checks,
    confirmed,
    revised,
    eligible,
    missed: eligible - confirmed,
    rejected: checks - confirmed,
  };
}
let checked = 0;
for (let i = 0; i < 4096; i++) {
  const rows = clean(example())
    .map((r, k) => ({
      ...r,
      sku: ["a", "Z", "1", "cc"][k],
      end_s: 1 + ((i >> (k * 3)) & 7),
      posted_fee: (i >> (k + 3)) & 1,
      actual_fee: (i >> (k + 6)) & 1,
      available: i % 7 === k ? 0 : 1,
      minimum: 999 + ((i >> (k + 1)) & 1),
    }))
    .reverse();
  for (const m of methods) {
    const { steps, ...score } = clean(run(rows, m));
    assert.deepEqual(
      { ...score, selected: steps.map((s) => s.sku) },
      oracle(rows, m),
    );
    assert.equal(steps.filter((s) => s.ok).length, score.confirmed);
    checked++;
  }
}
console.log(checked + " checks agree with independent cart-slot replay");
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 391, 590, 591, 920, 921, 1024, 1280]) {
      const url = pathToFileURL(copy).href;
      const page = await browser.newPage({
        viewport: { width, height: 880 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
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
      const at = (id) => page.locator("#" + id),
        click = (id) => at(id).click(),
        content = (id) => at(id).textContent();
      const fit = async () => {
        const over = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,ol,li,div,small,b,span,h1,h2,h3,strong,footer",
            ),
          )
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
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const preview = async (type) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "charge-" + type + "-" + width + ".png",
            ),
            fullPage: true,
          });
      };
      const save = async (id, filename) => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click(id),
        ]);
        assert.equal(file.suggestedFilename(), filename);
        return fs.readFileSync(await file.path());
      };
      const upload = async (blob) => {
        const [picker] = await Promise.all([
          page.waitForEvent("filechooser"),
          click("open"),
        ]);
        await picker.setFiles({
          name: "PRIVATE.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(blob),
        });
        await page.waitForFunction(
          () => !document.getElementById("open").disabled,
        );
      };
      const scores = () =>
        page
          .locator(".score")
          .allTextContents()
          .then((xs) => xs.map((v) => Number(v[0])));
      assert.deepEqual(await scores(), goals.default);
      assert.equal(await content("actual"), "99,001원");
      assert.match(await content("lane-listed"), /상한 초과/);
      assert.doesNotMatch(await content("lane-both"), /OW-F/);
      await preview("start");
      await click("adjust");
      assert.deepEqual(await scores(), goals.adjust);
      assert.match(await content("lane-both"), /변경 후 확인/);
      await click("stock");
      assert.deepEqual(await scores(), goals.stock);
      assert.match(await content("lane-both"), /품절/);
      await click("stale");
      assert.deepEqual(await scores(), goals.stale);
      await preview("stale");
      await at("posted_fee").fill("0");
      assert.deepEqual(await scores(), [3, 3, 3, 3]);
      await at("minimum").fill("0");
      assert.equal(await at("save").isDisabled(), true);
      assert.equal(await at("minimum").getAttribute("aria-invalid"), "true");
      assert.deepEqual(await scores(), []);
      await at("minimum").fill("1000");
      await at("end_s").fill("1");
      assert.deepEqual(await scores(), [2, 2, 2, 2]);
      await at("end_s").fill("86400");
      assert.deepEqual(await scores(), [3, 3, 3, 3]);
      await page.locator("#more summary").click();
      await at("available").selectOption("0");
      assert.deepEqual(await scores(), [2, 2, 2, 2]);
      await at("sku").selectOption("1");
      await at("unit").fill("95000");
      assert.deepEqual(await scores(), [3, 3, 3, 3]);
      await upload(long);
      assert.equal(await content("source"), "내 CSV");
      assert.equal(await at("start").inputValue(), "999999999");
      await fit();
      const uploaded = await save("save", "offerwatch-charges.csv");
      assert.equal(uploaded.toString(), long);
      assert.equal((await save("sample", "example.csv")).toString(), text);
      for (const bad of [hostile, Buffer.from([255, 254]), "a".repeat(65537)]) {
        await upload(bad);
        assert.match(await content("notice"), /이전 조건/);
        assert.equal(await at("start").inputValue(), "999999999");
        assert.equal(await page.locator("img").count(), 0);
      }
      await upload(text);
      assert.equal(await content("notice"), "");
      assert.deepEqual(await scores(), goals.default);
      await click("default");
      assert.equal(await at("sku").inputValue(), "3");
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-ChargeTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px charge comparisons, CSV roundtrip and rejection checks passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
