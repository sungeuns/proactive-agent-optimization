"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-warmquote.ko.html"),
  copy = process.env.OW_WARMQUOTE_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { BASE, HEADER, SAMPLE, CART_US, compare, parse } = runInNewContext(
  model + "\n;({BASE,HEADER,SAMPLE,CART_US,compare,parse})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
function result(name, sha) {
  const bytes = fs.readFileSync(
    path.resolve(__dirname, "../results/measured/catch-renew-" + name),
  );
  assert.equal(createHash("sha256").update(bytes).digest("hex"), sha);
  return JSON.parse(bytes);
}
const measured = result(
  "quotepulse-load.json",
  "e3f5b37c76931bbfe233be2323b80423acd575c791c1389f06e91d6b38269014",
);
const parts = measured.flatMap((store) => store.rows.flat());
const times = parts.flatMap((p) => p.individual.map((row) => row[0]));
const individualNs = times.reduce((a, b) => a + b, 0);
const sharedNs = parts.reduce((n, p) => n + p.shared.ns[3], 0);
assert.equal(times.length, 2048);
assert.equal(parts.length, 64);
assert.equal(CART_US, Math.round(individualNs / times.length / 1000));
assert.equal((individualNs / 2e9).toFixed(2), "19.44");
assert.equal((sharedNs / 8e9).toFixed(2), "0.15");
assert.equal(((individualNs * 4) / sharedNs).toFixed(2), "129.58");
assert.match(html, /129\.58배/);
const { weekly, weekly_item } = result(
  "warmquote-demand.json",
  "72437da5e554182061f0c16672d0fd801335579412d9a57f07703cd6b0d09a96",
);
const demand = JSON.parse(
  html.match(
    /<script id="demand" type="application\/json">([\s\S]*?)<\/script>/,
  )[1],
);
assert.deepEqual(demand, { weekly, weekly_item });
assert.deepEqual(clean(BASE), {
  requests: 128,
  groups: 16,
  private: 0,
  cache: 0,
  overhead: 0,
});
assert.equal(HEADER, "period,requests,groups,private");
const csv = (s) => HEADER + "\n" + s;
const example = parse(SAMPLE);
assert.deepEqual(
  clean(parse("\uFEFF" + SAMPLE.replaceAll("\n", "\r\n"))),
  clean(example),
);
assert.deepEqual(clean(parse(SAMPLE.trimEnd())), clean(example));
assert.equal(parse(csv("1,1,0,1\r\n7,1000000,999999,1\n")).length, 2);
const pack = (n, g, p = 0, period = 1) => ({
  period,
  requests: n,
  groups: g,
  private: p,
});
const sizes = ["individual", "current", "best", "shared", "verified"];
function carts(r) {
  return sizes.map((k) => r[k].carts);
}
const one = (g, p = 0, n = 128) => [pack(n, g, p)];
assert.deepEqual(carts(compare(one(1))), [128, 128, 1, 1, 2]);
assert.deepEqual(carts(compare(one(16))), [128, 128, 16, 16, 32]);
assert.deepEqual(carts(compare(one(16, 16), 50)), [128, 80, 32, 32, 48]);
assert.deepEqual(carts(compare(one(16, 16), 100)), [128, 32, 32, 32, 48]);
assert.deepEqual(
  carts(compare(one(0, 128), 100, 1000)),
  [128, 128, 128, 128, 128],
);
assert.equal(compare(one(0, 128), 0, 1000).verified.us, 128 * CART_US);
assert.deepEqual(
  carts(compare([pack(2, 1), pack(2, 1, 0, 2)], 50)),
  [4, 4, 2, 2, 4],
);
assert.deepEqual(carts(compare(weekly)), [8250, 8250, 8233, 8233, 16466]);
assert.deepEqual(
  carts(compare(weekly_item)),
  [177009, 177009, 99522, 99522, 199044],
);
assert.deepEqual(carts(compare(example)), [202, 202, 38, 38, 62]);
for (const [g, rate] of [
  [1, "128.00"],
  [2, "64.00"],
  [13, "9.85"],
  [16, "8.00"],
  [128, "1.00"],
]) {
  const r = compare(one(g));
  assert.equal((r.current.us / r.shared.us).toFixed(2), rate);
}
for (const bad of [
  null,
  0,
  [],
  {},
  HEADER,
  "",
  "\uFEFF\uFEFF" + SAMPLE,
  SAMPLE + "\n",
  SAMPLE.replace("groups", "id"),
  SAMPLE.replace("private", "private,identifiers"),
  "1".repeat(1048577),
  ...[
    "0,1,1,0",
    "1000001,1,1,0",
    "1,1,1,1",
    "1,1,0,2",
    "1,1,0,0",
    "1,1,2,0",
    "1,0,0,0",
    "1,1000001,1,0",
    "1,1,1,0\n1,1,1,0",
    "3,1,1,0\n2,1,1,0",
    "1,1,1,0\n\n2,1,1,0",
    "1,1,1,0\r",
    "1,1,1,0,",
    "1,1,1",
    "1,1,,0",
    "1,1, 1,0",
    "1,1,01,0",
    '1,1,"1",0',
    "1,1,1e0,0",
    "1,1,1.0,0",
    "1,1,-1,0",
    "1,1,1,+0",
    "1,1,1,0\t",
    "1,<img>,1,0",
  ].map(csv),
])
  assert.throws(() => parse(bad));
for (const args of [
  [one(1), -1],
  [one(1), 101],
  [one(1), false],
  [one(1), 0, 1001],
  [one(1), 0, -1],
  [one(1), 0, 1.1],
  [[]],
  [[{ ...pack(1, 1), id: 1 }]],
])
  assert.throws(() => compare(...args));
const maxText = csv(
  Array.from({ length: 4096 }, (_, i) => i + 1 + ",1000000,1000000,0").join(
    "\n",
  ),
);
const maximum = parse(maxText),
  largest = compare(maximum, 100, 1000);
assert.equal(largest.verified.us, 4096 * 1000000 * (1000000 + 2 * CART_US));
assert.ok(Number.isSafeInteger(largest.verified.us));
assert.throws(() => parse(maxText + "\n4097,1,1,0"));
let checks = 0;
function check(rows, h, t) {
  const r = compare(rows, h, t);
  // Work in integer microseconds. Compute each period's remaining public
  // duplicates via the complementary share, rounded upward.
  const n = rows.reduce((a, x) => a + x.requests, 0),
    p = rows.reduce((a, x) => a + x.private, 0),
    g = rows.reduce((a, x) => a + x.groups, 0);
  const remaining = rows.reduce(
    (a, x) =>
      a + Math.ceil(((x.requests - x.private - x.groups) * (100 - h)) / 100),
    0,
  );
  const counts = [n, p + g + remaining, p + g, p + g, p + 2 * g];
  assert.deepEqual(carts(r), counts);
  assert.deepEqual(
    [r.periods, r.requests, r.groups, r.private, r.cache, r.overhead],
    [rows.length, n, g, p, h, t],
  );
  for (const [i, k] of sizes.entries()) {
    const want =
      BigInt(counts[i]) * 18980n +
      (i >= 3 ? BigInt(g) * BigInt(t) * 1000n : 0n);
    assert.equal(BigInt(r[k].us), want);
  }
  checks++;
}
for (let n = 1; n <= 16; n++)
  for (let p = 0; p <= n; p++)
    for (let g = Number(n !== p); g <= n - p; g++)
      for (const cache of [0, 1, 29, 50, 99, 100])
        for (const overhead of [0, 19, 1000])
          check([pack(n, g, p)], cache, overhead);
for (const h of [0, 10, 50, 87, 99, 100])
  for (const t of [0, 1, 500, 1000])
    for (const d of [weekly, weekly_item, example, maximum]) check(d, h, t);
console.log(
  "WarmQuote " +
    checks +
    " independent count and time comparisons, 2048 carts and 22-week datasets verified",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 335, 350, 351, 375, 390, 420, 470, 471, 590, 690, 775, 776, 820, 920,
      970, 971, 1070, 1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [];
      page.setDefaultTimeout(4000);
      page.on("request", (r) => {
        if (r.url() !== url) errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (id) => page.locator("#" + id),
        content = (id) => at(id).textContent(),
        click = (id) => at(id).click(),
        fill = (id, text) => at(id).fill(String(text));
      const preset = (i) => at("presets").locator("button").nth(i).click();
      const report = async (r) => {
        assert.ok(await at("warning").isHidden());
        const displayed = await at("bars")
          .locator(".key span")
          .evaluateAll((items) =>
            items.map((s) =>
              Number(s.textContent.split("회")[0].replaceAll(",", "")),
            ),
          );
        assert.deepEqual(displayed, carts(r));
        const bars = await at("bars")
          .locator("i")
          .evaluateAll((items) => items.map((x) => parseFloat(x.style.width)));
        const high = Math.max(...sizes.map((k) => r[k].us));
        for (const [i, k] of sizes.entries())
          assert.ok(Math.abs(bars[i] - (r[k].us / high) * 100) < 0.001);
      };
      const fit = async (label) => {
        const issue = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,pre,div,small,b,span,h1,h2,h3,strong,footer,details,summary,dl,dd,dt,table,th,td,aside,nav,output",
            ),
          )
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
            ]),
        );
        assert.deepEqual(
          issue,
          [],
          width + "px overflow " + JSON.stringify(issue),
        );
        if (
          label &&
          process.env.OW_PREVIEW &&
          [320, 390, 1280].includes(width)
        ) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "warmquote-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };
      await report(compare(one(16)));
      assert.equal(await content("ratio"), "8배");
      assert.match(await content("takeaway"), /87\.5%/);
      assert.match(await content("breakEven"), /132ms/);
      assert.match(await content("headline"), /112회/);
      await fit("start");
      await preset(0);
      assert.equal(await content("ratio"), "128배");
      await preset(1);
      assert.equal(await content("ratio"), "64배");
      await preset(2);
      assert.equal(await content("ratio"), "9.85배");
      await at("cache").press("End");
      await report(compare(one(13), 100));
      assert.equal(await content("ratio"), "1배");
      await fill("overhead", "1000");
      await report(compare(one(13), 100, 1000));
      await preset(3);
      await report(compare(one(16), 100, 1000));
      assert.match(await content("deltaLabel"), /추가/);
      await fill("p", 128);
      assert.ok(await at("answers").isHidden());
      await fill("g", 0);
      await report(compare(one(0, 128), 100, 1000));
      await fill("overhead", 1001);
      assert.ok(await at("warning").isVisible());
      await click("reset");
      await fill("p", 17);
      await report(compare(one(16, 17)));
      await click("market");
      await report(compare(weekly));
      assert.match(await content("headline"), /17회/);
      assert.match(await content("takeaway"), /0\.21%/);
      assert.match(await content("breakEven"), /0ms/);
      await fit("market");
      await at("variant").selectOption("weekly_item");
      await report(compare(weekly_item));
      assert.match(await content("marketNote"), /한 줄/);
      await at("local").press("Enter");
      assert.ok(await at("warning").isVisible());
      await fill("csv", "<img src=x>");
      assert.equal(await page.locator("img").count(), 0);
      assert.ok(await at("answers").isHidden());
      assert.doesNotMatch(await content("error"), /src=x/);
      await click("template");
      assert.equal(await at("csv").inputValue(), SAMPLE);
      await report(compare(example));
      await fit("csv");
      await at("method").locator("summary").click();
      await fill("csv", csv("1,120,2,2\n2,5,1,3"));
      await report(compare([pack(120, 2, 2), pack(5, 1, 3, 2)]));
      await fit();
      if ([320, 390, 1280].includes(width)) {
        await at("csv").evaluate((box, text) => {
          box.value = text;
          box.dispatchEvent(new Event("input", { bubbles: true }));
        }, maxText);
        await fill("overhead", 1000);
        await at("cache").press("End");
        await report(largest);
        await fit();
        await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
        assert.equal(await at("csv").inputValue(), "");
      }
      await click("reset");
      await report(compare(one(16)));
      assert.equal(await at("csv").inputValue(), "");
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px WarmQuote passed");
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
