"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { createHash } = require("node:crypto"),
  { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-feedresume.ko.html"),
  raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-feedresume.json"),
  );
assert.equal(
  createHash("sha256").update(raw).digest("hex"),
  "6969d9ee73d32df7622f3713d5d51d3bf9c4619835bc5289d27eeb7a1338204a",
);
const { trials, finish } = JSON.parse(raw),
  keys = ["scan", "latest", "price", "commit", "retry", "screen"],
  cuts = ["read", "staged", "saved", "painted", "settled"],
  paths = {
    same: [5],
    lower: [9],
    inside: [6, 5],
    end: [0],
    return: [0, 5],
    other: [0, 9],
  },
  rows = {},
  score = Object.fromEntries(keys.map((k) => [k, [0, 0]]));
let total = 0,
  available = 0,
  blocked = 0;
for (const [i, r] of trials.entries()) {
  const { cut, route, lost, back } = r;
  const caseId = cut + "_" + route;
  assert.equal(rows[caseId], undefined);
  assert.ok(cuts.includes(cut));
  assert.deepEqual(
    r.middle.map((v) => v.pct),
    paths[route],
  );
  assert.equal(lost.code, -9);
  assert.equal(back.code, 0);
  assert.equal(lost.timeline.at(-1).point, cut === "painted" ? "offer" : cut);
  const amounts = [r.base, r.first, ...r.middle].map((v) => {
    const amount = v.q.quote.basket_minor;
    assert.equal(amount, (96000 * 2 * (100 - v.pct)) / 100 + 97000);
    return amount;
  });
  assert.deepEqual(amounts.slice(0, 2), [289000, 279400]);
  const entries = [];
  amounts.forEach((amt, j) => {
    if (amt <= 280000 && amounts[j - 1] > 280000) entries.push(j);
  });
  total += entries.length;
  const shown = cuts.indexOf(cut) >= 3,
    first = r.first.published;
  const head = r.middle.at(-1).published ?? first;
  const initial = first.rev,
    entry =
      amounts.at(-1) > 280000
        ? null
        : entries.length === 2
          ? head.rev
          : initial;
  const opportunities = new Set([
    ...(shown ? [initial] : []),
    ...(entry ? [entry] : []),
  ]);
  available += opportunities.size;
  const seen = new Set();
  function stage(step, row, e, deadline) {
    const { view, state, probe, cards } = step;
    const p = probe.event.quote.quote.basket_minor;
    assert.equal(row.amount, p);
    assert.ok(probe.event.article.includes("Revision " + row.rev + " / "));
    assert.deepEqual(
      probe.scan.row,
      step === lost || route !== "same" ? row : null,
    );
    if (view.ack) {
      assert.equal(view.foreground, "visible");
      assert.ok(view.ack < Math.min(step.start + 1500, deadline));
      assert.ok(view.ack >= view.stamp);
    }
    const cells = {};
    for (const k of keys) {
      const observed = view.visible[k];
      const duplicate = seen.has(k + ":" + e);
      const attempt = !!cards[k];
      if (attempt) assert.deepEqual(cards[k], { amount: p, entry: e });
      if (observed !== undefined) {
        assert.ok(view.ack && attempt && opportunities.has(e));
        assert.equal(observed, p);
        assert.ok(p <= 280000);
        cells[k] = duplicate ? "duplicate" : "hit";
        score[k][+duplicate]++;
        seen.add(k + ":" + e);
      } else if (attempt) {
        assert.equal(k, "screen");
        assert.ok(duplicate);
        assert.deepEqual(view.repeats, [e]);
        cells[k] = "blocked";
        blocked++;
      } else cells[k] = "skip";
    }
    return {
      p,
      rev: row.rev,
      entry: e,
      news: !!probe.scan.row,
      db: state.row.rev,
      done: state.done,
      pending: state.pending?.entry ?? 0,
      ms: view.ack ? view.ack - step.start : null,
      cells,
    };
  }
  const a = stage(lost, first, initial, r.middle[0].start),
    b = stage(back, head, entry, trials[i + 1]?.base.start ?? finish.start);
  assert.equal(a.db, cuts.indexOf(cut) >= 2 ? initial : initial - 1);
  assert.equal(a.done, cut === "settled" ? initial : 0);
  assert.equal(a.pending, ["painted", "saved"].includes(cut) ? initial : 0);
  assert.equal(b.db, head.rev);
  assert.equal(b.pending, 0);
  assert.equal(b.done, entry ?? a.done);
  for (const k of keys) {
    assert.equal(a.cells[k], shown ? "hit" : "skip");
    const again = shown && entry === initial;
    const expected = {
      scan: b.news,
      latest: true,
      price: !shown,
      commit: a.db < entry,
      retry: a.done < entry,
      screen: a.done < entry,
    };
    assert.equal(
      b.cells[k],
      !entry || !expected[k]
        ? "skip"
        : again
          ? k === "screen"
            ? "blocked"
            : "duplicate"
          : "hit",
    );
  }
  rows[caseId] = {
    i: i + 1,
    path: amounts.slice(2),
    a,
    b,
    count: entries.length,
    available: opportunities.size,
  };
}
assert.equal(trials.length, 30);
assert.deepEqual([total, available, blocked], [40, 31, 3]);
assert.deepEqual(Object.values(score), [
  [28, 4],
  [31, 6],
  [27, 0],
  [28, 0],
  [31, 3],
  [31, 0],
]);
const data = { rows, score, total, available, blocked };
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
  "FeedResume verified 30 SIGKILLs, 40 opportunities, 31 reachable and 3 retries suppressed by the screen",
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
        320, 340, 360, 375, 390, 410, 480, 500, 540, 600, 680, 681, 720, 760,
        800, 850, 851, 870, 871, 900, 980, 1100, 1280,
      ];
    async function fit(save) {
      for (const width of widths) {
        await p.setViewportSize({ width, height: 900 });
        const issues = await p.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,main,header,footer,h1,h2,h3,p,div,table,td,th,label,select,section,button,small",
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
              "feedresume-" + width + ".png",
            ),
          });
        }
      }
    }
    await fit(true);
    const labels = {
      hit: "표시",
      duplicate: "중복",
      blocked: "차단",
      skip: "없음",
    };
    const t = p.locator("#results tr");
    assert.equal(await t.count(), 6);
    const presets = ["saved_same", "painted_return", "painted_inside"];
    for (const id of presets) {
      await p.locator('[data-case="' + id + '"]').press("Enter");
      assert.equal(
        (await at("cut").inputValue()) + "_" + (await at("route").inputValue()),
        id,
      );
    }
    const won = (p) => p.toLocaleString("ko-KR") + "원";
    for (const cut of cuts) {
      await at("cut").selectOption(cut);
      for (const route of Object.keys(paths)) {
        await at("route").selectOption(route);
        const r = rows[cut + "_" + route];
        for (const [k, f] of [
          ["first", r.a],
          ["back", r.b],
        ]) {
          const text = await at(k).textContent();
          assert.ok(
            text.includes(won(f.p)) &&
              text.includes("공지 " + f.rev + "호") &&
              text.includes(f.news ? "새 글 감지" : "새 글 없음"),
          );
          assert.ok(text.includes(f.entry ? "기회 #" + f.entry : "예산 초과"));
        }
        assert.ok(
          (await at("middle").textContent()).endsWith(
            [r.a.p, ...r.path].map(won).join(" → "),
          ),
        );
        assert.deepEqual(
          await t.evaluateAll((trs) =>
            trs.map((tr) =>
              Array.from(tr.cells)
                .slice(1)
                .map((c) => c.textContent),
            ),
          ),
          keys.map((k) => [
            labels[r.a.cells[k]],
            labels[r.b.cells[k]],
            ...score[k].map(String),
          ]),
        );
        assert.equal(
          (await at("decision").textContent()).includes("놓쳤습니다"),
          r.count !== r.available,
        );
      }
    }
    for (const key of keys) {
      const btn = p.locator('[data-key="' + key + '"]');
      await btn.click();
      assert.ok(
        (await at("method").textContent()).startsWith(await btn.textContent()),
      );
      assert.equal(await btn.getAttribute("aria-pressed"), "true");
    }
    await p.locator('[data-case="saved_same"]').click();
    await p.locator('[data-key="commit"]').click();
    assert.match(await at("timing").textContent(), /간주해 놓쳤습니다/);
    await p.locator('[data-case="painted_return"]').click();
    await p.locator('[data-key="price"]').click();
    assert.match(await at("trace").textContent(), /기회 번호가 바뀝니다/);
    assert.match(await at("timing").textContent(), /예산 이내여서 놓쳤습니다/);
    await p.locator('[data-case="painted_inside"]').click();
    await p.locator('[data-key="screen"]').click();
    assert.match(await at("timing").textContent(), /요청을 걸렀습니다/);
    await p.locator('[data-key="retry"]').click();
    assert.match(await at("timing").textContent(), /중복 표시했습니다/);
    await fit(false);
    assert.deepEqual(bad, []);
    console.log(
      "FeedResume offline Chromium",
      widths.length,
      "widths, all 30 cases and six policies",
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
