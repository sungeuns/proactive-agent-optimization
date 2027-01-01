"use strict";

// Replay recorded carts only. This is a local test display, never a notification API.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { performance } = require("node:perf_hooks");
const { pixels } = require("./windowcap_check.cjs");
const rank = require("./patience_rank.cjs");
const file = path.join(__dirname, "../results/measured/patience-display.json");
const sha = (b) => createHash("sha256").update(b).digest("hex");
const digest = "c8b33a4d52d849c054e11c1617cb16f01957714e0f8b57e490bc84ddf585f326";
const policies = ["drop", "price", "flat", "initial", "refresh", "soft"];
const sources = ["html", "api"];
const permutations = ["123", "132", "213", "231", "312", "321"];
const cells = 120,
  ttl = 1600,
  gap = 500;
const label = (id, total) => id + "   " + total.toLocaleString("en-US") + " KRW";
const palette = [
  "",
  ...[10, 11, 12].flatMap((id) => [99500, 100000, 100001].map((n) => label(id, n))),
];
const integer = (n) => Number.isSafeInteger(n) && n >= 0;
const blank = () => Array(cells).fill("");

function answer(c, index) {
  const q = c.receipts[index];
  assert.deepEqual(c.api[index], [10 + index, "RANK-" + "ABC"[index], q.unit]);
  assert.equal(q.item, 10 + index);
  assert.ok(q.calculated === true && integer(q.unit) && q.unit > 0 && Array.isArray(q.rates));
  if (!q.rates.length) {
    assert.equal(q.total, null);
    assert.equal(q.shipping, null);
    return "";
  }
  const selected = q.rates.filter((r) => r[2] === true);
  assert.equal(selected.length, 1);
  assert.ok(integer(q.shipping) && selected[0][1] === q.shipping);
  assert.equal(q.total, q.unit + q.shipping);
  assert.equal(q.shown, q.total);
  return q.total <= 100000 ? label(q.item, q.total) : "";
}

function manifest(trials = rank.trials(), data = rank.data()) {
  const byScene = {};
  const summary = {};
  assert.equal(trials.length, 864);
  assert.equal(Object.keys(data.cases).length, 12);
  for (const source of sources) {
    summary[source] = Object.fromEntries(
      policies.map((k) => [k, { eligible: 0, show: 0, below: 0, exact: 0, reject: 0, skipped: 0 }]),
    );
  }
  for (const [scene, c] of Object.entries(data.cases)) {
    const truth = [0, 1, 2].map((i) => answer(c, i));
    const inputs = [],
      expected = [];
    for (const source of sources)
      for (const policy of policies)
        for (const order of permutations) {
          const matching = trials.filter(
            (t) =>
              t.scene === scene &&
              t.source === source &&
              t.policy === policy &&
              t.order.join("") === order,
          );
          assert.equal(matching.length, 1);
          const t = matching[0],
            stats = summary[source][policy];
          assert.deepEqual(t.order, order.split("").map(Number));
          assert.ok([null, 1, 2, 3].includes(t.picked));
          const i = t.picked === null ? null : t.picked - 1;
          const reference = i === null ? "" : truth[i];
          assert.equal(t.opportunity, truth.some(Boolean));
          assert.equal(t.total, i === null ? null : c.receipts[i].total);
          assert.equal(t.accepted, Boolean(reference));
          if (t.opportunity) stats.eligible++;
          if (t.accepted) {
            stats.show++;
            stats[t.total === 100000 ? "exact" : "below"]++;
          } else stats[i === null ? "skipped" : "reject"]++;
          inputs.push({ picked: t.picked, total: t.total, accepted: t.accepted });
          expected.push(reference);
        }
    assert.deepEqual(inputs.slice(0, 36), inputs.slice(36));
    byScene[scene] = { inputs, expected };
  }
  assert.deepEqual(summary.html, summary.api);
  return { byScene, summary: summary.html, plan: sha(JSON.stringify(byScene)) };
}

function decode(calibration) {
  const table = new Map();
  for (const [i, value] of pixels(calibration).entries()) {
    const token = palette[i % palette.length];
    if (table.has(value)) assert.equal(table.get(value), token);
    table.set(value, token);
  }
  assert.equal(table.size, palette.length);
  const known = new Map();
  return (frame) => {
    if (!known.has(frame.png))
      known.set(
        frame.png,
        pixels(frame.png).map((p) => {
          assert.ok(table.has(p), "Unknown pixels");
          return table.get(p);
        }),
      );
    return known.get(frame.png);
  };
}

// Positions 72/73 compare replay of a revoked quote. 74/75 compare late
// arrival of a separate, still authorized quote. Raw controls are never counted.
function expected(sheet, phase) {
  const values = blank();
  if (phase === "first" || phase === "second") {
    values.splice(0, 72, ...sheet.expected);
    values[72] = values[73] = label(10, 99500);
  } else if (phase === "revoked") values[72] = label(10, 99500);
  else {
    assert.equal(phase, "late");
    values[74] = label(11, 100000);
  }
  return values;
}

