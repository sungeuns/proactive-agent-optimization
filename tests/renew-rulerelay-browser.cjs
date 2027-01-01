"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { createHash } = require("node:crypto"),
  { Script } = require("node:vm");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-rulerelay.ko.html"),
  html = fs.readFileSync(src, "utf8");
function load(name, sha) {
  const bytes = fs.readFileSync(path.join(root, "results", name));
  assert.equal(createHash("sha256").update(bytes).digest("hex"), sha);
  return JSON.parse(bytes);
}
const { records, base, cost } = load(
  "measured/catch-renew-rulerelay.json",
  "3d465bb1fe0597c892e7ac961a06fa942b2ea24ea4991330257176fe2c06ca97",
);
const replay = load(
  "catch-renew-rulerelay-loss.json",
  "0ba3b5b9e66d5f4119b3315b662e08c7b36d635f26b308cfc8980f9e4426627a",
);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { rows, loss, repair } = JSON.parse(
  html.match(
    /<script id="data" type="application\/json">([\s\S]*?)<\/script>/,
  )[1],
);
assert.deepEqual(loss, replay);
const follow = load(
  "measured/catch-renew-rulerelay-repair.json",
  "ba9e9e08b1a657e81629aa78b6f087705680dad631e120eece5e8c7bb6cea2e5",
);
const matrix = load(
  "catch-renew-rulerelay-repair.json",
  "1e3184fa0456c7ceb1f7a34394947cffd88c8754e7e42a02248654010f6b1d7d",
);
assert.deepEqual(Object.keys(repair).sort(), Object.keys(matrix).sort());
for (const [key, rec] of Object.entries(matrix)) {
  const { range, avg, perfect, records } = rec;
  assert.equal(records.length, 150);
  const live = [
    follow.records.filter((r) => key in r.view.seen).length,
    follow.records.slice(1).filter((r) => key in r.chosen).length,
    follow.cost[key][0],
    follow.records.filter((r) => r.status[key].peek).length,
  ];
  assert.deepEqual(repair[key], { range, avg, perfect, records, live });
  assert.deepEqual(records[0], [live[0], live[1], live[3]]);
  assert.equal(perfect, records.filter((row) => row[0] === 13).length);
}
assert.deepEqual(repair.quiet.live, [13, 29, 33, 31]);
assert.equal(repair.quiet.perfect, 27);
assert.equal(repair.fast.live[0], 9);
for (const k of ["both", "old", "hold"]) assert.equal(repair[k].live[0], 11);
assert.equal(rows.length, 150);
assert.equal(records.length, 151);
assert.equal(records[0].t, -1);
const episodes = [],
  scores = {},
  arms = Object.keys(cost);
