"use strict";
// Offline replay of the pinned Consumer Council Online Price Watch extracts.
// Only the prices of jointly observed items survive in the extract. An absent
// pair-day is a calendar gap, never a price carried forward from another day.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { runInNewContext } = require("node:vm");
const { gunzipSync } = require("node:zlib");

function pinned(name, digest) {
  const buf = readFileSync(
    resolve(__dirname, "../results/measured/catch-renew-dailywatch" + name),
  );
  assert.equal(createHash("sha256").update(buf).digest("hex"), digest, name);
  return buf;
}
const prices = JSON.parse(
  gunzipSync(
    pinned(
      "-prices.json.gz",
      "5cf9826b20d9d7222aa227d442f3e942b679708eadfc15989533245f6a864c1f",
    ),
  ),
);
const reference = JSON.parse(
  pinned(
    ".json",
    "25efc67eeaef116bca46ea7cd5aabfbdb3c0d1751ed56f2499a68317c6167e06",
  ),
);
const html = readFileSync(
  resolve(__dirname, "../docs/renew-dailywatch.ko.html"),
  "utf8",
);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, compare, PERIODS } = runInNewContext(
  model + "\n;({parse,compare,PERIODS})",
);
assert.deepEqual([...PERIODS], [1, 2, 3, 7, 14]);
function empty() {
  return PERIODS.map(() => ({
    pairs: 0,
    pairsWithDays: 0,
    pairsWithEntry: 0,
    pairsWithGain: 0,
    days: 0,
    runs: 0,
    checks: 0,
    affordable: 0,
    opportunities: 0,
    plain: 0,
    history: 0,
    extra: 0,
    closed: 0,
    tail: 0,
    changed: 0,
    independentHighFalse: 0,
    includingTodayFalse: 0,
  }));
}
function fold(dst, r, cap) {
  dst.pairs++;
  if (!r) return;
  dst.pairsWithDays++;
  dst.pairsWithEntry += Number(r.opportunities > 0);
  dst.pairsWithGain += Number(r.recovered > 0);
  for (const key of [
    "days",
    "runs",
    "checks",
    "affordable",
    "opportunities",
    "history",
  ])
    dst[key] += r[key];
  dst.plain += r.html;
  dst.extra += r.recovered;
  const trace = r.timeline;
  let closed = 0,
    tail = 0;
  for (const [i, t] of trace.entries()) {
    if (t.event === "missed") {
      if (t.closedAt === null) tail++;
      else {
        assert.ok(t.closedAt > i && trace[t.closedAt].total > cap);
        closed++;
      }
    }
    if (!t.start && (trace[i - 1].a !== t.a || trace[i - 1].b !== t.b))
      dst.changed++;
    // Negative controls: summing independent maxima can invent a prior high.
    if (t.check && t.total <= cap && t.source === null) {
      const window = trace.slice(t.prior, i);
      const a = Math.max(...window.map((x) => x.a)),
        b = Math.max(...window.map((x) => x.b));
      dst.independentHighFalse += Number(2 * a + b > cap);
      dst.includingTodayFalse += Number(
        2 * Math.max(a, t.a) + Math.max(b, t.b) > cap,
      );
    }
  }
  assert.equal(closed + tail, r.missed);
  assert.equal(r.history + r.missed, r.opportunities);
  dst.closed += closed;
  dst.tail += tail;
}
function finish(counts, expected, label) {
  function ratio(a, b) {
    return b ? Number((a / b).toFixed(6)) : null;
  }
  for (const [i, c] of counts.entries()) {
    const { opportunities: n, plain: p, history: h } = c;
    const key = "every" + PERIODS[i];
    const actual = {
      ...c,
      plainShare: ratio(p, n),
      historyShare: ratio(h, n),
      gain: ratio(h, p),
      dailyCeiling: ratio(n, p),
      tenfold: p ? h >= 10 * p : null,
      hundredfold: p ? h >= 100 * p : null,
    };
    assert.deepEqual(actual, expected[key], label + " " + key);
  }
}
const total = empty();
for (const { meta, pairs } of prices.cohorts) {
  const { year } = meta,
    byYear = empty();
  assert.equal(pairs.length, meta.registered);
  // Use calendar offsets from 1 October. In 2024 one entire calendar day
  // is absent, so indexing testDates by the offsets would shift later prices.
  const dates = Array.from({ length: 61 }, (_, i) =>
    new Date(Date.UTC(year, 9, 1 + i)).toISOString().slice(0, 10),
  );
  for (const [shop, median, , values] of pairs) {
    assert.equal(values.length, 61);
    const lines = ["day,shop,sku,price_minor"];
    for (const [i, row] of values.entries()) {
      if (row === null) continue;
      const [a, b] = row;
      const prefix = dates[i] + "," + shop + ",";
      // Labels are anonymous and order-sensitive. Ignore promotional pair totals.
      lines.push(prefix + "A," + a, prefix + "B," + b);
    }
    const cap = Math.floor((median * 95) / 100);
    // Do not invent a row to force an empty pair through the CSV parser.
    const input = lines.length > 1 ? parse(lines.join("\n") + "\n") : null;
    for (const [i, k] of PERIODS.entries()) {
      const r = input ? compare(input, cap, 0, k) : null;
      if (r) assert.equal(r.rows, lines.length - 1);
      fold(byYear[i], r, cap);
    }
  }
  assert.equal(byYear[0].days, meta.test.pairDays);
  finish(byYear, reference.year[year].cases, String(year));
  for (const [i, c] of byYear.entries())
    for (const key of Object.keys(c)) total[i][key] += c[key];
  const { pairsWithDays } = byYear[0];
  console.log(
    year +
      " · " +
      pairsWithDays +
      " CSV pairs, " +
      (pairs.length - pairsWithDays) +
      " with zero joint days",
  );
}
finish(total, reference.all, "pooled");
const { pairs, pairsWithDays, days } = total[0];
console.log(
  "DailyWatch HK: " +
    pairs +
    " pairs, " +
    (pairs - pairsWithDays) +
    " with zero joint days, " +
    days +
    " pair-days, " +
    pairsWithDays * PERIODS.length +
    " UI replays",
);
for (const [i, r] of total.entries())
  console.log(
    PERIODS[i] +
      " days · " +
      r.plain +
      " plain, " +
      r.history +
      " history, " +
      r.extra +
      " extra, " +
      r.closed +
      " closed, " +
      r.tail +
      " tail, " +
      r.opportunities +
      " opportunities",
  );

