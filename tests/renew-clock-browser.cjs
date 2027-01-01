"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { Script, runInNewContext } = require("node:vm");

const source = path.resolve(__dirname, "../docs/renew-clock.ko.html");
const copy = process.env.OW_CLOCK_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { readClock, stamp, tag, example, compare, schedule } = runInNewContext(
  model + "\n;({readClock,stamp,tag,example,compare,schedule})",
);
const [raw, offer] = example("basic");
const pair = (mode) =>
  compare(...example(mode).map((s, i) => readClock(s, i ? "j" : "h")));
assert.equal(pair("basic")[0], "add");
assert.equal(pair("add")[0], "ok");
assert.equal(pair("diff")[0], "warn");
const utc = "2026-12-29T19:53:37Z",
  actual = stamp(utc);
assert.equal(readClock(offer, "j").at, actual);
const matched = raw + " " + tag(utc);
assert.equal(readClock(matched, "h").at, actual);
assert.equal(compare(readClock(matched, "h"), readClock(offer, "j"))[0], "ok");
const { fragments, shops } = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/measured/catch-renew-markup.json"),
    "utf8",
  ),
);
let checks = 0;
for (const { steps } of shops)
  for (const step of steps) {
    for (const [, state, [h, j]] of step[2].body) {
      if (!state[3] || !state[4] || !state[6]) continue;
      const price = readClock(fragments[h], "h"),
        end = readClock(fragments[j], "j");
      assert.equal(end.at, state[6] * 1000);
      assert.equal(compare(price, end)[0], "add");
      const both = readClock(fragments[h] + " " + tag(end.value), "h");
      assert.equal(compare(both, end)[0], "ok");
      checks++;
    }
  }
assert.equal(checks, 150);
console.log(
  checks +
    " recorded WooCommerce price/Offer pairs across three time zones passed",
);
const json = (v) =>
  JSON.stringify({
    "@type": "Offer",
    validThrough: v,
    priceValidUntil: "2026-12-30",
    priceSpecification: [{ validThrough: "2030-01-01T12:00:00Z" }],
  });
for (const t of [
  null,
  0,
  [],
  {},
  false,
  "2026-12-30",
  "2026-02-29T23:59:59Z",
  "2026-13-01T01:02:03Z",
  "2026-04-31T00:00:00Z",
  "2026-12-30T04:53:37",
  "2026-12-30T24:00:00Z",
  "2026-12-30T22:35:60Z",
  "2026-12-30T23:59:59-00:00",
  utc + " ",
  "2026-12-30T01:01:01+14:01",
  "2026-12-30T01:35:01+00:60",
  "2026-12-30T01:35:01+15:00",
]) {
  assert.throws(() => stamp(t));
  assert.equal(readClock(json(t), "j").kind, "warn");
}
assert.equal(
  stamp("2024-02-29T23:59:59+14:00"),
  Date.UTC(2024, 1, 29, 9, 59, 59),
);
assert.equal(readClock(json(), "j").kind, "none");
for (const s of [
  "[]",
  '{"@type":"Product"}',
  '{"@type":"Offer","validThrough":"x","valid\\u0054hrough":"' + utc + '"}',
  '{"@type":"Offer","offer":{"a":1,"a":2}}',
  '{"@type":"Offer",}',
  '{"@type":"Offer","x":"' + "₩".repeat(30000) + '"}',
]) {
  assert.equal(readClock(s, "j").kind, "warn");
}
const hostile =
  '<img src="https://unsafe.invalid" onerror="document.body.remove()"><script>throw Error()</script>';
for (const s of [
  raw + raw,
  raw + " " + tag(utc) + tag(utc),
  matched.replace(utc, "2031-01-01T00:00:00Z"),
  raw + " " + tag("2026-12-30"),
  hostile,
  hostile + matched,
  matched + hostile,
  raw + " <!--" + tag(utc) + "-->",
  raw + " ".repeat(68000),
])
  assert.equal(readClock(s, "h").kind, "warn");
