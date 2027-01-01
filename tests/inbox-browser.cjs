"use strict";
// No mail access. Import anonymous fixtures and independently check all display decisions.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync, writeFileSync } = require("node:fs");
const { resolve, dirname } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const file = resolve(
  process.argv[2] || resolve(__dirname, "../docs/inbox.ko.html"),
);
const measured = resolve(dirname(file), "../examples/inbox/measured.json");
const rawTrial = readFileSync(measured, "utf8");
const trial = JSON.parse(rawTrial);
const extra = ["grid", "exceptions"].map((id) => {
  const raw = readFileSync(
    resolve(dirname(file), "../examples/surprise/" + id + ".json"),
    "utf8",
  );
  return { id, source: id + "-data", raw, data: JSON.parse(raw) };
});
const shipping = JSON.parse(
  readFileSync(
    resolve(dirname(file), "../examples/surprise/changes.json"),
    "utf8",
  ),
);
const follow = JSON.parse(
  readFileSync(
    resolve(dirname(file), "../examples/surprise/guard.json"),
    "utf8",
  ),
);
const url = pathToFileURL(file).href;
const html = readFileSync(file, "utf8");
const policy = html
  .match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1]
  .split("; ");
for (const name of ["script", "style"]) {
  const sections = html.split("<" + name + ">");
  assert.equal(sections.length, 2);
  const src = sections[1].split("</" + name + ">")[0];
  const hash = createHash("sha256").update(src).digest("base64");
  assert.ok(policy.includes(name + "-src 'sha256-" + hash + "'"));
}
for (const name of ["default-src", "connect-src", "form-action", "base-uri"]) {
  assert.ok(policy.includes(name + " 'none'"));
}
function independent(rows) {
  const live = rows.filter(
    (r) => r.eligible && (r.revoked === null || r.revoked > 0),
  );
  const counts = { eligible: live.length, total: rows.length };
  for (const side of ["a", "b"]) {
    let hits = 0,
      unknown = 0;
    for (const r of live) {
      const { show, exact, count } = r[side];
      if (count === null) {
        unknown++;
        continue;
      }
      if (
        count !== 1 ||
        show < 0 ||
        show >= r.end ||
        (r.revoked !== null && show >= r.revoked)
      )
        continue;
      if (exact === null) unknown++;
      if (exact === true) hits++;
    }
    counts[side] = { hits, unknown };
  }
  const diff = counts.b.hits - counts.a.hits;
  counts.range = [diff - counts.a.unknown, diff + counts.b.unknown];
  return counts;
}
function checkScore(score, rows) {
  const x = independent(rows);
  assert.equal(score.total, x.total);
  assert.equal(score.eligible, x.eligible);
  assert.deepEqual(score.range, x.range);
  for (const k of ["a", "b"]) {
    assert.equal(score[k].unknown, x[k].unknown);
    assert.equal(score[k].hits, x[k].hits);
  }
  assert.equal(
    Object.values(score.paired).reduce((u, v) => u + v, 0),
    score.eligible,
  );
}
function display(show, exact, count) {
  return {
    mail: null,
    arrive: null,
    read: null,
    quote: null,
    show,
    exact,
    count,
  };
}
function universe() {
  const states = [display(null, null, null), display(null, null, 0)];
  for (const show of [-1, 0, 1, 2, 3, 4]) {
    for (const exact of [true, false, null]) {
      for (const count of [1, 2]) states.push(display(show, exact, count));
    }
  }
  const blocks = [];
  for (const revoked of [null, -1, 0, 2, 3, 4]) {
    for (const eligible of [false, true]) {
      const rows = [];
      for (const a of states) {
        for (const b of states)
          rows.push({ id: rows.length + 1, end: 3, revoked, eligible, a, b });
      }
      blocks.push(rows);
    }
  }
  return blocks;
}

