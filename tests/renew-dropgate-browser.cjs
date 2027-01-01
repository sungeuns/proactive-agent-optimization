"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  crypto = require("node:crypto"),
  vm = require("node:vm"),
  assert = require("node:assert/strict");
const root = path.resolve(__dirname, ".."),
  src = path.join(root, "docs/renew-dropgate.ko.html");
const html = fs.readFileSync(src, "utf8");
const raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-dropgate.json"),
);
const source = JSON.parse(raw);
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:localStorage|sessionStorage|sendBeacon|fetch|XMLHttpRequest|WebSocket|innerHTML)\b/,
);
const record = JSON.parse(
  html.match(
    /<script type="application\/json" id="record">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(record.sha, crypto.createHash("sha256").update(raw).digest("hex"));
const context = { window: {} };
vm.runInNewContext(
  html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
  context,
);
new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const { analyze, slices, labels, states } = context.window.dropGate;
const modes = [
  "price",
  "stock",
  "fast",
  "after",
  "early",
  "pause",
  "lag",
  "loss",
  "gap",
  "repair",
];
const scenes = {
  sold: [105000, 0, 0],
  feeHigh: [105000, 1, 5001],
  feeEdge: [105000, 1, 5000],
  cheaper: [100000, 1, 0],
  unchanged: [105000, 1, 0],
  restock: [105000, 1, 0],
  waive: [105000, 1, 0],
  raise: [120000, 1, 0],
};
const stages = ["start", "change", "recover", "close"];
const leads = [15, 40, 75];
assert.equal(record.cap, 110000);
assert.deepEqual(record.modes, modes);
assert.equal(source.runs.length, 2);
assert.equal(record.runs.length, source.runs.length);
const { periods, stats, hours } = analyze(record);
const expected = [],
  durations = { stable: 0, eligible: 0, editing: 0, observed: 0 };
const blank = () => ({
  checks: 0,
  wrongEligible: 0,
  wrong: 0,
  exact: 0,
  hidden: 0,
  eligible: 0,
  empty: 0,
});
const totals = modes.map(blank);
let heads = 0;
const signature = (r) =>
  r.states
    .slice(1)
    .filter((s) => s.stage === "start")
    .map((s) => [s.scene, s.lead]);
assert.deepEqual(
  signature(source.runs[0]),
  signature(source.runs[1]).reverse(),
);
for (const [i, run] of source.runs.entries()) {
  const copy = record.runs[i],
    base = run.states[1].begin;
  assert.equal(run.shop, i + 1);
  assert.equal(copy.shop, run.shop);
  assert.deepEqual(run.modes, modes);
  assert.equal(run.cap, record.cap);
  assert.equal(copy.stop, run.stop - base);
  assert.deepEqual(copy.omitted, run.omitted);
  assert.deepEqual(
    copy.checks,
    run.checks.map((v) => v.mode),
  );
  assert.equal(copy.heads, run.heads.length);
  assert.equal(copy.carts, run.quotes.length);
  assert.equal(copy.carts, new Set(run.checks.map((c) => c.id)).size);
  assert.equal(
    copy.heads,
    run.requests.filter((t) => t.url === "/current").length,
  );
  assert.equal(
    copy.checks.length,
    run.requests.filter((t) => t.url === "/cart").length,
  );
  heads += copy.heads;
  for (const c of run.checks) totals[modes.indexOf(c.mode)].checks++;
  assert.equal(run.states.length, 97);
  assert.equal(copy.states.length, run.states.length);
  assert.equal(copy.samples.length, run.samples.length);
  assert.deepEqual(run.errors, []);
  assert.equal(new Set(signature(run).map(String)).size, 24);
  for (const [i, s] of run.samples.entries()) {
    const [at, v] = copy.samples[i];
    assert.equal(at, s.at - base);
    assert.deepEqual(copy.views[v], s.values);
    assert.equal(s.values.length, 10);
    if (i) assert.ok(s.at >= run.samples[i - 1].at);
    assert.ok(
      s.values.every(
        (x) => x === null || (Number.isInteger(x) && x <= record.cap && x > 0),
      ),
    );
  }
  let cursor = -1;
  for (const [j, s] of run.states.entries()) {
    const mirror = copy.states[j];
    for (const k of [
      "scene",
      "stage",
      "lead",
      "version",
      "price",
      "stock",
      "fee",
    ])
      assert.equal(mirror[k], s[k]);
    assert.equal(mirror.begin, s.begin - base);
    assert.equal(mirror.end, s.end - base);
    if (!j) continue;
    const row = periods[expected.length];
    assert.equal(s.version, run.states[0].version + j);
    assert.equal(s.stage, stages[(j - 1) % 4]);
    assert.ok(leads.includes(s.lead) && s.scene in scenes);
    assert.equal(
      run.omitted.includes(s.version),
      (j - 1) % 4 === leads.indexOf(s.lead),
    );
    const initial =
      s.scene === "restock"
        ? [105000, 0, 0]
        : s.scene === "waive"
          ? [105000, 1, 6000]
          : [105000, 1, 0];
    assert.deepEqual(
      [s.price, s.stock, s.fee],
      [initial, scenes[s.scene], [105000, 1, 0], [120000, 1, 0]][(j - 1) % 4],
    );
    const end = run.states[j + 1]?.begin ?? run.stop;
    assert.ok(s.begin <= s.end && s.end < end);
    assert.equal(row.duration, end - s.end);
    durations.stable += end - s.end;
    durations.editing += s.end - s.begin;
    const total = s.price + s.fee,
      eligible = s.stock === 1 && total <= run.cap;
    const metrics = modes.map(blank),
      segments = modes.map(() => []);
    let observed = 0;
    // Independent discrete oracle. At each integer millisecond the latest sample
    // is usable through age 49 only. Writes and the baseline never enter this loop.
    for (let t = s.end; t < end; t++) {
      while (cursor + 1 < run.samples.length && run.samples[cursor + 1].at <= t)
        cursor++;
      const sample = run.samples[cursor];
      const measured = sample && t - sample.at < 50;
      if (measured) observed++;
      for (let k = 0; k < 10; k++) {
        const m = metrics[k],
          chain = segments[k],
          value = measured ? sample.values[k] : undefined;
        const key = !measured
          ? "unknown"
          : value === null
            ? eligible
              ? "hidden"
              : "empty"
            : eligible && value === total
              ? "exact"
              : "wrong";
        const part = chain.at(-1);
        if (part && part.value === value) part.to++;
        else chain.push({ from: t - s.end, to: t - s.end + 1, value, key });
        if (!measured) continue;
        m[key]++;
        if (eligible) {
          m.eligible++;
          if (key === "wrong") m.wrongEligible++;
        }
      }
    }
    assert.equal(row.observed, observed);
    durations.observed += observed;
    if (eligible) durations.eligible += observed;
    for (const [i, k] of modes.entries()) {
      assert.deepEqual({ ...row.metrics[k] }, metrics[i]);
      assert.deepEqual(
        Array.from(slices(row, i), (x) => ({ ...x })),
        segments[i],
      );
      for (const name of Object.keys(metrics[i]))
        totals[i][name] += metrics[i][name];
    }
    expected.push({
      shop: run.shop,
      scene: s.scene,
      lead: s.lead,
      stage: s.stage,
      version: s.version,
      metrics,
      segments,
      duration: end - s.end,
      observed,
    });
  }
}
assert.equal(periods.length, 192);
assert.deepEqual({ ...hours }, durations);
for (const [i, k] of modes.entries()) {
  const m = totals[i];
  assert.deepEqual({ ...stats[k] }, m);
  assert.equal(m.eligible, m.exact + m.hidden + m.wrongEligible);
  assert.equal(m.eligible, hours.eligible);
  assert.equal(hours.observed, m.exact + m.hidden + m.empty + m.wrong);
}
// A non-production boundary fixture only: covered until age 49, then unknown;
// a sample during the write may still cover time following completion.
const edge = analyze({
  modes: ["price"],
  cap: 100,
  runs: [
    {
      shop: 1,
      stop: 115,
      checks: [],
      omitted: [],
      states: [
        {},
        { begin: 0, end: 5, stock: 1, price: 90, fee: 10 },
        { begin: 65, end: 72, stock: 1, price: 90, fee: 11 },
      ],
      samples: [
        [1, 0],
        [60, 1],
        [70, 0],
        [90, 2],
      ],
      views: [[100], [90], [null]],
    },
  ],
});
assert.equal(edge.hours.stable, 103);
assert.equal(edge.hours.observed, 94);
assert.equal(edge.stats.price.exact, 46);
assert.equal(edge.stats.price.wrongEligible, 5);
assert.equal(edge.stats.price.wrong, 23);
assert.equal(edge.stats.price.empty, 25);
const format = (n) => n.toLocaleString("ko-KR");
const ms = (n) => format(n) + "ms";
const ratio = (m) => ((100 * m.exact) / m.eligible).toFixed(1) + "%";
const guardCells = leads.flatMap((lead) =>
  [
    ["after", "wrong"],
    ["pause", "wrong"],
    ["pause", "hidden"],
    ["lag", "wrong"],
  ].map(([k, metric]) =>
    ms(
      expected
        .filter((e) => e.lead === lead)
        .reduce((n, e) => n + e.metrics[modes.indexOf(k)][metric], 0),
    ),
  ),
);
console.log(
  "DropGate:",
  periods.length,
  "states,",
  durations.observed,
  "observed ms,",
  durations.eligible,
  "eligible ms",
);
// Recompute the second study independently. Match each sample to stable
// intervals in the second experiment only, never to the primary trial's times.
const followRaw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-dropgate-rescue.json"),
);
const followData = JSON.parse(followRaw);
const follow = JSON.parse(
  html.match(
    /<script type="application\/json" id="recovery">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(
  follow.sha,
  crypto.createHash("sha256").update(followRaw).digest("hex"),
);
assert.equal(followData.runs.length, 2);
const strategies = [
  "clean",
  "gap",
  "repair",
  "fast",
  "fixed",
  "hint",
  "silent",
  "backup",
];
const expectedRecoveries = Object.fromEntries(
  strategies.map((k) => [k, { ...blank(), heads: 0 }]),
);
for (const [j, run] of followData.runs.entries()) {
  assert.equal(run.shop, j + 1);
  assert.deepEqual(run.modes, strategies);
  assert.deepEqual(run.errors, []);
  assert.equal(run.cap, 110000);
  assert.equal(run.states.length, 97);
  assert.equal(run.omitted.length, 24);
  assert.equal(
    run.heads.length,
    run.requests.filter((r) => r.url === "/current").length,
  );
  assert.equal(
    run.checks.length,
    run.requests.filter((r) => r.url === "/cart").length,
  );
  for (const r of run.checks) expectedRecoveries[r.mode].checks++;
  for (const h of run.heads) {
    expectedRecoveries[h.mode].heads++;
    if (h.kind === "periodic") {
      assert.ok(["repair", "backup"].includes(h.mode));
      assert.equal(h.attempt, null);
    } else {
      assert.equal(h.kind, "pending");
      assert.ok(["fast", "fixed", "hint", "silent", "backup"].includes(h.mode));
      assert.ok(h.attempt >= 0 && h.attempt <= 3);
      if (["silent", "backup"].includes(h.mode))
        assert.ok(!run.omitted.includes(h.wanted));
    }
  }
  for (const [i, s] of run.states.entries()) {
    const base = source.runs[j].states[i];
    for (const k of ["price", "stock", "fee", "scene", "stage", "lead", "omit"])
      assert.equal(s[k], base[k]);
  }
  let idx = 1;
  for (const [i, sample] of run.samples.entries()) {
    const t = sample.at,
      end = Math.min(run.stop, t + 50, run.samples[i + 1]?.at ?? run.stop);
    assert.equal(sample.values.length, 8);
    assert.ok(end >= t);
    while (idx + 1 < run.states.length && run.states[idx + 1].begin <= t) idx++;
    for (let z = idx; z < run.states.length && run.states[z].end < end; z++) {
      const state = run.states[z];
      const width =
        Math.min(end, run.states[z + 1]?.begin ?? run.stop) -
        Math.max(t, state.end);
      if (width <= 0) continue;
      const amount = state.price + state.fee,
        qualifies = state.stock === 1 && amount <= 110000;
      for (const [k, value] of sample.values.entries()) {
        const dest = expectedRecoveries[strategies[k]];
        if (qualifies) dest.eligible += width;
        if (value === null) dest[qualifies ? "hidden" : "empty"] += width;
        else if (qualifies && value === amount) dest.exact += width;
        else {
          dest.wrong += width;
          if (qualifies) dest.wrongEligible += width;
        }
      }
    }
  }
}
assert.deepEqual(follow.rows, expectedRecoveries);
assert.equal(follow.eligible, expectedRecoveries.hint.eligible);
console.log(
  "DropGate follow-up verified",
  follow.eligible,
  "eligible ms across eight policies",
);
// Third trial. Rebuild the complete SSE envelope and the compact alternative
// from the seller's stored fields, without trusting the recorded byte totals.
const thirdRaw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-dropgate-repeat.json"),
);
const repeatDoc = JSON.parse(thirdRaw);
const repeat = JSON.parse(
  html.match(
    /<script type="application\/json" id="repeatRecord">([\s\S]*?)<\/script>/,
  )[1],
);
assert.equal(
  repeat.sha,
  crypto.createHash("sha256").update(thirdRaw).digest("hex"),
);
assert.equal(repeatDoc.runs.length, 2);
const repeatModes = [
  "clean",
  "silent",
  "poll",
  "copy",
  "stamp",
  "outage",
  "late",
  "long",
  "fallback",
];
const repeatRows = Object.fromEntries(
  repeatModes.map((k) => [k, { ...blank(), heads: 0 }]),
);
const packetSize = (value) =>
  Buffer.byteLength("data: " + JSON.stringify(value) + "\n\n", "utf8");
let body = 0,
  compact = 0,
  pings = 0;
for (const [j, r] of repeatDoc.runs.entries()) {
  assert.equal(r.shop, j + 1);
  assert.equal(r.cap, 110000);
  assert.deepEqual(r.modes, repeatModes);
  assert.deepEqual(r.errors, []);
  assert.equal(r.states.length, 97);
  assert.equal(r.omitted.length, 24);
  assert.equal(r.copies.length, 3 * 96);
  assert.equal(r.echoes.length, r.copies.length);
  assert.equal(
    r.heads.length,
    r.requests.filter((item) => item.url === "/current").length,
  );
  assert.equal(
    r.checks.length,
    r.requests.filter((item) => item.url === "/cart").length,
  );
  for (const h of r.heads) {
    if (h.kind === "periodic") assert.ok(["poll", "fallback"].includes(h.mode));
    else {
      assert.equal(h.kind, "stamp");
      assert.ok(["stamp", "late", "long", "fallback"].includes(h.mode));
    }
    repeatRows[h.mode].heads++;
  }
  for (const c of r.checks) repeatRows[c.mode].checks++;
  const observed = new Set();
  for (const [index, c] of r.copies.entries()) {
    const echo = r.echoes[index];
    for (const k of ["version", "op", "pending"]) assert.equal(echo[k], c[k]);
    assert.ok(echo.at >= c.at && echo.at <= r.stop);
    assert.ok(c.op === "repeat" || (c.op === "ping" && !c.pending));
    const token = c.version + "/" + c.op + "/" + c.pending;
    assert.ok(!observed.has(token));
    observed.add(token);
    const state = r.states[c.version];
    assert.ok(state && state.version > 0);
    const first = r.sent.find(
      (s) =>
        s.version === c.version && s.op === (c.pending ? "pending" : "save"),
    );
    assert.ok(c.at >= first.at);
    const packet = { op: c.op, version: c.version, pending: c.pending };
    assert.equal(packetSize(packet), c.compact);
    if (c.op === "repeat") compact += packetSize(packet);
    packet.lost = state.omit;
    if (c.op === "repeat" && !c.pending) {
      packet.html = state.html;
      packet.stock = state.stock;
    }
    assert.equal(packetSize(packet), c.bytes);
    if (c.op === "repeat") body += packetSize(packet);
    else pings += packetSize(packet);
  }
  let cursor = 0;
  for (let i = 1; i < r.states.length; i++) {
    const s = r.states[i],
      boundary = r.states[i + 1]?.begin ?? r.stop;
    for (const k of ["price", "stock", "fee", "scene", "stage", "lead", "omit"])
      assert.equal(s[k], source.runs[j].states[i][k]);
    assert.equal(s.omit, r.omitted.includes(s.version));
    for (let t = s.end; t < boundary; t++) {
      while (cursor + 1 < r.samples.length && r.samples[cursor + 1].at <= t)
        cursor++;
      const sample = r.samples[cursor];
      if (t < sample.at || t >= sample.at + 50) continue;
      const total = s.price + s.fee,
        eligible = s.stock === 1 && total <= r.cap;
      for (let column = 0; column < repeatModes.length; column++) {
        const value = sample.values[column],
          m = repeatRows[repeatModes[column]];
        if (eligible) m.eligible++;
        if (value === null) m[eligible ? "hidden" : "empty"]++;
        else if (eligible && value === total) m.exact++;
        else {
          m.wrong++;
          if (eligible) m.wrongEligible++;
        }
      }
    }
  }
}
assert.equal(repeat.saves, 192);
assert.equal(repeat.full, body);
assert.equal(repeat.small, compact);
assert.equal(repeat.ping, pings);
assert.deepEqual(repeat.rows, repeatRows);
assert.equal(repeat.eligible, repeatRows.copy.eligible);
console.log(
  "DropGate third trial:",
  repeat.eligible,
  "eligible ms, 576 signal bodies checked",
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
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => errors.push(r.url()));
    page.setDefaultTimeout(4500);
    await page.setContent(html);
    const txt = (id) => page.locator("#" + id).textContent();
    const buttons = page.locator("#results button"),
      lanes = page.locator(".lane");
    assert.equal(await buttons.count(), 10);
    assert.equal(await lanes.count(), 10);
    assert.ok((await txt("scope")).includes(ms(durations.eligible)));
    assert.ok((await txt("overhead")).includes(format(heads) + "회"));
    assert.ok(
      (await txt("account")).includes(
        ms(durations.stable - durations.observed),
      ),
    );
    assert.deepEqual(
      await page.locator("#guards dd").allTextContents(),
      guardCells,
    );
    const featured = ["price", "after", "pause"].map(
      (k) => totals[modes.indexOf(k)],
    );
    assert.deepEqual(
      await page.locator("#featured strong").allTextContents(),
      featured.map(ratio),
    );
    assert.deepEqual(
      await page.locator("#featured span").allTextContents(),
      featured.map((m) => "오표시 " + ms(m.wrong)),
    );
    async function fit() {
      for (const width of [
        320, 340, 375, 390, 391, 430, 520, 550, 551, 660, 665, 666, 730, 835,
        836, 871, 985, 986, 1024, 1200, 1280,
      ]) {
        await page.setViewportSize({ width, height: 960 });
        const dimensions = await page.evaluate(() => [
          innerWidth === document.documentElement.scrollWidth,
          [
            ...document.querySelectorAll(
              "h1,h2,h3,button,select,.summaryRow span,.heroStats div,.lane,.status,.readout,.rescueRow,.rescueRow span,.rescueRow em,.rescueRow b",
            ),
          ]
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => el.textContent.slice(0, 100)),
        ]);
        assert.deepEqual(
          dimensions,
          [true, []],
          width + "px " + JSON.stringify(dimensions),
        );
      }
    }
    await fit();
    for (const [i, k] of modes.entries()) {
      const m = totals[i],
        b = buttons.nth(i);
      assert.deepEqual(await b.locator(":scope > span").allTextContents(), [
        labels[k],
        ratio(m),
        format(m.wrong),
        format(m.hidden),
        format(m.checks),
      ]);
      await b.press("Enter");
      assert.equal(await b.getAttribute("aria-pressed"), "true");
      assert.ok((await txt("chosen")).includes(ms(m.exact)));
      assert.ok((await txt("breakdown")).includes(ms(m.eligible - m.exact)));
      assert.equal(
        await page.locator(".lane.active .name").textContent(),
        labels[k],
      );
    }
    await page.locator("#time").press("Home");
    assert.equal(await txt("position"), "0ms");
    await page.locator("#time").press("ArrowRight");
    assert.equal(await txt("position"), "1ms");
    for (const selector of ["edge", "penny", "silence", "noop"]) {
      await page.locator("#" + selector).press("Space");
      assert.equal(
        await page.evaluate(() => document.activeElement.id),
        "time",
      );
      const truth = await txt("truth");
      if (selector === "edge") assert.ok(truth.includes("110,000원 표시"));
      if (selector === "penny") assert.ok(truth.includes("한도 초과"));
      if (selector === "silence")
        assert.ok((await txt("context")).includes("신호 생략"));
    }
    await page.locator("#shop").selectOption("2");
    await page.locator("#lead").selectOption("40");
    await page.locator("#stage").selectOption("change");
    await page.locator("#scene").selectOption("waive");
    await page.locator("#time").press("End");
    const chosen = expected.find(
      (e) =>
        e.shop === 2 &&
        e.lead === 40 &&
        e.stage === "change" &&
        e.scene === "waive",
    );
    assert.equal(await txt("position"), ms(chosen.duration - 1));
    // Check all 192 selections in a single browser call, including exact transitions,
    // half-open edges and unseen intervals. Do not trust the model's own labels.
    const review = await page.evaluate((entries) => {
      const lookup = (k) => document.getElementById(k);
      const failures = [];
      for (const r of entries) {
        for (const k of ["shop", "scene", "lead", "stage"])
          lookup(k).value = String(r[k]);
        lookup("scene").dispatchEvent(new Event("change"));
        const time = lookup("time");
        if (
          Number(time.max) !== r.duration - 1 ||
          !lookup("context").textContent.startsWith(r.version + "판")
        )
          failures.push([r.shop, r.version, "bounds"]);
        const all = [...document.querySelectorAll(".lane")];
        const probes = new Set([0, r.duration - 1]);
        for (const chain of r.segments)
          for (const part of chain) probes.add(part.from);
        for (const t of probes) {
          time.value = String(t);
          time.dispatchEvent(new Event("input"));
          for (const [index, line] of all.entries()) {
            const s = r.segments[index].find((v) => t >= v.from && t < v.to);
            const text =
              s.key === "unknown"
                ? "미관측"
                : s.value === null
                  ? "빈칸"
                  : s.value.toLocaleString("ko-KR") + "원";
            const tag = line.querySelector(".status");
            if (!tag.classList.contains(s.key) || tag.textContent !== text)
              failures.push([
                r.shop,
                r.version,
                index,
                t,
                text,
                tag.textContent,
              ]);
          }
        }
      }
      return failures;
    }, expected);
    assert.deepEqual(review, []);
    const visible = await page
      .locator("#recoveries .rescueRow")
      .evaluateAll((rows) =>
        rows.map((row) =>
          [...row.children].slice(1).map((el) => el.textContent),
        ),
      );
    assert.deepEqual(
      visible,
      strategies.map((k) => {
        const t = expectedRecoveries[k];
        return [
          format(t.heads),
          format(t.checks),
          format(t.heads + t.checks),
          ratio(t),
          format(t.wrong),
        ];
      }),
    );
    assert.ok((await txt("rescueScope")).includes(ms(follow.eligible)));
    assert.ok((await txt("blind")).includes(ms(follow.rows.silent.wrong)));
    assert.ok((await txt("received")).includes(ratio(follow.rows.hint)));
    const repeatVisible = await page
      .locator("#repeats .rescueRow")
      .evaluateAll((rows) =>
        rows.map((row) =>
          [...row.children].slice(1).map((el) => el.textContent),
        ),
      );
    assert.deepEqual(
      repeatVisible,
      repeatModes.map((k) => {
        const t = repeatRows[k];
        return [
          format(t.heads),
          format(t.checks),
          format(t.heads + t.checks),
          ratio(t),
          format(t.wrong),
        ];
      }),
    );
    assert.ok((await txt("repeatScope")).includes(ms(repeat.eligible)));
    assert.ok((await txt("outageResult")).includes(ms(repeatRows.long.wrong)));
    assert.ok((await txt("echoResult")).includes(ratio(repeatRows.copy)));
    for (const n of [body, compact, pings])
      assert.ok((await txt("repeatSize")).includes(format(n) + "바이트"));
    await page.locator("summary").first().press("Enter");
    await page.locator("summary").nth(1).press("Enter");
    await page.locator("summary").last().press("Enter");

    await fit();
    assert.deepEqual(errors, []);
    console.log(
      "DropGate offline Chromium: 320–1280px, keyboard and all 1920 timelines verified",
    );
  } finally {
    await browser.close();
  }
}
browserTest().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