const permutations = [
  [0, 1, 2],
  [0, 2, 1],
  [1, 0, 2],
  [1, 2, 0],
  [2, 0, 1],
  [2, 1, 0],
];
let n = 0;
for (let i = 0; i < 4096; i++) {
  const rows = Array.from({ length: 3 }, (_, k) => ({
    id: "ABC"[k],
    left: 1 + ((i >> (k * 4)) & 3),
    cost: 1 + ((i >> (k * 4 + 2)) & 3),
  }));
  for (let b = 1; b <= 4; b++) {
    const [fixed, early, max] = schedule(rows, b);
    // All costs are positive. The optimal subset occurs at the start of some permutation.
    const valid = permutations.map((p) => {
      let time = 0,
        count = 0;
      for (const ix of p) {
        time += rows[ix].cost;
        if (time > b || time >= rows[ix].left) break;
        count++;
      }
      return count;
    });
    assert.equal(Math.max(...valid), max.good);
    assert.ok(fixed.good <= max.good && early.good <= max.good);
    for (const score of [fixed, early, max]) {
      let elapsed = 0;
      for (const step of score.steps) {
        const row = rows.find((r) => r.id === step.id);
        if (step.state === "지남")
          assert.ok(elapsed >= row.left && score === early);
        else elapsed += row.cost;
        assert.equal(step.end, Math.min(elapsed, b));
        assert.equal(step.state === "확인", elapsed < row.left && elapsed <= b);
      }
    }
    n++;
  }
}
console.log(n + " three-product scheduling checks and expiry prechecks passed");
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 450, 451, 670, 671, 820, 821, 1280]) {
      const url = pathToFileURL(copy).href;
      const page = await browser.newPage({
        viewport: { width, height: 880 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const issues = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          issues.push(r.url());
      });
      page.on("pageerror", (e) => issues.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") issues.push(m.text());
      });
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const text = (id) => at(id).textContent();
      const click = (id) => at(id).click();
      const upload = async (s, content) => {
        const [picker] = await Promise.all([
          page.waitForEvent("filechooser"),
          click("open-" + s),
        ]);
        await picker.setFiles({
          name: "비공개." + (s === "h" ? "html" : "json"),
          mimeType: "text/plain",
          buffer: Buffer.from(content),
        });
        await page.waitForFunction(
          (id) =>
            document.getElementById("time-" + id).textContent !== "읽는 중",
          s,
        );
      };
      const fit = async () => {
        const over = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,main,header,section,button,p,code,label,div,summary,h1,h2,h3,span,small,footer",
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
          width + "px overflow " + JSON.stringify(over),
        );
      };
      const capture = async (type) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "clock-" + type + "-" + width + ".png",
            ),
            fullPage: true,
          });
      };
      const counts = () =>
        page.locator(".line > b:last-child").allTextContents();
      assert.match(await text("headline"), /JSON에서만/);
      assert.deepEqual(await counts(), ["2 / 3", "3 / 3", "3 / 3"]);
      await capture("start");
      await click("add");
      assert.match(await text("headline"), /일치/);
      await click("diff");
      assert.match(await text("headline"), /1시간/);
      await click("slow");
      assert.deepEqual(await counts(), ["2 / 3", "1 / 3", "2 / 3"]);
      await capture("slow");
      await click("flip");
      assert.deepEqual(await counts(), ["1 / 3", "1 / 3", "2 / 3"]);
      await at("budget").fill("121");
      assert.equal(await at("budget").getAttribute("aria-invalid"), "true");
      assert.deepEqual(await counts(), []);
      await at("budget").fill("6");
      await at("leftC").fill("4");
      await at("costC").fill("2");
      assert.deepEqual(await counts(), ["3 / 3", "3 / 3", "3 / 3"]);
      await at("h").fill(hostile + raw);
      assert.match(await text("time-h"), /입력 확인/);
      assert.equal(await at("j").inputValue(), "");
      assert.equal(await page.locator("img").count(), 0);
      await upload("h", matched);
      await upload("j", offer);
      assert.match(await text("headline"), /일치/);
      await fit();
      await at("j").fill(json("2026-12-30"));
      assert.match(await text("note-j"), /시간대/);
      await upload("h", Buffer.from([255, 250, 249]));
      assert.match(await text("note-h"), /UTF-8/);
      await upload("j", "a".repeat(65537));
      assert.match(await text("note-j"), /64 KiB/);
      await click("clear");
      assert.equal(await at("h").inputValue(), "");
      assert.equal(await at("j").inputValue(), "");
      await at("h").fill(raw);
      await at("j").fill(offer);
      assert.equal(
        (await text("markup")).trim(),
        tag(JSON.parse(offer).validThrough),
      );
      await click("basic");
      assert.equal(await at("h").inputValue(), "");
      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click("kit"),
        ]);
        assert.equal(file.suggestedFilename(), "OfferWatch-ClockTools.zip");
        const bytes = fs.readFileSync(await file.path());
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(issues, []);
      await page.close();
      console.log(width + "px local expiry and scheduling demo passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