async function visit(browser, width) {
  const context = await browser.newContext({
    offline: true,
    acceptDownloads: true,
    viewport: { width, height: 860 },
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const issues = [];
  page.on("pageerror", (e) => issues.push(e.message));
  page.on("request", (r) => {
    if (r.url() !== url) issues.push(r.url());
  });
  page.on("console", (m) => {
    if (m.type() === "error") issues.push(m.text());
  });
  const el = (selector) => page.locator(selector);
  const click = (id) => el("#" + id).click();
  const read = async () => page.evaluate(() => active && active.summary);
  async function layout() {
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
      true,
    );
    assert.deepEqual(
      await page.evaluate(() =>
        [...document.querySelectorAll("button,select,.metrics,.pair,#detail")]
          .filter((e) => e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1)
          .map((e) => e.id || e.className),
      ),
      [],
    );
  }
  async function upload(raw, valid = true) {
    await el("#file").setInputFiles({
      name: "private-file-name.json",
      mimeType: "application/json",
      buffer: Buffer.from(raw),
    });
    await page.waitForFunction(
      () =>
        !document
          .getElementById("status")
          .textContent.includes("읽고 있습니다"),
    );
    assert.equal(await el("#results").isVisible(), valid);
    assert.equal(await el("#status.error").count(), valid ? 0 : 1);
    assert.equal(await el("#file").inputValue(), "");
    assert.doesNotMatch(
      await el("body").innerText(),
      /private-file-name|dummy-secret/,
    );
  }
  async function download(id) {
    const promise = page.waitForEvent("download");
    await click(id);
    const item = await promise;
    const output = JSON.parse(readFileSync(await item.path(), "utf8"));
    await item.delete();
    return output;
  }
  await page.goto(url);
  const initial = await read();
  assert.deepEqual(initial.range, [1, 3]);
  assert.equal(initial.a.hits, 2);
  assert.equal(initial.b.hits, 4);
  assert.deepEqual(initial.paired, {
    both: 1,
    onlyA: 1,
    onlyB: 2,
    neither: 1,
    unknown: 2,
  });
  assert.deepEqual(initial.a.issues, [1, 0, 2, 1, 0, 1, 1, 0, 1]);
  assert.deepEqual(initial.b.issues, [1, 0, 1, 0, 1, 0, 1, 0, 0]);
  assert.deepEqual(
    initial.intervals.map((r) => r.n),
    [7, 7, 7, 5, 4],
  );
  assert.deepEqual(
    initial.intervals.map((r) => [r.crossA, r.crossB]),
    [
      [0, 0],
      [1, 1],
      [2, 0],
      [0, 0],
      [0, 0],
    ],
  );
  assert.deepEqual(initial.intervals[2].a, { p50: 570, p90: 2770 });
  assert.deepEqual(initial.intervals[2].b, { p50: 100, p90: 450 });
  await layout();
  await el("#quantile").selectOption("90");
  assert.match(await el("#intervals").innerText(), /2,770/);
  await el("#how summary").click();
  await el("#missing").evaluate((e) => (e.parentElement.open = true));
  await layout();
  await click("next");
  assert.equal(await el(".pair").count(), 1);
  await click("prev");
  await el(".pair").nth(2).click();
  assert.match(await el("#detail").innerText(), /3번/);
  for (const [value, n] of [
    ["diff", 3],
    ["unknown", 2],
    ["risk", 3],
    ["none", 3],
    ["late", 1],
  ]) {
    await el("#filter").selectOption(value);
    assert.equal(await el(".pair").count(), n);
  }
  const summary = await download("save");
  assert.deepEqual(summary.intervals, initial.intervals);
  assert.equal(JSON.stringify(summary).includes('"id"'), false);
  const shell = await download("template");
  assert.deepEqual(shell, [
    {
      id: 1,
      end: 3000,
      eligible: true,
      revoked: null,
      a: display(null, null, null),
      b: display(null, null, null),
    },
  ]);
  await click("clear");
  assert.equal(await read(), null);
  assert.equal(await el("#ledger").textContent(), "");
  assert.equal(await el("#detail").textContent(), "");
  await upload(JSON.stringify(shell));
  checkScore(await read(), shell);
  assert.deepEqual((await read()).range, [-1, 1]);
  const basic = shell[0];
  const noLive = [{ ...basic, revoked: 0 }];
  await upload(JSON.stringify(noLive));
  assert.equal((await read()).eligible, 0);
  await el("#filter").selectOption("unknown");
  assert.match(await el("#detail").innerText(), /없습니다/);
  const extreme = {
    id: 100000,
    end: 604800000,
    eligible: true,
    revoked: null,
    a: {
      mail: -86400000,
      arrive: 600000000,
      read: 600000001,
      quote: 604799999,
      show: 604800000,
      exact: null,
      count: 100000,
    },
    b: {
      mail: -1,
      arrive: 550000000,
      read: 603000000,
      quote: 604799998,
      show: 604799999,
      exact: true,
      count: 1,
    },
  };
  await upload(JSON.stringify([extreme]));
  await layout();
  checkScore(await read(), [extreme]);
  const absent = [
    {
      ...basic,
      a: { ...basic.a, mail: 15, read: 55 },
      b: { ...basic.b, mail: 25, arrive: 30, read: 70 },
    },
  ];
  await upload(JSON.stringify(absent));
  assert.deepEqual(
    (await read()).intervals.map((r) => r.n),
    [1, 0, 0, 0, 0],
  );
  if (width === 360 || width === 1280) {
    const edge = { ...basic, a: { ...basic.a, mail: 1, arrive: 4, quote: 7 } };
    const row = (data) => JSON.stringify([{ ...basic, ...data }]);
    const path = (data) => row({ a: { ...basic.a, ...data } });
    const bad = [
      "{",
      "[]",
      JSON.stringify([basic, basic]),
      JSON.stringify([edge]).replace('"id":1', '"id":1,"id":1'),
      JSON.stringify([edge]).replace('"mail":1', '"mail":1e0'),
      row({ id: 0 }),
      row({ end: 0 }),
      row({ revoked: false }),
      row({ id: "dummy-secret" }),
      row({ eligible: 0 }),
      row({ z: "dummy-secret" }),
      row({ b: null }),
      path({ token: "dummy-secret" }),
      path({ quote: -86400001 }),
      path({ mail: 13, read: 11 }),
      path({ count: true }),
      path({ show: 0, count: 0 }),
      path({ count: 1 }),
      path({ count: 0, exact: false }),
      path({ count: 1, show: 2, exact: 0 }),
      path({ count: -1 }),
      Buffer.from([0xff, 0xf8]),
      Buffer.alloc(2097153),
    ];
    for (const blob of bad) await upload(blob, false);
    const block = Array.from({ length: 4096 }, (_, i) => ({
      ...basic,
      id: i + 1,
    }));
    await upload(JSON.stringify(block));
    assert.equal((await read()).eligible, 4096);
    await layout();
    await upload(JSON.stringify([...block, { ...basic, id: 4097 }]), false);
  }
  let checked = 0;
  for (const rows of universe()) {
    const report = await page.evaluate(
      (raw) => analyze(validate(raw)).summary,
      JSON.stringify(rows),
    );
    checkScore(report, rows);
    checked += rows.length;
  }
  await click("measured");
  assert.match(await el("#status").innerText(), /WooCommerce.*IMAP IDLE/);
  assert.equal(
    await page.evaluate(
      () => document.querySelector("#trial").content.textContent,
    ),
    JSON.stringify(trial),
  );
  assert.deepEqual(
    await page.evaluate(() => active.list.map(({ r }) => r)),
    trial,
  );
  const observed = await read();
  checkScore(observed, trial);
  assert.deepEqual(
    [observed.total, observed.eligible, observed.a.hits, observed.b.hits],
    [24, 20, 6, 15],
  );
  assert.deepEqual(observed.range, [9, 10]);
  await layout();
  await el("#filter").selectOption("unknown");
  assert.equal(await el(".pair").count(), 1);
  assert.match(await el("#detail").innerText(), /1번/);
  await upload(rawTrial);
  assert.deepEqual(await read(), observed);
  await layout();
  for (const { id, source, data, raw } of extra) {
    await click(id);
    assert.equal(await el(".cases [aria-pressed=true]").count(), 1);
    assert.equal(await el("#" + id).getAttribute("aria-pressed"), "true");
    assert.match(
      await el("#status").innerText(),
      /임시 매장.*가상 화면.*두 번/,
    );
    assert.equal(
      await page.evaluate(
        (key) => document.getElementById(key).content.textContent,
        source,
      ),
      JSON.stringify(data),
    );
    assert.deepEqual(
      await page.evaluate(() => active.list.map(({ r }) => r)),
      data,
    );
    const score = await read();
    checkScore(score, data);
    assert.deepEqual(
      [score.total, score.eligible, score.a.hits, score.b.hits],
      id === "grid" ? [24, 24, 12, 24] : [8, 6, 2, 3],
    );
    assert.deepEqual(score.range, id === "grid" ? [12, 12] : [1, 1]);
    assert.doesNotMatch(await el("#gap").innerText(), /~/);
    await layout();
    await el("#filter").selectOption("diff");
    if (id === "exceptions")
      assert.match(await el("#detail").innerText(), /32번/);
    await upload(raw);
    assert.equal(await el(".cases [aria-pressed=true]").count(), 0);
    assert.deepEqual(await read(), score);
  }
  await click("change");
  assert.equal(await el("#tune").isVisible(), true);
  assert.deepEqual(
    await page.evaluate(() =>
      JSON.parse(document.querySelector("#change-data").content.textContent),
    ),
    shipping,
  );
  assert.deepEqual(
    await page.evaluate(() =>
      JSON.parse(document.querySelector("#guard-data").content.textContent),
    ),
    follow,
  );
  assert.equal(follow.length, 16);
  const methods = Object.keys(shipping[0].lanes);
  assert.equal(methods.length, 8);
  assert.equal(shipping.length, 28);
  const choose = (all, l, r) =>
    all.map(({ id, end, eligible, revoked, lanes }) => ({
      id,
      end,
      eligible,
      revoked,
      a: lanes[l].trace,
      b: lanes[r].trace,
    }));
  const groups = {
    guard: follow,
    grid: shipping.slice(0, 16),
    extra: shipping.slice(16),
    quiet: shipping.slice(0, 16).filter((_, i) => i % 2 === 0),
    noise: shipping.slice(0, 16).filter((_, i) => i % 2 === 1),
  };
  checkScore(await read(), choose(groups.grid, "bell", "copy"));
  await layout();
  await el("#cohort").selectOption("guard");
  checkScore(await read(), choose(follow, "blend", "guard"));
  await layout();
  await el("#cohort").selectOption("noise");
  checkScore(await read(), choose(groups.noise, "bell", "copy"));
  // Exercise every pair of methods, both directions and same-method controls.
  const cases = await page.evaluate(
    ([primary, secondary]) => {
      const results = [];
      for (const group of ["guard", "grid", "extra", "quiet", "noise"]) {
        const keys = group === "guard" ? secondary : primary;
        document.getElementById("cohort").value = group;
        for (const l of keys)
          for (const r of keys) {
            document.getElementById("left").value = l;
            document.getElementById("right").value = r;
            compareChanges();
            results.push({
              group,
              l,
              r,
              score: active.summary,
              cost: [...document.querySelectorAll("#spend strong")].map(
                (x) => x.textContent,
              ),
            });
          }
      }
      return results;
    },
    [methods, Object.keys(follow[0].lanes)],
  );
  assert.equal(cases.length, 320);
  for (const { group, l, r, score, cost } of cases) {
    const rows = groups[group];
    checkScore(score, choose(rows, l, r));
    assert.deepEqual(
      cost,
      [l, r].map(
        (k) =>
          "견적 " +
          rows.reduce((a, x) => a + x.lanes[k].starts.length, 0) +
          "회",
      ),
    );
  }
  await el("#left").selectOption("adaptive");
  await el("#right").selectOption("tag");
  await el("#cohort").selectOption("extra");
  checkScore(await read(), choose(groups.extra, "adaptive", "tag"));
  assert.match(await el("#detail").innerText(), /가격 메일이 없었습니다/);
  await layout();
  await el("#tune summary").click();
  const saved = await download("savePair");
  assert.deepEqual(saved, choose(groups.extra, "adaptive", "tag"));
  await upload(JSON.stringify(saved));
  checkScore(await read(), saved);
  assert.equal(await el("#tune").isVisible(), false);
  assert.equal(await el("#spend").innerText(), "");
  assert.doesNotMatch(
    await el("#detail").innerText(),
    /가격 메일이 없었습니다/,
  );
  await click("sample");
  assert.deepEqual(await read(), initial);
  assert.equal(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
  assert.deepEqual(issues, []);
  await context.close();
  console.log(
    width +
      "px, " +
      checked +
      " display pairs, 320 shipping comparisons, imports, evidence bounds, timing, export, and offline checks passed",
  );
}
(async () => {
  const browser = await chromium.launch();
  try {
    // Only an explicit --sync updates the inert JSON template. Keep CSP hashes intact.
    if (process.argv[3] === "--sync") {
      const page = await browser.newPage({ offline: true });
      await page.goto(url);
      const templates = [
        { source: "trial", raw: rawTrial, data: trial },
        ...extra,
        { source: "change-data", data: shipping },
        { source: "guard-data", data: follow },
      ];
      let updated = html;
      for (const { source, raw, data } of templates) {
        if (source !== "change-data" && source !== "guard-data")
          await page.evaluate((raw) => validate(raw), raw);
        const target = new RegExp(
          '<template id="' + source + '">.*?</template>',
          "g",
        );
        assert.equal(updated.match(target)?.length, 1);
        const literal = JSON.stringify(data);
        assert.ok(!literal.includes("<"));
        updated = updated.replace(
          target,
          () => '<template id="' + source + '">' + literal + "</template>",
        );
      }
      await page.close();
      if (updated !== html) writeFileSync(file, updated);
    }
    for (const width of [320, 360, 768, 1280]) await visit(browser, width);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