for (const k of arms) scores[k] = { read: [], hit: [] };
for (const [i, r] of records.slice(1).entries()) {
  assert.equal(r.t, i);
  const price =
    i % 2
      ? Number(r.quote.match(/Total (\d+) KRW/)[1])
      : JSON.parse(r.quote).quote.basket_minor;
  assert.deepEqual(rows[i], [
    price,
    r.chosen,
    Object.keys(r.view.seen),
    !!r.packet,
    !!r.signal,
  ]);
  assert.equal(r.view.foreground, "visible");
  assert.deepEqual(r.view.seen, r.show);
  if (price <= 280000) {
    if (!i || rows[i - 1][0] > 280000) episodes.push([i, i]);
    episodes.at(-1)[1] = i;
  }
  for (const k of Object.keys(r.chosen)) scores[k].read.push(i);
}
assert.deepEqual(
  episodes.map((e) => e[0]),
  [2, 11, 22, 36, 54, 63, 74, 91, 103, 112, 124, 131, 144],
);
for (const r of records.slice(1)) {
  for (const [k, value] of Object.entries(r.view.seen)) {
    const [start, end] = episodes.find(([a, b]) => a <= r.t && r.t <= b);
    assert.equal(value, rows[r.t][0]);
    assert.ok(value <= 280000);
    assert.ok(r.ack < base + (end + 1) * 1000);
    assert.ok(!scores[k].hit.includes(start));
    scores[k].hit.push(start);
  }
}
assert.equal(scores.relay.read.at(-1), 122);
assert.equal(scores.relay.read.length, 30);
assert.equal(scores.relay.hit.length, 10);
assert.equal(scores.hold.hit.length, 11);
assert.equal(scores.all.hit.length, 13);
assert.deepEqual(
  scores.hold.hit.filter((s) => !scores.relay.hit.includes(s)),
  [124, 131, 144],
);
assert.deepEqual(
  records
    .slice(1)
    .filter((r) => r.view.seen.relay && !r.view.seen.hold)
    .map((r) => r.t),
  [54, 113],
);
for (const [retry, byBudget] of Object.entries(replay)) {
  for (const [budget, rec] of Object.entries(byBudget)) {
    const a = rec.scores,
      b = replay[0][budget].scores;
    assert.equal(a.length, 150);
    assert.equal(Math.min(...a), rec.worst);
    assert.equal(Math.max(...a), rec.best);
    assert.equal(+(a.reduce((x, y) => x + y, 0) / 150).toFixed(4), rec.avg);
    assert.equal(a.filter((v) => v === 13).length, rec.all);
    assert.deepEqual(
      rec.win_draw_loss,
      [1, 0, -1].map(
        (sign) => a.filter((v, i) => Math.sign(v - b[i]) === sign).length,
      ),
    );
    if (budget === "30" && ["0", "2000"].includes(retry))
      assert.equal(
        rec.first,
        scores[retry === "0" ? "hold" : "relay"].hit.length,
      );
  }
}
console.log(
  "RuleRelay verified 150 seconds, 13 episodes, 13 arms and 4500 replay scores",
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
      set = (id, v) => at(id).selectOption(String(v));
    const widths = [
      320, 340, 360, 375, 390, 410, 480, 500, 501, 540, 600, 680, 740, 760, 761,
      800, 880, 980, 1100, 1280,
    ];
    async function fit(save) {
      for (const width of widths) {
        await p.setViewportSize({ width, height: 900 });
        const issues = await p.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,main,header,footer,h1,h2,h3,p,div,select,label,section,button,summary,details",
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
        if (
          save &&
          process.env.OW_PREVIEW &&
          [320, 390, 1280].includes(width)
        ) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await p.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "rulerelay-" + width + ".png",
            ),
          });
        }
      }
    }
    await fit(true);
    assert.equal(await at("clock").inputValue(), "122");
    assert.match(await at("trace").textContent(), /30회 사용 · 0회 남음/);
    await p.locator('[data-at="54"]').press("Enter");
    assert.match(await at("cursor").textContent(), /267,880원/);
    await at("clock").press("ArrowRight");
    assert.equal(await at("tick").textContent(), "55초");
    await p.locator(".pips button").first().click();
    assert.equal(await at("clock").inputValue(), "2");
    await at("clock").press("End");
    for (const k of arms) {
      await set("arm", k);
      const track = p.locator(".track").first();
      assert.equal(await track.locator(".yes").count(), scores[k].hit.length);
      assert.equal(
        await track.locator(".no").count(),
        13 - scores[k].hit.length,
      );
      assert.equal(
        await track.locator("mark").textContent(),
        scores[k].hit.length + " / 13건",
      );
      assert.ok(
        (await track.locator("small").textContent()).startsWith(
          scores[k].read.length + "회 사용",
        ),
      );
    }
    for (const retry of Object.keys(loss)) {
      await set("retry", retry);
      for (const [b, row] of Object.entries(loss[retry])) {
        await set("budget", b);
        const signs = await p.locator("#heat button").allTextContents();
        assert.deepEqual(
          signs,
          row.scores.map(
            (n, i) => ["−", "=", "+"][1 + Math.sign(n - loss[0][b].scores[i])],
          ),
        );
        assert.ok(
          (await at("summary").textContent()).includes(row.avg.toFixed(2)),
        );
      }
    }
    await set("budget", 30);
    await set("retry", 2000);
    await p.locator("#heat button").last().click();
    assert.equal(await at("shift").inputValue(), "149");
    await at("shift").press("Home");
    assert.match(
      await at("detail").textContent(),
      /선택 방식 10건 .*대체 없음 11건/,
    );
    await at("shift").press("End");
    assert.match(await at("spans").textContent(), /48~59초/);
    await set("versus", "all");
    for (const [key, row] of Object.entries(repair)) {
      await set("method", key);
      assert.deepEqual(
        await p.locator("#tally b").allTextContents(),
        row.live.map((n, i) => n + [" / 13건", "회", "건", "회"][i]),
      );
      assert.ok(
        (await at("repairSummary").textContent()).includes(
          row.perfect + "/150",
        ),
      );
      await at("repairShift").press("End");
      const [n, c, f] = row.records[149];
      assert.equal(
        await at("repairPoint").textContent(),
        "149초 이동 · " + n + "건 포착 · 카트 " + c + "회 · 파일 " + f + "회",
      );
      await at("repairShift").press("Home");
    }
    await set("method", "expiry");
    await p.locator("summary").click();
    await fit(false);
    assert.deepEqual(bad, []);
    console.log(
      "RuleRelay Chromium · " +
        widths.length +
        " widths · controls, keyboard, source parity, no external requests",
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