const deals = JSON.parse(
  pinned(
    "-deals.json",
    "b97f62291060ea14f0d0a19fa8e2203c6742143f33f6a7812715e5172c8d148a",
  ),
).scenarios;
for (const {
  meta: { year },
  pairs,
} of prices.cohorts) {
  const dates = Array.from({ length: 61 }, (_, i) =>
    new Date(Date.UTC(year, 9, 1 + i)).toISOString().slice(0, 10),
  );
  const sums = { days: 0, weekly: 0, history: 0, daily: 0, fixed: 0, empty: 0 };
  for (const [shop, median, , values] of pairs) {
    const lines = ["day,shop,sku,price_minor,two_minor"];
    const cap = Math.floor((median * 95) / 100);
    for (const [i, row] of values.entries()) {
      if (!row) continue;
      const [a, b, t, u] = row;
      if (t === null || u !== 0 || (t > 0 && t <= a)) continue;
      const pre = dates[i] + "," + shop + ",";
      lines.push(pre + "A," + a + "," + (t || 2 * a), pre + "B," + b + ",");
    }
    if (lines.length === 1) {
      sums.empty++;
      continue;
    }
    const parsed = parse(lines.join("\n") + "\n");
    const weekly = compare(parsed, cap, 0, 7);
    const daily = compare(parsed, cap, 0, 1);
    assert.equal(weekly.opportunities, daily.html);
    assert.equal(daily.history, daily.html);
    sums.days += weekly.days;
    sums.weekly += weekly.html;
    sums.history += weekly.history;
    sums.daily += daily.html;
    for (let i = 1; i < daily.timeline.length; i++) {
      const prev = daily.timeline[i - 1],
        now = daily.timeline[i];
      if (
        Date.parse(now.day) - Date.parse(prev.day) === 86400000 &&
        prev.total > cap &&
        now.total <= cap &&
        prev.a === now.a &&
        prev.b === now.b
      )
        sums.fixed++;
    }
  }
  const main = deals.strict1endpoints.year[year];
  assert.equal(sums.days, main.days);
  assert.equal(sums.daily, main.exact);
  assert.equal(sums.fixed, main.sameBoth);
  assert.equal(sums.weekly, deals.strict7endpoints.year[year].exact);
  assert.equal(sums.history, deals.strict7history.year[year].exact);
  console.log(year, "bundle", sums);
}
