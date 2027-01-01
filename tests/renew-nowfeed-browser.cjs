"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { createHash } = require("node:crypto"),
  vm = require("node:vm");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-nowfeed.ko.html"),
  html = fs.readFileSync(src, "utf8"),
  bytes = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-nowfeed.json"),
  );
assert.equal(
  createHash("sha256").update(bytes).digest("hex"),
  "9ec1ed725f35db3c7c175c43e4a3db6c8ab92634dc07a63c6b91d68069c97689",
);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
const { trial } = JSON.parse(bytes),
  rows = JSON.parse(
    html.match(
      /<script id="data" type="application\/json">([\s\S]*?)<\/script>/,
    )[1],
  ),
  model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { episodes, queries, stats } = JSON.parse(
  vm.runInNewContext(model + "\nJSON.stringify(summarize(rows))", { rows }),
);
assert.equal(rows.length, trial.length);
assert.equal(rows.length, 86);
let rev = 0,
  head,
  active = false;
const starts = [],
  ends = [],
  counts = {},
  displays = {};
for (const [t, rec] of trial.entries()) {
  const price = JSON.parse(rec.source).quote.basket_minor;
  assert.equal(t, rec.t);
  if (price <= 280000 && !active) starts.push(t);
  if (price > 280000 && active) ends.push(t - 1);
  active = price <= 280000;
  if (price !== head?.amount) {
    head = rec.published;
    assert.equal(head.rev, ++rev);
    assert.equal(head.amount, price);
  } else assert.equal(rec.published, null);
  if (!t || t % 3) {
    assert.deepEqual(rows[t], [price, rev]);
    continue;
  }
  const detected = [];
  for (const [k, v] of Object.entries(rec.scan)) {
    const [h, m] = k.split("_");
    const found =
      (m === "both" || m === (h === "blog" ? "link" : "id")) &&
      rev !== rows[t - 3][1];
    assert.deepEqual(v.row, found ? head : null);
    assert.deepEqual(
      v.links,
      found
        ? [
            m +
              "/offer" +
              (["link", "both"].includes(m) ? "-" + rev : "") +
              ".html",
          ]
        : [],
    );
    if (found) detected.push(k);
    counts[k] = (counts[k] || 0) + Number(found);
  }
  assert.equal(rec.view.foreground, "visible");
  assert.equal(JSON.parse(rec.verify).quote.basket_minor, price);
  assert.deepEqual(rows[t], [
    price,
    rev,
    detected,
    Object.keys(rec.view.seen),
    rec.ack - rec.start,
    head.peaks,
  ]);
  assert.deepEqual(queries[t / 3 - 1], {
    t,
    scan: detected,
    seen: Object.keys(rec.view.seen),
    ms: rec.ack - rec.start,
  });
  for (const k of Object.keys(stats)) {
    const seen = k in rec.view.seen;
    assert.equal(seen, ["again", "drop", "return"].includes(rec.answer[k]));
    const hits = (displays[k] ??= new Set());
    let flag = "skip";
    if (seen) {
      assert.equal(rec.view.seen[k], price);
      assert.ok(active);
      assert.ok(rec.ack < rec.start + 1500 && rec.ack < trial[t + 1].start);
      flag = hits.has(starts.at(-1)) ? "again" : "hit";
      hits.add(starts.at(-1));
    }
    assert.equal(stats[k].out[t / 3 - 1], flag);
  }
}
assert.equal(rev, 68);
assert.equal(starts.length, 21);
assert.deepEqual(
  episodes,
  starts.map((start, i) => ({ start, end: ends[i] })),
);
const closed = starts.filter(
  (s, i) => !queries.some((q) => s <= q.t && q.t <= ends[i]),
);
assert.deepEqual(closed, [20, 22, 52, 58, 64, 67, 74, 76]);
assert.equal(queries.length, 28);
for (const [k, s] of Object.entries(stats)) {
  assert.equal(s.hit, displays[k].size);
  assert.equal(s.miss, starts.length - s.hit);
  assert.equal(
    s.hit,
    ["prior", "page", "json"].includes(k) ? 8 : counts[k] === 0 ? 0 : 13,
  );
  assert.equal(s.repeated, k === "blind" ? 3 : 0);
}
assert.deepEqual(counts, {
  blog_both: 27,
  blog_id: 0,
  blog_link: 27,
  blog_stable: 0,
  hermes_both: 27,
  hermes_id: 27,
  hermes_link: 0,
  hermes_stable: 0,
});
console.log(
  "NowFeed verified 86 records, 28 checks, 224 scans, 21 opportunities, 13 hits and 8 closed before next check",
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
      btn = (k) => p.locator('[data-key="' + k + '"]'),
      widths = [
        320, 340, 360, 375, 390, 410, 480, 500, 540, 600, 670, 671, 720, 760,
        800, 870, 871, 900, 980, 1100, 1280,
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
              "nowfeed-" + width + ".png",
            ),
          });
        }
      }
    }
    await fit(true);
    assert.equal(await at("clock").inputValue(), "3");
    assert.match(await at("why").textContent(), /돌아왔습니다/);
    assert.match(await at("peak").textContent(), /281,320원/);
    for (const mode of ["stable", "id", "link", "both"]) {
      await btn(mode).click();
      assert.equal(
        await at("ids").textContent(),
        "id/Demo" +
          (["both", "id"].includes(mode) ? "/8" : "") +
          " · offer" +
          (["link", "both"].includes(mode) ? "-8" : "") +
          ".html",
      );
      assert.ok(
        (await at("captures").textContent()).includes(
          "Blogwatcher " +
            stats["blog_" + mode].hit +
            "회, Hermes " +
            stats["hermes_" + mode].hit +
            "회",
        ),
      );
      const row = p.locator("#modes tr.chosen td");
      assert.deepEqual(
        await row.allTextContents(),
        ["blog", "hermes"].map((h) => String(counts[h + "_" + mode])),
      );
    }
    await btn("prior").click();
    assert.match(await at("result").textContent(), /표시 안 함/);
    await p.locator('[data-i="2"]').press("Enter");
    assert.match(await at("why").textContent(), /계속/);
    await btn("blind").click();
    assert.match(await at("result").textContent(), /반복/);
    await p.locator('[data-i="7"]').click();
    assert.match(await at("why").textContent(), /끝났습니다/);
    await fit(false);
    assert.equal(await p.locator("#misses button").count(), closed.length);
    for (const [i, t] of closed.entries()) {
      await p.locator("#misses button").nth(i).click();
      assert.equal(await at("clock").inputValue(), String(Math.ceil(t / 3)));
      assert.match(await at("why").textContent(), /끝났습니다/);
    }
    await btn("blog_both").click();
    await at("clock").press("Home");
    assert.ok(await at("prev").isDisabled());
    for (const [j, q] of queries.entries()) {
      if (j) await at("clock").press("ArrowRight");
      assert.equal(await at("clock").inputValue(), String(j + 1));
      assert.deepEqual(
        await p.locator(".price strong").allTextContents(),
        rows
          .slice(q.t - 3, q.t + 1)
          .map((r) => r[0].toLocaleString("ko-KR") + "원"),
      );
      assert.equal(
        (await at("result").textContent()).includes("유효 표시"),
        q.seen.includes("blog_both"),
      );
    }
    assert.ok(await at("next").isDisabled());
    await at("prev").click();
    assert.equal(await at("clock").inputValue(), "27");
    await at("next").click();
    assert.equal(await at("clock").inputValue(), "28");
    assert.deepEqual(bad, []);
    console.log(
      "NowFeed Chromium offline",
      widths.length,
      "widths, all 28 checks",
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
