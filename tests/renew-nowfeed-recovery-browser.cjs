"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-nowfeed-recovery.ko.html");
function load(s, pin) {
  const bytes = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-nowfeed-" + s + ".json"),
  );
  assert.equal(createHash("sha256").update(bytes).digest("hex"), pin);
  return JSON.parse(bytes);
}
const pin = "cc58c93258b1ba43e876994300a9583e5415e4002582d1ce9ec5a96a9aab3189",
  d = load("drop", pin),
  s = load(
    "stream",
    "1e3872b0adfa6b88447b0e3df47dc4d688f768180ff4a372aec27f176a838a7e",
  );
assert.equal(s.source, pin);
const arms = ["clean", "live", "fast", "slow"],
  prices = d.trial.map((r) => JSON.parse(r.source).quote.basket_minor),
  notes = d.trial.filter((r) => r.note),
  rows = [];
assert.equal(notes.length, 51);
assert.equal(prices.length, 131);
for (const [i, r] of notes.entries()) {
  const n = r.note,
    t = r.t,
    start = s.slots[t],
    cut = i % 5 === 4;
  assert.equal(n.amount, prices[t]);
  assert.equal(n.previous, prices[t - 1]);
  assert.ok(n.amount < n.previous);
  const entry = n.amount <= 280000 && n.previous > 280000;
  const lanes = arms.map((name, k) => {
    const found = s.events.filter(
      (x) => x.name === name && Number(x.id) === n.rev,
    );
    const reconnect =
      cut && k
        ? s.record.filter((x) => x.name === name && x.t !== -1)[
            Math.floor(i / 5)
          ]
        : null;
    if (reconnect) {
      assert.equal(+reconnect.last, notes[i - 1].note.rev);
      assert.equal(reconnect.pending.includes(n.rev), k > 1);
      assert.ok(reconnect.at > start);
    }
    if (cut && k === 1) {
      assert.equal(found.length, 0);
      return [reconnect.at - start, null, null, null, null, null];
    }
    assert.equal(found.length, 1);
    const e = found[0];
    assert.equal(e.why, !entry ? "skip" : cut && k === 3 ? "old" : "visible");
    if (!entry) return null;
    const slot = s.slots.lastIndexOf(e.head.until - 400);
    assert.ok(slot >= 0);
    assert.equal(e.total, prices[slot]);
    if (e.why === "visible") {
      assert.equal(slot, t);
      assert.equal(e.head.rev, n.rev);
      assert.equal(e.value, n.amount);
      assert.ok(e.ack < start + 400 && e.ack >= e.checked);
    } else {
      assert.notEqual(e.head.rev, n.rev);
      assert.ok(e.at >= start + 400);
      assert.equal(e.ack, undefined);
    }
    return [
      reconnect ? reconnect.at - start : null,
      e.at - start,
      e.checked - start,
      e.ack ? e.ack - start : null,
      e.head.rev,
      e.total,
    ];
  });
  if (!entry) continue;
  const next = prices.findIndex((p, j) => j > t && p > 280000);
  const shop = ["private", "loss", "backup"].map((k) => {
    const entries = d.trial.slice(t, next).filter((a) => k in a.view.seen);
    assert.ok(entries.length <= 1);
    if (!entries.length) return null;
    const a = entries[0];
    assert.equal(a.view.seen[k], prices[a.t]);
    assert.ok(
      a.ack < Math.min(d.base + 1200 * a.t + 1000, d.trial[next].start),
    );
    return a.t;
  });
  rows.push({
    drop: i + 1,
    t,
    rev: n.rev,
    from: n.previous,
    to: n.amount,
    last: cut ? notes[i - 1].note.rev : null,
    lanes,
    shop,
  });
}
const stats = arms.map((name, k) => [
  s.record.filter((x) => x.name === name).length - 1,
  s.events.filter((e) => e.name === name && e.checked).length,
  rows.filter((r) => r.lanes[k][3] !== null).length,
]);
assert.deepEqual(stats, [
  [0, 30, 30],
  [10, 24, 24],
  [10, 30, 30],
  [10, 30, 24],
]);
assert.equal(s.disconnect.length, 30);
assert.equal(rows.length, 30);
assert.deepEqual(
  rows.filter((r) => r.last).map((r) => r.drop),
  [5, 10, 15, 25, 30, 40],
);
const original = ["private", "loss", "backup"].map((k, i) => [
  d.trial.slice(1).filter((r) => k in r.answer).length,
  rows.filter((r) => r.shop[i] !== null).length,
]);
assert.deepEqual(original, [
  [30, 30],
  [24, 24],
  [55, 28],
]);
const data = { rows, stats, original };
const html = fs.readFileSync(src, "utf8");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new (require("node:vm").Script)(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
assert.deepEqual(
  JSON.parse(
    html.match(
      /<script id="data" type="application\/json">([\s\S]*?)<\/script>/,
    )[1],
  ),
  data,
);
console.log(
  "NowFeed recovery verified 51 drops, 30 entries, 10 cuts per affected stream, 6 interrupted entries",
);
async function test() {
  const browser = await require("playwright").chromium.launch({
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
    args: ["--disable-gpu"],
  });
  try {
    const p = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        locale: "ko-KR",
      }),
      url = pathToFileURL(src).href,
      bad = [];
    p.setDefaultTimeout(4000);
    p.on("request", (r) => {
      if (r.url() !== url) bad.push(r.url());
    });
    p.on("pageerror", (e) => bad.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") bad.push(m.text());
    });
    await p.goto(url);
    const at = (id) => p.locator("#" + id),
      widths = [
        320, 340, 360, 375, 390, 410, 480, 500, 540, 590, 591, 600, 670, 671,
        720, 760, 800, 810, 811, 870, 871, 900, 980, 1100, 1280,
      ];
    async function fit(save) {
      for (const width of widths) {
        await p.setViewportSize({ width, height: 900 });
        const issues = await p.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,main,header,footer,h1,h2,h3,p,div,table,td,th,label,section,button,small",
            ),
          )
            .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
            .map((e) => [
              e.tagName,
              e.id,
              e.className,
              e.clientWidth,
              e.scrollWidth,
            ]),
        );
        assert.deepEqual(issues, [], width + "px " + JSON.stringify(issues));
        if (save && process.env.OW_PREVIEW && [320, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await p.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "nowfeed-recovery-" + width + ".png",
            ),
          });
        }
      }
    }
    await fit(true);
    const buttons = p.locator("#choices button");
    assert.equal(await buttons.count(), 30);
    for (const row of rows.filter((r) => r.last)) {
      assert.match(
        await at("title").textContent(),
        new RegExp("· " + row.drop + "번째 인하"),
      );
      await at("jump").press("Enter");
    }
    assert.match(await at("title").textContent(), /· 5번째 인하/);
    for (const [i, r] of rows.entries()) {
      await buttons.nth(i).click();
      assert.equal(await buttons.nth(i).getAttribute("aria-pressed"), "true");
      assert.equal(
        await at("price").textContent(),
        [r.from, r.to].map((v) => v.toLocaleString("ko-KR") + "원").join(" → "),
      );
      const lanes = await p
        .locator(
          "#lanes .line strong:last-of-type.good, #lanes .line strong:last-of-type.bad",
        )
        .allTextContents();
      assert.equal(lanes.length, 4);
      r.lanes.forEach((lane, j) =>
        assert.ok(
          lanes[j].includes(
            lane[3] === null
              ? lane[1] === null
                ? "누락"
                : "보류"
              : lane[3] + "ms · 표시",
          ),
        ),
      );
      if (r.last)
        assert.ok(
          (await at("shopdetail").textContent()).includes(
            r.shop[2] === null ? "놓쳤습니다" : "되찾았습니다",
          ),
        );
    }
    await fit(false);
    assert.deepEqual(bad, []);
    console.log(
      "NowFeed recovery offline Chromium",
      widths.length,
      "widths, all 30 entries",
    );
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  test().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
