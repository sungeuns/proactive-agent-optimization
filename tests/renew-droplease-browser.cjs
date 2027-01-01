"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  crypto = require("node:crypto"),
  vm = require("node:vm");
const root = path.resolve(__dirname, "..");
const pageFile = path.join(root, "docs/renew-droplease.ko.html");
const doc = fs.readFileSync(pageFile, "utf8");
const raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-droplease.json"),
);
const source = JSON.parse(raw);
assert.match(doc, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  doc,
  /\b(?:localStorage|sessionStorage|fetch|WebSocket|XMLHttpRequest|sendBeacon|innerHTML)\b/,
);
const record = JSON.parse(
  doc.match(
    /<script type="application\/json" id="leaseData">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(record.sha, crypto.createHash("sha256").update(raw).digest("hex"));
const sandbox = { window: {} };
vm.runInNewContext(
  doc.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  sandbox,
);
new vm.Script(doc.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { names, analyze, split, expiry, score } = sandbox.window.dropLease;
const modes = [
  "quiet",
  "html",
  "t250",
  "t600",
  "t1000",
  "swap",
  "lease",
  "guard",
  "markup",
];
const scenes = {
  same: [105000, 1, 0],
  feeEdge: [105000, 1, 5000],
  feeHigh: [105000, 1, 5001],
  sold: [105000, 0, 0],
};
const crossed = { 0: 680, 320: 1100, 680: 0, 1100: 320 };
assert.equal(record.cap, 110000);
assert.deepEqual(record.modes, modes);
assert.equal(record.cases.length, 40);
assert.equal(source.runs.length, 2);
const groups = analyze(record);
const blank = () => ({
  ok: 0,
  wrong: 0,
  hidden: 0,
  off: 0,
  mismatch: 0,
  invalid: 0,
});
const expected = [false, true].map(() => ({
  observed: 0,
  eligible: 0,
  editing: 0,
  unknown: 0,
  rows: modes.map(blank),
  cases: [],
}));
const format = (x) => x.toLocaleString("ko-KR");
const ms = (x) => format(x) + "ms";
const ratio = (m, n) => ((m.ok * 100) / n).toFixed(1) + "%";
const identity = (c) => [c.scene, c.span, c.breach].join(":");
const ages = [[], []];
let serial = 0;
for (const [shopIndex, shop] of source.runs.entries()) {
  assert.equal(shop.shop, shopIndex + 1);
  assert.deepEqual(shop.modes, modes);
  assert.equal(shop.cases.length, 20);
  assert.equal(new Set(shop.cases.map(identity)).size, 20);
  for (const [idx, c] of shop.cases.entries()) {
    const pair = source.runs[1 - shopIndex].cases[19 - idx];
    assert.equal(identity(c), identity(pair));
    assert.notEqual(c.restart, pair.restart);
    assert.deepEqual(c.errors, []);
    assert.equal(c.swap, crossed[c.span]);
    if (c.breach) assert.equal(c.span, 1100);
    assert.equal(c.until, c.quote.end + c.span);
    assert.equal(c.closed, c.quote.end + 1800);
    assert.deepEqual(
      [c.initial.price, c.initial.stock, c.initial.fee],
      [105000, 1, 0],
    );
    assert.deepEqual(
      [c.change.price, c.change.stock, c.change.fee],
      scenes[c.scene],
    );
    assert.equal(c.quote.amount, 105000);
    assert.equal(c.quote.version, c.initial.version);
    assert.equal(c.fresh.version, c.change.version);
    assert.equal(
      c.fresh.amount,
      c.change.stock ? c.change.price + c.change.fee : null,
    );
    assert.ok(
      c.quote.end <= c.cut &&
        c.cut <= c.requested &&
        c.requested <= c.change.begin &&
        c.change.begin <= c.change.end &&
        c.change.end <= c.resume &&
        c.resume < c.stop,
    );
    if (c.breach) assert.ok(c.change.end < c.until);
    else assert.ok(c.requested >= c.until);
    assert.equal(c.requests.length, 2);
    assert.ok(c.requests[0].at < c.cut && c.requests[1].at >= c.resume);
    const failures = c.worker.filter((w) => w.op === "failed");
    assert.equal(failures.length, 2);
    for (const f of failures)
      assert.ok(f.error === "ECONNREFUSED" && f.at >= c.cut && f.at < c.resume);
    assert.deepEqual(
      c.updates.map((x) => x.kind),
      c.restart
        ? ["first", "down", "off", "back", "fresh"]
        : ["first", "down", "fresh"],
    );
    for (const u of c.updates) {
      assert.equal(
        u.parsed,
        u.kind === "off" ? null : u.kind === "fresh" ? c.closed : c.until,
      );
    }
    if (c.restart) {
      assert.ok(
        c.killed > c.cut && c.killed < c.restored && c.restored < c.resume,
      );
      const loaded = c.worker.find((w) => w.op === "loaded");
      assert.ok(loaded);
      assert.equal(loaded.watch.offer.end, c.quote.end);
      assert.equal(loaded.watch.offer.until, c.until);
      assert.notEqual(loaded.pid, c.worker[0].pid);
    } else {
      assert.equal(c.killed, null);
      assert.equal(c.restored, null);
    }
    const p = record.cases[serial++];
    assert.equal(p.shop, shop.shop);
    for (const k of ["breach", "scene", "span", "swap", "restart"])
      assert.equal(p[k], c[k]);
    for (const k of ["price", "stock", "fee"]) assert.equal(p[k], c.change[k]);
    for (const k of ["resume", "closed", "until", "killed", "restored"])
      assert.equal(p[k], c[k] === null ? null : c[k] - c.cut);
    assert.equal(p.quote, c.quote.end - c.cut);
    assert.equal(p.initial, c.quote.amount);
    assert.equal(p.begin, c.change.begin - c.cut);
    assert.equal(p.end, c.change.end - c.cut);
    assert.equal(p.samples.length, c.samples.length);
    assert.ok(c.samples.some((v) => v.at < c.cut));
    assert.ok(c.samples.some((v) => v.phase === "fresh"));
    for (const [i, s] of c.samples.entries()) {
      if (i > 0) assert.ok(c.samples[i - 1].at <= s.at);
      assert.equal(p.samples[i][0], s.at - c.cut);
      assert.deepEqual(record.views[p.samples[i][1]], s.values);
      assert.equal(s.values.length, 9);
      assert.equal(s.values[6], s.values[8]);
      if (s.phase === "off") assert.ok(s.values.every((v) => v === null));
      if (s.phase === "fresh") {
        const value =
          c.fresh.amount !== null && c.fresh.amount <= 110000
            ? c.fresh.amount
            : null;
        assert.ok(s.values.every((v) => v === value));
      }
    }
    const g = expected[Number(c.breach)],
      entry = groups[Number(c.breach)].entries.find(
        (r) => identity(r) === identity(c) && r.shop === shop.shop,
      );
    const rows = modes.map(blank),
      segments = modes.map(() => []);
    let cursor = -1,
      observed = 0,
      unknown = 0,
      editing = 0,
      eligible = 0;
    // Count each integer millisecond separately, keeping the pre-cut sample until
    // the next observation or its 50ms evidence horizon. Do not synthesize a blank.
    for (let t = c.cut; t < c.resume; t++) {
      while (cursor + 1 < c.samples.length && c.samples[cursor + 1].at <= t)
        cursor++;
      const sample = c.samples[cursor];
      const writing = t >= c.change.begin && t < c.change.end;
      const fresh = sample && t - sample.at < 50;
      const ground = t < c.change.begin ? c.initial : c.change;
      const target =
        ground.stock === 1 && ground.price + ground.fee <= 110000
          ? ground.price + ground.fee
          : null;
      const skip = writing ? "edit" : !fresh ? "unknown" : null;
      if (writing) editing++;
      else if (!fresh) unknown++;
      else {
        observed++;
        if (target !== null) eligible++;
        if (!["start", "off"].includes(sample.phase)) {
          const a = sample.phase === "first" ? -1 : sample.at - c.quote.end;
          const arr = ages[Number(c.breach)];
          const atAge = arr[a + 1] ?? (arr[a + 1] = { valid: 0, wrong: 0 });
          atAge[target === 105000 ? "valid" : "wrong"]++;
        }
      }
      for (const [i, m] of rows.entries()) {
        const value = skip ? undefined : sample.values[i];
        const name =
          skip ??
          (value === null
            ? target === null
              ? "off"
              : "hidden"
            : value === target
              ? "ok"
              : "wrong");
        if (!skip) {
          m[name]++;
          if (name === "wrong") m[target === null ? "invalid" : "mismatch"]++;
        }
        const chain = segments[i],
          prior = chain.at(-1);
        if (prior && prior.name === name && prior.value === value) prior.to++;
        else chain.push({ from: t - c.cut, to: t - c.cut + 1, name, value });
      }
    }
    assert.equal(entry.observed, observed);
    assert.equal(entry.eligible, eligible);
    assert.equal(entry.unknown, unknown);
    assert.equal(entry.editing, editing);
    assert.equal(observed + editing + unknown, c.resume - c.cut);
    g.observed += observed;
    g.eligible += eligible;
    g.editing += editing;
    g.unknown += unknown;
    for (const [i, k] of modes.entries()) {
      assert.deepEqual({ ...entry.counts[k] }, rows[i]);
      assert.deepEqual(
        Array.from(split(entry, i), (item) => ({ ...item })),
        segments[i],
      );
      for (const key of Object.keys(rows[i])) g.rows[i][key] += rows[i][key];
      const ttl = [
        0,
        c.closed,
        c.quote.end + 250,
        c.quote.end + 600,
        c.quote.end + 1000,
        c.quote.end + c.swap,
        c.until,
        c.until - 50,
        c.until,
      ][i];
      assert.equal(expiry(entry, k), i ? ttl - c.cut : 0);
    }
    g.cases.push({ ...p, segments });
  }
}
for (const [n, g] of expected.entries()) {
  assert.equal(g.cases.length, n ? 8 : 32);
  for (const field of ["observed", "eligible", "editing", "unknown"])
    assert.equal(g[field], groups[n][field]);
  for (const [i, k] of modes.entries()) {
    const row = g.rows[i];
    assert.deepEqual({ ...groups[n].byMode[k] }, row);
    assert.equal(g.eligible, row.ok + row.hidden + row.mismatch);
    assert.equal(row.wrong, row.invalid + row.mismatch);
    assert.equal(g.observed, row.ok + row.wrong + row.hidden + row.off);
  }
  assert.deepEqual(g.rows[6], g.rows[8]);
  const replay = sandbox.window.dropLease.replay(groups[n], modes);
  const histogram = ages[n];
  let best = 0;
  for (let t = 0; t <= 1800; t++) {
    const row = histogram
      .slice(0, t + 1)
      .reduce((r, v) => ({ ok: r.ok + v.valid, wrong: r.wrong + v.wrong }), {
        ok: 0,
        wrong: 0,
      });
    assert.deepEqual({ ...replay.series[t] }, { ttl: t, ...row });
    if (!row.wrong) best = t;
  }
  assert.equal(replay.best.ttl, best);
  assert.equal(replay.average, n ? 1100 : 525);
  for (const [i, ms] of [0, 1800, 250, 600, 1000].entries()) {
    assert.equal(replay.series[ms].ok, g.rows[i].ok);
    assert.equal(replay.series[ms].wrong, g.rows[i].wrong);
  }
  g.replay = replay;
}
assert.deepEqual(
  expected[0].cases.map((c) => c.span).sort(),
  expected[0].cases.map((c) => c.swap).sort(),
);
// Hand-check an interval that crosses the cut and a second that expires before
// the next sample. Include a period of invalid price and an excluded write.
const fixture = score(
  {
    initial: 105000,
    resume: 100,
    begin: 20,
    end: 30,
    price: 105000,
    fee: 5001,
    stock: 1,
    samples: [
      [-10, 0],
      [55, 1],
    ],
  },
  [[105000], [null]],
  ["quiet"],
  110000,
);
assert.equal(fixture.counts.quiet.ok, 20);
assert.equal(fixture.counts.quiet.invalid, 10);
assert.equal(fixture.counts.quiet.off, 45);
assert.equal(fixture.editing, 10);
assert.equal(fixture.unknown, 15);
console.log(
  "DropLease verified",
  record.cases.length,
  "cases, 9 modes; observed and eligible ms",
  expected.map((g) => [g.observed, g.eligible]),
);
if (process.argv.includes("--data-only")) process.exit(0);

async function browserTest() {
  const browser = await require("playwright").chromium.launch({
    args: ["--disable-gpu"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const errors = [];
    page.setDefaultTimeout(4500);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (e) => errors.push(e.url()));
    await page.setContent(doc);
    const text = (id) => page.locator("#" + id).textContent();
    const scores = page.locator("#ranking button");
    assert.equal(await scores.count(), 9);
    assert.equal(await page.locator("#lanes .lane").count(), 9);
    assert.ok(
      (await text("keyResult")).includes(
        ratio(expected[0].rows[6], expected[0].eligible),
      ),
    );
    async function dimensions() {
      for (const width of [
        320, 340, 360, 361, 375, 430, 500, 501, 525, 615, 710, 711, 768, 860,
        861, 910, 911, 1024, 1050, 1051, 1120, 1280,
      ]) {
        await page.setViewportSize({ width, height: 900 });
        const dims = await page.evaluate(() => [
          innerWidth === document.documentElement.scrollWidth,
          [
            ...document.querySelectorAll(
              "button,select,h1,h2,h3,.score span,.lane,.simrow,.fact dd,output,.kpis dd,.detail",
            ),
          ]
            .filter((node) => node.scrollWidth > node.clientWidth + 1)
            .map((e) => e.textContent.slice(0, 120)),
        ]);
        assert.deepEqual(
          dims,
          [true, []],
          width + "px " + JSON.stringify(dims),
        );
      }
    }
    await dimensions();
    for (const [n, g] of expected.entries()) {
      const button = page.locator(n ? "#early" : "#normal");
      await button.press("Enter");
      assert.equal(await button.getAttribute("aria-pressed"), "true");
      assert.equal(await page.locator("#span").isDisabled(), Boolean(n));
      assert.ok((await text("denominator")).includes(ms(g.eligible)));
      assert.ok((await text("parity")).includes("0ms"));
      for (const [i, k] of modes.entries()) {
        const b = scores.nth(i),
          m = g.rows[i];
        await b.press("Space");
        assert.equal(await b.getAttribute("aria-pressed"), "true");
        assert.equal(await text("strategy"), names[k]);
        assert.equal(
          await text("current"),
          names[k] + " · " + (await text("elapsed")),
        );
        assert.deepEqual(
          await b.locator(":scope>span:not(.stack),:scope>b").allTextContents(),
          [names[k], ratio(m, g.eligible), format(m.wrong), format(m.hidden)],
        );
        assert.deepEqual(
          await page.locator(".kpis dd").allTextContents(),
          [m.ok, m.hidden, m.mismatch, m.invalid].map(ms),
        );
      }
      for (const [id, ttl] of [
        ["best", g.replay.best.ttl],
        ["average", g.replay.average],
      ]) {
        await page.locator("#" + id).press("Enter");
        assert.equal(await text("fixedTime"), ms(ttl));
        assert.equal(await text("fixedGood"), ms(g.replay.series[ttl].ok));
        assert.equal(await text("fixedBad"), ms(g.replay.series[ttl].wrong));
      }
      const slider = page.locator("#ttl");
      await slider.press("Home");
      assert.equal(await text("fixedGood"), ms(g.rows[0].ok));
      await slider.press("End");
      assert.equal(await text("fixedBad"), ms(g.rows[1].wrong));
      const mismatches = await page.evaluate((list) => {
        const el = (id) => document.getElementById(id);
        const errors = [];
        for (const r of list) {
          for (const k of ["scene", "span", "shop"]) {
            el(k).value = String(r[k]);
            el(k).dispatchEvent(new Event("change"));
          }
          const times = new Set([0, r.resume - 1, r.begin, r.end]);
          for (const chain of r.segments)
            for (const span of chain) {
              times.add(span.from);
              times.add(span.to - 1);
            }
          if (Number(el("moment").max) !== r.resume - 1)
            errors.push([r.shop, r.scene, "end"]);
          if (el("atRestore").disabled === r.restart)
            errors.push([r.shop, r.scene, "restart"]);
          if (el("atQuote").disabled !== r.until <= 0)
            errors.push([r.shop, r.scene, "lease"]);
          const nodes = [...document.querySelectorAll("#lanes output")];
          for (const t of times) {
            if (t < 0 || t >= r.resume) continue;
            el("moment").value = String(t);
            el("moment").dispatchEvent(new Event("input"));
            for (const [i, chain] of r.segments.entries()) {
              const s = chain.find((x) => x.from <= t && t < x.to);
              const label =
                s.name === "edit"
                  ? "변경 중"
                  : s.name === "unknown"
                    ? "미관측"
                    : s.value === null
                      ? "빈칸"
                      : s.value.toLocaleString("ko-KR") + "원";
              if (
                !nodes[i].classList.contains(s.name) ||
                nodes[i].textContent !== label
              )
                errors.push([
                  r.shop,
                  r.scene,
                  r.span,
                  t,
                  i,
                  s.name,
                  label,
                  nodes[i].textContent,
                ]);
            }
          }
        }
        return errors;
      }, g.cases);
      assert.deepEqual(mismatches, []);
      await page.locator("#atChange").press("Enter");
      const sample = g.cases.at(-1);
      assert.equal(await text("elapsed"), ms(sample.end));
      await page.locator("#moment").press("Home");
      await page.locator("#moment").press("ArrowRight");
      assert.equal(await text("elapsed"), "1ms");
      await page.locator("#moment").press("End");
      assert.equal(await text("elapsed"), ms(sample.resume - 1));
    }
    await page.locator("#counter").press("Enter");
    assert.equal(
      await page.locator("#normal").getAttribute("aria-pressed"),
      "true",
    );
    await page.locator("#inspect").press("Space");
    assert.equal(
      await page.evaluate(() => document.activeElement.id),
      "moment",
    );
    await page.locator("#shop").selectOption("1");
    const normal = expected[0].cases.find(
      (c) => c.shop === 1 && c.span === 320 && c.scene === "feeHigh",
    );
    await page.locator("#atRestore").press("Enter");
    assert.equal(await text("elapsed"), ms(normal.restored));
    await page.locator("#atQuote").press("Space");
    assert.equal(await text("elapsed"), ms(normal.until));
    await page.locator("summary").press("Enter");
    await dimensions();
    assert.deepEqual(errors, []);
    console.log(
      "DropLease Chromium 320–1280, keyboard, both cohorts and all 360 timelines passed",
    );
  } finally {
    await browser.close();
  }
}
browserTest().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