function inspect(data, spec = manifest()) {
  assert.equal(data.plan, spec.plan);
  assert.equal(data.ttl, ttl);
  assert.match(data.browser, /^\d+(?:\.\d+){3}$/);
  assert.equal(data.requests, 0);
  assert.deepEqual(Object.keys(data.scenes), Object.keys(spec.byScene));
  const read = decode(data.calibration);
  let minGap = Infinity,
    maxRevoke = 0,
    minLate = Infinity,
    minSlack = Infinity;
  for (const [scene, log] of Object.entries(data.scenes)) {
    let cursor = 0;
    for (const phase of ["first", "second", "revoked", "late"]) {
      const shot = log[phase];
      assert.ok([shot.start, shot.finish].every(integer));
      assert.ok(cursor <= shot.start && shot.start <= shot.finish);
      if (phase !== "late") assert.ok(shot.finish < ttl);
      cursor = shot.finish;
      assert.deepEqual(read(shot), expected(spec.byScene[scene], phase));
    }
    assert.ok(
      integer(log.cancel) && log.second.finish <= log.cancel && log.cancel <= log.revoked.start,
    );
    assert.ok(integer(log.arrival) && ttl <= log.arrival && log.arrival <= log.late.start);
    minGap = Math.min(minGap, log.second.start - log.first.finish);
    minSlack = Math.min(minSlack, ttl - log.second.finish);
    maxRevoke = Math.max(maxRevoke, log.revoked.finish - log.cancel);
    minLate = Math.min(minLate, log.arrival - ttl);
  }
  assert.ok(minGap >= gap);
  const visible = Object.values(spec.summary).reduce((sum, t) => sum + t.show, 0);
  return {
    browser: data.browser,
    minGap,
    minSlack,
    maxRevoke,
    minLate,
    visible,
    hidden: 432 - visible,
    perSource: spec.summary,
  };
}

async function measure(spec = manifest()) {
  const browser = await require("playwright").chromium.launch({ headless: true });
  const wait = (ms) => new Promise((done) => setTimeout(done, Math.max(0, ms)));
  let requests = 0;
  try {
    const context = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 800, height: 672 },
      deviceScaleFactor: 1,
    });
    await context.route("**/*", (route) => {
      requests++;
      return route.abort();
    });
    const page = await context.newPage();
    await page.setContent(
      '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><style>body{margin:0;display:grid;grid-template-columns:repeat(5,160px)}div{background:#f3f7fc;color:#163042;text-align:center;white-space:pre;font:14px/28px monospace;height:28px;box-shadow:inset 0 0 0 1px #b8cbdb}</style>' +
        '<div role="status"></div>'.repeat(cells),
    );
    await page.evaluate(() => document.fonts.ready.then(() => true));
    let base = performance.now();
    const ms = () => Math.floor(performance.now() - base);
    async function paint(values) {
      await page.evaluate(
        (values) =>
          new Promise((resolve) => {
            document.querySelectorAll("div").forEach((cell, i) => {
              cell.textContent = values[i];
            });
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)));
          }),
        values,
      );
    }
    async function snap() {
      const start = ms(),
        png = (await page.screenshot({ type: "png" })).toString("base64");
      return { start, finish: ms(), png };
    }
    await paint(blank().map((_, i) => palette[i % palette.length]));
    const result = {
      plan: spec.plan,
      ttl,
      browser: browser.version(),
      calibration: (await snap()).png,
      scenes: {},
    };
    for (const [scene, sheet] of Object.entries(spec.byScene)) {
      await paint(blank());
      base = performance.now();
      const draw = (authorized, delayed) => {
        const values = blank();
        const live = () => authorized && ms() < ttl;
        sheet.inputs.forEach((t, i) => {
          if (t.accepted && live()) values[i] = label(t.picked + 9, t.total);
        });
        const at = delayed ? 74 : 72;
        values[at] = delayed ? label(11, 100000) : label(10, 99500);
        if (live()) values[at + 1] = values[at];
        return paint(values);
      };
      await draw(true, false);
      const first = await snap();
      await wait(first.finish + gap + 45 - ms());
      const second = await snap();
      const cancel = ms();
      await draw(false, false);
      const revoked = await snap();
      await wait(ttl + 35 - ms());
      const arrival = ms();
      // Independent copy still authorized. Only expiry can suppress this attempt.
      await draw(true, true);
      const late = await snap();
      result.scenes[scene] = { first, second, cancel, revoked, arrival, late };
    }
    return { ...result, requests };
  } finally {
    await browser.close();
  }
}

async function main() {
  if (process.argv[2] === "--measure") {
    assert.equal(process.argv.length, 3);
    const data = await measure();
    const summary = inspect(data);
    const raw = JSON.stringify(data) + "\n";
    if (!fs.existsSync(file)) fs.writeFileSync(file, raw, { flag: "wx" });
    console.log(sha(raw), summary);
  } else {
    assert.equal(process.argv.length, 2);
    const bytes = fs.readFileSync(file);
    assert.equal(sha(bytes), digest);
    console.log(inspect(JSON.parse(bytes)));
  }
}
if (require.main === module) main();
module.exports = { file, manifest, answer, inspect, decode, expected, palette, digest };
