"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-watchtray-results.ko.html"),
  practice = path.join(root, "docs/renew-watchtray.ko.html"),
  bytes = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-watchtray.json"),
  );
const digest = (raw) => createHash("sha256").update(raw).digest("hex");
assert.equal(
  digest(bytes),
  "4ebd6fdff9d2fc311ec1fce9a5142785fcd4ef183972c9d33de4f3d9e0fceb97",
);
const { trials, sources, finish } = JSON.parse(bytes);
assert.equal(
  digest(fs.readFileSync(practice)),
  sources[path.basename(practice)],
);
const cuts = ["staged", "saved", "paint", "dismiss", "retire"],
  routes = {
    same: [5],
    lower: [9],
    inside: [6, 5],
    end: [0],
    return: [0, 5],
    other: [0, 9],
  },
  rows = {},
  stats = {
    total: 0,
    revoked: 0,
    consented: 0,
    ended: 0,
    cards: 0,
    banners: 0,
    only: 0,
    reopened: 0,
    repeat: 0,
    noCheck: 0,
  };
for (const [i, r] of trials.entries()) {
  const { cut, route, middle, lost, back, first } = r,
    idx = cuts.indexOf(cut),
    key = cut + "_" + route,
    revoked = cut === "retire";
  assert.ok(idx !== -1);
  assert.deepEqual(
    middle.map((m) => m.pct),
    routes[route],
  );
  assert.equal(rows[key], undefined);
  assert.equal(lost.stop.signal, "SIGKILL");
  assert.equal(lost.exit, -9);
  assert.equal(back.exit, 0);
  assert.equal(back.stop.exit, 0);
  assert.equal(lost.price.at(-1).phase, idx < 2 ? cut : "ready");
  assert.equal(
    lost.state.announced,
    revoked ? undefined : idx === 0 ? 0 : first.published.rev,
  );
  if (idx >= 3) {
    assert.equal(lost.click.action, cut);
    assert.equal(lost.click.shown, null);
    assert.equal(lost.after.status, revoked ? "retired" : "hidden");
    assert.equal(lost.after.shown, null);
    assert.equal(lost.after.banner, false);
    assert.equal(lost.command.at(-1).view.status, lost.after.status);
  }
  const prices = [r.base, first, ...middle].map((v) => {
    const amount = v.q.quote.basket_minor;
    assert.equal(amount, (192000 * (100 - v.pct)) / 100 + 97000);
    return amount;
  });
  assert.deepEqual(prices.slice(0, 2), [289000, 279400]);
  const entries = prices.filter(
    (p, j) => p <= 280000 && prices[j - 1] > 280000,
  ).length;
  assert.ok([1, 2].includes(entries));
  const head = middle.at(-1).published ?? first.published;
  const firstEntry = first.published.rev,
    lastEntry =
      prices.at(-1) > 280000 ? null : entries === 1 ? firstEntry : head.rev;
  const cards = new Set(),
    banners = new Set();
  function phase(s, entry, amount, deadline) {
    assert.equal(s.open.first.status, "waiting");
    assert.equal(s.open.first.shown, null);
    const probe = s.probe;
    if (!probe) {
      assert.ok(s === back && revoked);
      assert.equal(s.price, null);
      assert.equal(s.status.at(-1).view.status, "retired");
      assert.deepEqual(s.state, {});
      stats.noCheck++;
    } else assert.equal(probe.event.quote.quote.basket_minor, amount);
    const v = s.seen;
    if (!v) {
      assert.ok(s === lost && idx < 2);
      return {
        status: "interrupted",
        checked: amount,
        ms: null,
        banner: false,
        shown: null,
      };
    }
    assert.equal(v.foreground, "visible");
    assert.ok(v.stamp <= s.ack && s.ack < Math.min(deadline, s.start + 2000));
    if (v.status === "card") {
      assert.equal(v.shown, amount);
      assert.equal(v.priceText, amount.toLocaleString("ko-KR") + "원");
      assert.equal(s.price.at(-1).view.entry, entry);
      assert.ok(entry && amount <= 280000);
      if (cards.has(entry)) stats.reopened++;
      cards.add(entry);
    } else assert.equal(v.shown, null);
    assert.equal(v.banner, v.alertText === "새 할인 알림");
    if (v.banner) {
      assert.ok(cards.has(entry));
      if (banners.has(entry)) stats.repeat++;
      banners.add(entry);
    }
    return {
      status: v.status,
      checked: probe ? amount : null,
      ms: s.ack - s.start,
      banner: v.banner,
      shown: v.shown,
    };
  }
  const a = phase(lost, firstEntry, 279400, middle[0].start),
    b = phase(
      back,
      lastEntry,
      prices.at(-1),
      trials[i + 1]?.base.start ?? finish.start,
    );
  const skipped = revoked ? entries - 1 : 0,
    ended = idx < 2 && (entries === 2 || lastEntry === null) ? 1 : 0;
  stats.total += entries;
  stats.revoked += skipped;
  stats.consented += entries - skipped;
  stats.ended += ended;
  stats.cards += cards.size;
  stats.banners += banners.size;
  stats.only += cards.size - banners.size;
  assert.equal(cards.size, entries - skipped - ended);
  assert.equal(a.banner, idx >= 2);
  assert.equal(
    b.banner,
    !revoked && !!lastEntry && (idx === 0 || entries === 2),
  );
  const result =
    b.status === "card"
      ? b.banner
        ? "banner"
        : a.shown !== null
          ? "revisit"
          : "only"
      : b.status;
  rows[key] = {
    num: i + 1,
    firstEntry,
    lastEntry,
    prices: prices.slice(1),
    entries,
    skipped,
    ended,
    a,
    b,
    action: lost.click?.action ?? null,
    mark: lost.state.announced ?? null,
    result,
  };
}
assert.equal(trials.length, 30);
assert.deepEqual(stats, {
  total: 40,
  revoked: 2,
  consented: 38,
  ended: 6,
  cards: 32,
  banners: 29,
  only: 3,
  reopened: 3,
  repeat: 0,
  noCheck: 6,
});
const data = { rows, stats };
const html = fs.readFileSync(src, "utf8");
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<link\s|<[^>]+ src=/,
);
assert.deepEqual(
  [...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1]),
  [path.basename(practice)],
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
  "WatchTray results verified 30 paired stops, 38 eligible, 6 closed, 32 cards, 29 banners, 3 revisits and 6 skipped checks",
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
        320, 340, 360, 375, 390, 410, 480, 500, 540, 600, 620, 621, 670, 671,
        720, 760, 800, 830, 831, 870, 871, 900, 980, 1100, 1280,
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
              "watchtray-results-" + width + ".png",
            ),
          });
        }
      }
    }
    await fit(true);
    const buttons = p.locator("#matrix button");
    assert.equal(await buttons.count(), 30);
    assert.equal(await p.locator("#matrix .only").count(), 3);
    assert.equal(await p.locator("#matrix .revisit").count(), 3);
    assert.equal(await p.locator("#matrix .retired").count(), 6);
    assert.equal(await p.locator("#matrix .hidden").count(), 3);
    const won = (x) => x.toLocaleString("ko-KR") + "원";
    for (const [k, r] of Object.entries(rows)) {
      const btn = p.locator('[data-key="' + k + '"]');
      await btn.press("Enter");
      assert.equal(await btn.getAttribute("aria-pressed"), "true");
      assert.ok(
        (await at("count").textContent()).includes("실행 " + r.num + "번"),
      );
      assert.ok(
        (await at("way").textContent()).endsWith(r.prices.map(won).join(" → ")),
      );
      for (const [id, stage] of [
        ["first", r.a],
        ["back", r.b],
      ]) {
        const text = await at(id).textContent();
        assert.equal(text.includes("새 할인 배너"), stage.banner);
        assert.equal(text.includes("조회 생략"), stage.checked === null);
        assert.equal(text.includes("카드 표시 확인"), stage.shown !== null);
        if (stage.shown)
          assert.equal(
            await p.locator("#" + id + " strong").textContent(),
            won(stage.shown),
          );
        if (stage.ms) assert.ok(text.includes(stage.ms + "ms"));
      }
      assert.equal(
        (await at("detail").textContent()).includes("놓쳤습니다"),
        !!r.ended,
      );
      const message = await at("outcome").textContent();
      if (r.skipped) assert.match(message, /집계 대상에서 제외/);
      if (r.result === "only") assert.match(message, /첫 카드/);
      if (r.result === "revisit")
        assert.match(message, /첫 표시 횟수에 더하지/);
    }
    await p.locator('[data-key="retire_other"]').click();
    await p.locator("summary").click();
    await fit(false);
    assert.equal(
      await p.locator("a").getAttribute("href"),
      path.basename(practice),
    );
    assert.deepEqual(bad, []);
    console.log(
      "WatchTray results offline Chromium",
      widths.length,
      "widths, all 30 scenarios",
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
