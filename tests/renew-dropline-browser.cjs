"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm"),
  crypto = require("node:crypto");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-dropline.ko.html");
const html = fs.readFileSync(src, "utf8"),
  raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-dropline.json"),
  ),
  r = JSON.parse(raw);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|fetch|XMLHttpRequest|WebSocket|innerHTML|sendBeacon)\b/,
);
const trace = JSON.parse(
  html.match(
    /<script id="trace" type="application\/json">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(trace.sha, crypto.createHash("sha256").update(raw).digest("hex"));
const fields = {
  frames: "rev begin end amount",
  checks: "mode cause rev at done gate latest amount paint reason id",
  events: "rev at",
  sent: "rev at",
  timer: "rev at read",
  quotes: "id rev begin end amount",
};
for (const [k, keys] of Object.entries(fields)) {
  assert.equal(trace[k].length, r[k].length);
  trace[k].forEach((sample, i) => {
    for (const key of keys.split(" ")) assert.equal(sample[key], r[k][i][key]);
  });
}
for (const key of ["cap", "period", "omitted"])
  assert.deepEqual(trace[key], r[key]);
const context = { window: {} };
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  context,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { analyze, modes, names, states } = context.window.dropLine;
assert.deepEqual(
  [...modes],
  ["poll", "pollHistory", "html", "notice", "loss", "repair"],
);
const { episodes, scores } = analyze(trace);
const starts = [],
  mapping = new Map(),
  expectedOmitted = [];
let drops = 0;
assert.equal(r.cap, 110000);
assert.equal(r.period, 3600);
assert.equal(r.frames[0].amount, 120000);
assert.equal(r.frames.at(-1).amount, 120000);
for (const [rev, f] of r.frames.entries()) {
  assert.equal(f.rev, rev);
  assert.ok(f.begin <= f.end);
  assert.ok(f.html.includes(f.amount.toLocaleString("en-US")));
  if (!rev) continue;
  assert.ok(r.frames[rev - 1].end <= f.begin);
  assert.equal(r.sent[rev - 1].rev, rev);
  assert.equal(r.events[rev - 1].rev, rev);
  assert.ok(
    f.end <= r.sent[rev - 1].at && r.sent[rev - 1].at <= r.events[rev - 1].at,
  );
  if (f.amount >= r.frames[rev - 1].amount) continue;
  if (++drops % 3 === 0) expectedOmitted.push(rev);
  if (f.amount <= r.cap && r.frames[rev - 1].amount > r.cap) starts.push(rev);
}
assert.deepEqual(expectedOmitted, r.omitted);
assert.equal(starts.length, 24);
assert.equal(episodes.length, 24);
for (const [i, rev] of starts.entries()) {
  const ep = episodes[i];
  let stop = rev;
  while (r.frames[stop].amount <= r.cap) mapping.set(stop++, i);
  assert.equal(ep.entry, rev);
  assert.equal(ep.start, r.frames[rev].end);
  assert.equal(ep.until, r.frames[stop].begin);
  assert.deepEqual(
    Array.from(ep.lost),
    r.omitted.filter((i) => i >= rev && i < stop),
  );
}
const cart = new Map(r.quotes.map((q) => [q.id, q]));
assert.equal(cart.size, r.quotes.length);
assert.equal(new Set(r.checks.map((c) => c.id)).size, cart.size);
const expected = {};
for (const mode of modes) {
  const requests = r.checks.filter((c) => c.mode === mode),
    outcomes = starts.map(() => ({ valid: [], stale: [], held: [] }));
  for (const c of requests) {
    const q = cart.get(c.id),
      f = r.frames[c.rev];
    assert.equal(q.amount, c.amount);
    assert.equal(q.rev, c.rev);
    assert.ok(c.at <= c.done && c.done <= c.gate);
    const item = outcomes[mapping.get(c.rev)];
    assert.ok(item);
    if (c.cause === "timer")
      assert.ok(r.timer.some((t) => t.rev === c.rev && t.read <= c.at));
    else {
      assert.equal(c.cause, "stream");
      assert.ok(r.events.some((e) => e.rev === c.rev && e.at <= c.at));
      if (["loss", "repair"].includes(mode))
        assert.ok(!r.omitted.includes(c.rev));
    }
    if (c.paint === null) {
      assert.ok(
        ["expired", "changed", "superseded", "hidden", "stale"].includes(
          c.reason,
        ),
      );
      item.held.push(c);
    } else {
      assert.equal(c.reason, "shown");
      assert.ok(c.gate <= c.paint);
      assert.equal(c.text, "OW-D · " + f.amount.toLocaleString("ko-KR") + "원");
      const ok =
        c.paint >= f.end &&
        c.paint < r.frames[c.rev + 1].begin &&
        c.amount === f.amount;
      item[ok ? "valid" : "stale"].push(c);
    }
  }
  const totals = {
    cost: requests.length,
    hit: 0,
    stale: 0,
    hold: 0,
    duplicate: 0,
  };
  expected[mode] = outcomes.map(({ valid, stale, held }, i) => {
    totals.hit += Number(!!valid.length);
    totals.stale += stale.length;
    totals.hold += held.length;
    totals.duplicate += Math.max(valid.length - 1, 0);
    const value = valid.length
      ? "hit"
      : stale.length
        ? "stale"
        : held.length
          ? "hold"
          : "miss";
    const view = episodes[i].results[mode];
    assert.equal(view.state, value);
    assert.equal(
      view.first?.paint ?? null,
      valid.length ? Math.min(...valid.map((c) => c.paint)) : null,
    );
    assert.equal(view.rows.length, valid.length + stale.length + held.length);
    return value;
  });
  assert.deepEqual({ ...scores[mode] }, totals);
}
// The next write is exclusive even inside the same uninterrupted episode.
const edge = structuredClone(trace),
  check = edge.checks[0];
for (const [priceOK, delta, ok] of [
  [true, -1, true],
  [true, 0, false],
  [false, -1, false],
]) {
  check.paint = edge.frames[check.rev + 1].begin + delta;
  check.amount = edge.frames[check.rev].amount + Number(!priceOK);
  const ep = analyze(edge).episodes[mapping.get(check.rev)];
  assert.equal(
    ep.results[check.mode].rows.find((c) => c.id === check.id).valid,
    ok,
  );
}
console.log(
  "DropLine verified",
  starts.length,
  "episodes,",
  r.checks.length,
  "checks,",
  cart.size,
  "carts",
);

const stressData = JSON.parse(
  html.match(
    /<script id="stressData" type="application\/json">([\s\S]*?)<\/script>/,
  )[1],
);
const [coldRaw, reuseRaw] = ["stress", "reuse"].map((key) =>
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-dropline-" + key + ".json"),
  ),
);
const reuse = JSON.parse(reuseRaw);
assert.equal(
  reuse.first,
  crypto.createHash("sha256").update(coldRaw).digest("hex"),
);
const stressRuns = [
  { worker: "cold", observations: JSON.parse(coldRaw) },
  ...reuse.runs,
];
assert.deepEqual(
  stressRuns.map((x) => x.worker),
  ["cold", "warm", "warm", "cold"],
);
const spans = [0, 150, 200, 250, 300, 400, 500];
assert.equal(stressData.length, 4);
const stressExpected = stressRuns.map(({ worker, observations: d }, i) => {
  const times = d.quotes.map((q) => q.returned - q.start).sort((a, b) => a - b);
  const n = Math.floor(times.length / 2);
  const median = times.length % 2 ? times[n] : (times[n - 1] + times[n]) / 2;
  assert.equal(median, [209.5, 9, 9, 211][i]);
  const entries = d.checks.filter((c) => c.mode === "notice");
  assert.equal(entries.length, 30);
  assert.equal(d.cap, 110000);
  assert.equal(d.frames.length, 61);
  const cases = entries.map((c, j) => {
    assert.equal(c.rev, j * 2 + 1);
    const [last, f, next] = d.frames.slice(c.rev - 1, c.rev + 2);
    assert.ok(last.amount > d.cap && f.amount <= d.cap && next.amount > d.cap);
    assert.equal(c.cause, "stream");
    assert.ok(c.at >= f.end && c.done >= c.at && c.gate >= c.done);
    if (c.paint !== null) {
      assert.equal(c.reason, "shown");
      assert.ok(c.paint >= c.gate);
      assert.equal(c.amount, f.amount);
      assert.equal(c.text, "OW-D · " + f.amount.toLocaleString("ko-KR") + "원");
    }
    return [
      next.target - f.target,
      next.begin - f.end,
      c.paint === null ? null : c.paint - f.end,
    ];
  });
  assert.deepEqual(stressData[i], { worker, median, cases });
  assert.deepEqual(
    cases.map((a) => a[0]),
    stressData[0].cases.map((a) => a[0]),
  );
  return spans.map((span) => {
    const chosen = entries.filter(
      (c) =>
        !span || d.frames[c.rev + 1].target - d.frames[c.rev].target === span,
    );
    const hit = chosen.filter(
      (c) => c.paint !== null && c.paint < d.frames[c.rev + 1].begin,
    ).length;
    const hold = chosen.filter((c) => c.paint === null).length;
    const late = chosen.length - hit - hold;
    assert.equal(chosen.length, span ? 5 : 30);
    if (!span)
      assert.deepEqual(
        [hit, late, hold],
        [
          [13, 6, 11],
          [30, 0, 0],
          [30, 0, 0],
          [14, 6, 10],
        ][i],
      );
    return [
      i + 1 + "차 · " + (worker === "warm" ? "작업자 유지" : "매번 시작"),
      hit + " / " + chosen.length + "건",
      "지연 " + late + " · 보류 " + hold,
      "카트 " + median + "ms",
    ];
  });
});
console.log("DropLine stress verified: 4 runs, 120 notices, 6 targets");
if (process.argv.includes("--data-only")) process.exit(0);

async function browserTest() {
  const browser = await require("playwright").chromium.launch({
    args: ["--disable-gpu"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const p = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (e) => errors.push(e.url()));
    p.setDefaultTimeout(4000);
    await p.setContent(html);
    const text = (id) => p.locator("#" + id).textContent();
    const methods = p.locator("#methods button"),
      tiles = p.locator("#episodes button");
    assert.equal(await methods.count(), modes.length);
    assert.equal(await tiles.count(), starts.length);
    for (const k of ["poll", "notice"]) {
      assert.equal(await text(k + "Hit"), scores[k].hit + " / 24건");
      assert.equal(
        await text(k + "Cost"),
        "카트 검산 " + scores[k].cost + "회",
      );
    }
    assert.ok((await text("about")).includes("카트 " + cart.size + "개"));
    async function fit() {
      for (const width of [
        320, 350, 375, 430, 520, 521, 550, 551, 695, 696, 768, 870, 871, 1040,
        1280,
      ]) {
        await p.setViewportSize({ width, height: 870 });
        const layout = await p.evaluate(() => [
          innerWidth === document.documentElement.scrollWidth,
          Array.from(
            document.querySelectorAll(
              "button,h1,h2,.lane,.method,.milestones>div,.trial,select",
            ),
          )
            .filter((e) => e.scrollWidth > e.clientWidth + 1)
            .map((e) => e.textContent),
        ]);
        assert.deepEqual(
          layout,
          [true, []],
          "width " + width + " " + JSON.stringify(layout),
        );
      }
    }
    await fit();
    for (const [j, span] of spans.entries()) {
      await p.locator("#stressSpan").selectOption(String(span));
      const durations = stressData.flatMap((x) =>
        x.cases.filter((a) => !span || a[0] === span).map((a) => a[1]),
      );
      assert.ok(
        (await text("stressDetail")).includes(
          Math.min(...durations) + "~" + Math.max(...durations) + "ms",
        ),
      );
      assert.deepEqual(
        await p
          .locator(
            "#stressRows h3,#stressRows strong,#stressRows p,#stressRows b",
          )
          .allTextContents(),
        stressExpected.flatMap((x) => x[j]),
      );
    }
    await p.locator("#stressSpan").press("Home");
    assert.equal(await p.locator("#stressSpan").inputValue(), "0");
    for (const [i, key] of modes.entries()) {
      const button = methods.nth(i);
      await button.press("Enter");
      assert.equal(await button.getAttribute("aria-pressed"), "true");
      const metrics = await button
        .locator(":scope > b,:scope > span:not(:first-child)")
        .allTextContents();
      assert.deepEqual(
        metrics.map(Number),
        ["hit", "cost", "hold", "stale"].map((k) => scores[key][k]),
      );
      assert.deepEqual(
        await tiles.allTextContents(),
        expected[key].map(
          (v, n) => String(n + 1).padStart(2, "0") + " " + states[v][0],
        ),
      );
      if (expected[key].some((s) => s !== "hit")) {
        await p.locator("#jump").press("Enter");
        assert.equal(
          await p.locator(".tile[aria-pressed=true].hit").count(),
          0,
        );
      }
    }
    await tiles.first().press("End");
    assert.equal(await tiles.last().getAttribute("aria-pressed"), "true");
    await tiles.last().press("Home");
    await tiles.first().press("ArrowRight");
    assert.equal(await tiles.nth(1).getAttribute("aria-pressed"), "true");
    await p.locator("#prev").press("Space");
    assert.equal(await tiles.first().getAttribute("aria-pressed"), "true");
    await p.locator("#next").click();
    await p.locator("summary").last().click();
    for (const [i, e] of episodes.entries()) {
      await tiles.nth(i).click();
      assert.match(
        await text("episodeHeading"),
        new RegExp("· " + e.entry + "판"),
      );
      assert.equal(
        await text("extent"),
        "종료까지 " + (e.until - e.start).toLocaleString("ko-KR") + "ms",
      );
      assert.deepEqual(
        await p.locator(".lane .badge").allTextContents(),
        Array.from(modes, (k) => states[expected[k][i]][1]),
      );
      assert.ok((await text("log")).includes(e.entry + "판 저장 완료"));
      const visible = await p.locator("#phases strong").allTextContents();
      const result = e.results.repair;
      const chosen =
        result.first ??
        result.rows.find((c) => c.paint !== null) ??
        result.rows[0];
      const ms = (t) =>
        t == null ? "기록 없음" : (t - e.start).toLocaleString("ko-KR") + "ms";
      assert.deepEqual(
        visible.slice(1),
        [chosen?.at, chosen?.done, chosen?.paint].map(ms),
      );
      assert.ok((await text("signals")).includes(ms(r.events[e.entry - 1].at)));
    }
    await p.locator(".lane button").nth(2).press("Space");
    assert.equal(await methods.nth(2).getAttribute("aria-pressed"), "true");
    assert.ok((await text("outcome")).includes(names[2]));
    await fit();
    assert.deepEqual(errors, []);
    console.log(
      "DropLine: offline Chromium 320–1280, keyboard and all 144 cells passed",
    );
  } finally {
    await browser.close();
  }
}
browserTest().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
