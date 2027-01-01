"use strict";

// Existing ordinal masks only. No store, exports or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { unpack, trial } = require("./twin_queue.cjs");
const root = path.join(__dirname, "..", "results");
const input = path.join(root, "twin-queue.json");
const out = path.join(root, "windowcap.json");
const digest = "db329e6087c321529b2ceb4f4bb436ff216a95fce3c119d11454b0f1559427a1";
const days = 14;
const months = ["2025-07", "2026-08", "2026-11"];
const baseline = ["round", "seen", "yesterday", "registration", "fresh"];
const modes = [...baseline, "prefix", "prefixFresh", "reserve", "firstSeen", "fair", "unseen"];
const bit = (mask, d) => Boolean(mask & (1 << d));
const sum = (a) => a.reduce((x, y) => x + y, 0);
const range = (n) => Array.from({ length: n }, (_, i) => i);

function read(data = JSON.parse(fs.readFileSync(input, "utf8"))) {
  assert.deepEqual([data.days, data.size, data.digest], [days, 10000, digest]);
  assert.deepEqual(Object.keys(data.panels), months);
  const hashes = [],
    panels = {};
  for (const month of months) {
    const panel = data.panels[month];
    const decoded = unpack(panel);
    hashes.push([month, panel.initial, decoded.digest]);
    panels[month] = decoded.series;
  }
  assert.equal(createHash("sha256").update(JSON.stringify(hashes)).digest("hex"), digest);
  return panels;
}

// Assign an interval job to at most one day. Earliest deadline first, with
// newly released jobs preferred on equal deadlines to protect one-day jobs.
function edf(windows, n, cap) {
  const arrivals = range(n).map(() => []);
  for (const [id, { start, end }] of windows.entries()) {
    assert.ok(
      Number.isInteger(start) && Number.isInteger(end) && 0 <= start && start < end && end <= n,
    );
    arrivals[start].push(id);
  }
  const agenda = [];
  let waiting = [];
  for (let d = 0; d < n; d++) {
    waiting = waiting.filter((i) => windows[i].end > d).concat(arrivals[d]);
    waiting.sort(
      (i, j) => windows[i].end - windows[j].end || windows[j].start - windows[i].start || i - j,
    );
    agenda.push(waiting.splice(0, cap));
  }
  return agenda;
}

// Independent bipartite matching certificate. For any set of days S, jobs
// with all permitted slots in S can consume at most cap*|S| slots. Minimize
// the cut over every day set (including empty); subset sums avoid enumerating jobs each time.
function matching(masks, n, cap) {
  assert.ok(Number.isInteger(n) && n > 0 && n <= days && Number.isInteger(cap) && cap > 0);
  const counts = new Int32Array(1 << n),
    bits = new Uint8Array(counts.length);
  for (const mask of masks) {
    assert.ok(Number.isInteger(mask) && mask >= 0 && mask < counts.length);
    counts[mask]++;
  }
  for (let j = 1; j < counts.length; j++) bits[j] = 1 + bits[j & (j - 1)];
  for (let b = 1; b < counts.length; b *= 2) {
    for (let s = 0; s < counts.length; s++) if (s & b) counts[s] += counts[s ^ b];
  }
  let cut = 0;
  for (let s = 1; s < counts.length; s++) {
    if (counts[s] - cap * bits[s] > counts[cut] - cap * bits[cut]) cut = s;
  }
  return {
    max: masks.length - counts[cut] + cap * bits[cut],
    forced: counts[cut],
    cut: range(n)
      .filter((i) => bit(cut, i))
      .map((i) => i + 2),
  };
}

function oracle(rows, n, cap) {
  const jobs = rows.filter((r) => r.closed);
  const slots = edf(jobs, n, cap);
  const within = matching(
    jobs.map((r) => (1 << r.end) - (1 << r.start)),
    n,
    cap,
  );
  const any = matching(
    rows.filter((r) => r.lower).map((r) => r.lower),
    n,
    cap,
  );
  const daily = range(n).map((d) => {
    const opening = jobs.filter((r) => r.start === d);
    const one = opening.filter((r) => r.end === d + 1).length;
    const nextCount = rows.filter((r) => r.start === d && nextReturn(r)).length;
    const picked = slots[d];
    assert.ok(picked.length <= cap && picked.every((i) => jobs[i].start <= d && d < jobs[i].end));
    assert.equal(
      picked.filter((i) => jobs[i].end - jobs[i].start === 1).length,
      Math.min(cap, one),
    );
    return {
      date: d + 2,
      starts: opening.length,
      one,
      nextReturn: nextCount,
      sameMax: Math.min(cap, opening.length),
      oneMax: Math.min(cap, one),
      nextReturnMax: Math.min(cap, nextCount),
      edf: picked.length,
    };
  });
  assert.equal(sum(daily.map((d) => d.edf)), within.max);
  assert.equal(new Set(slots.flat()).size, within.max);
  return {
    daily,
    within,
    any,
    same: sum(daily.map((d) => d.sameMax)),
    one: sum(daily.map((d) => d.oneMax)),
    nextReturn: sum(daily.map((d) => d.nextReturnMax)),
  };
}

// The worker receives only today's observation and price predicates. It cannot
// see tomorrow, whether this run will close, or any of the scoring fields.
function worker(n, policy, cap) {
  assert.ok(modes.includes(policy));
  let pending = range(n);
  const prefix = new Uint8Array(n); // 0 waiting, 1 first low in progress, 2 broken or over
  const priorLow = new Uint8Array(n),
    ever = new Uint8Array(n),
    returned = new Uint8Array(n),
    priorSeen = new Uint8Array(n).fill(1);
  return function step({ seen, lower, down }, ending = null) {
    const groups = range(6).map(() => []);
    for (const i of pending) {
      const low = lower[i],
        fresh = low && !priorLow[i];
      const gap = low && !priorSeen[i] && !ever[i];
      if (ever[i] && seen[i] && !low) returned[i] = 1;
      if (!seen[i] || (prefix[i] === 1 && !low)) prefix[i] = 2;
      else if (low && prefix[i] === 0) prefix[i] = 1;
      const first = prefix[i] === 1;
      if (policy === "round") groups[2].push(i);
      else if (policy === "seen") {
        if (seen[i]) groups[2].push(i);
      } else if (policy === "yesterday") {
        if (down[i]) groups[2].push(i);
      } else if (low) {
        if (ending && ending[i])
          groups[0].push(i); // sensitivity experiment only
        else if (policy === "registration") groups[2].push(i);
        else if (policy === "fresh") groups[fresh ? 2 : 3].push(i);
        else if (policy === "prefix") groups[first ? 2 : 3].push(i);
        else if (policy === "fair") groups[(returned[i] ? 4 : 2) + (fresh ? 0 : 1)].push(i);
        else if (policy === "unseen") groups[ever[i] ? 3 : 2].push(i);
        // Sensitivity to incomplete histories. A first observed low deserves
        // the same urgency even if one or more earlier observations are absent.
        else if (policy === "firstSeen" && !ever[i]) groups[2].push(i);
        else if (policy === "reserve" && gap && groups[1].length < Math.floor(cap / 10))
          groups[1].push(i);
        else groups[first ? (fresh ? 2 : 3) : fresh ? 4 : 5].push(i);
      }
      priorLow[i] = low;
      priorSeen[i] = seen[i];
      if (low) ever[i] = 1;
    }
    const picks = groups.flat().slice(0, cap);
    const chosen = new Set(picks);
    assert.ok(picks.length <= cap && chosen.size === picks.length);
    pending = pending.filter((i) => !chosen.has(i)).concat(picks.filter((i) => !lower[i]));
    return picks;
  };
}

function replay(rows, policy, cap, perfectEnd = false) {
  const step = worker(rows.length, policy, cap);
  const found = new Int16Array(rows.length).fill(-1);
  let checks = 0,
    missing = 0;
  for (let d = 0; d < days; d++) {
    const today = {
      seen: rows.map((r) => bit(r.seen, d)),
      lower: rows.map((r) => bit(r.lower, d)),
      down: rows.map((r) => bit(r.down, d)),
    };
    const ending =
      perfectEnd && d + 1 < days
        ? rows.map((r) => bit(r.seen, d + 1) && !bit(r.lower, d + 1))
        : null;
    for (const i of step(today, ending)) {
      checks++;
      assert.equal(found[i], -1);
      if (!today.seen[i]) missing++;
      if (today.lower[i]) found[i] = d;
    }
  }
  return { found, checks, missing };
}

function afterGap(r) {
  return r.start > 0 && r.start < days && !bit(r.seen, r.start - 1);
}

function nextReturn(r) {
  const next = r.start + 1;
  return next < days && bit(r.seen, next) && !bit(r.lower, next);
}

function flags(r, d) {
  const any = d >= 0;
  const within = any && r.closed && r.start <= d && d < r.end;
  return {
    any,
    within,
    same: within && d === r.start,
    one: within && r.end === r.start + 1,
    nextReturn: nextReturn(r) && d === r.start,
    gapSame: afterGap(r) && d === r.start,
    gapAny: afterGap(r) && any,
  };
}

function score(rows, run, fresh) {
  const totals = { checks: run.checks, missing: run.missing, failed: 0 };
  const gain = {},
    loss = {};
  rows.forEach((r, i) => {
    const f = flags(r, run.found[i]),
      b = flags(r, fresh.found[i]);
    for (const k of Object.keys(f)) {
      totals[k] = (totals[k] || 0) + Number(f[k]);
      gain[k] = (gain[k] || 0) + Number(f[k] && !b[k]);
      loss[k] = (loss[k] || 0) + Number(!f[k] && b[k]);
    }
  });
  return { ...totals, gain, loss };
}

function study(rows, cap) {
  const ceiling = oracle(rows, days, cap);
  const fresh = replay(rows, "fresh", cap);
  function measure(mode, perfect = false) {
    const result = score(rows, mode === "fresh" ? fresh : replay(rows, mode, cap, perfect), fresh);
    if (!perfect && baseline.includes(mode)) {
      const original = trial(rows, cap, mode, false);
      for (const [k, v] of Object.entries(original)) assert.equal(result[k], v);
    }
    assert.ok(
      result.same <= ceiling.same &&
        result.one <= ceiling.one &&
        result.nextReturn <= ceiling.nextReturn &&
        result.within <= ceiling.within.max &&
        result.any <= ceiling.any.max,
    );
    return result;
  }
  return {
    ceiling,
    runs: Object.fromEntries(modes.map((m) => [m, measure(m)])),
    sensitivity: measure("prefixFresh", true),
    endingOnly: measure("registration", true),
  };
}

function pooled(values) {
  if (typeof values[0] === "number") return sum(values);
  return Object.fromEntries(
    Object.keys(values[0]).map((k) => [k, pooled(values.map((v) => v[k]))]),
  );
}

function build() {
  const panels = read();
  const results = {},
    totals = {};
  for (const [month, rows] of Object.entries(panels)) {
    results[month] = {
      counts: {
        registered: rows.length,
        lower: rows.filter((r) => r.lower).length,
        closed: rows.filter((r) => r.closed).length,
        one: rows.filter((r) => r.closed && r.end - r.start === 1).length,
        nextReturn: rows.filter(nextReturn).length,
        gapFirst: rows.filter(afterGap).length,
      },
      100: study(rows, 100),
      1000: study(rows, 1000),
    };
  }
  const all = Object.values(results);
  totals.counts = pooled(all.map((r) => r.counts));
  assert.deepEqual(
    [totals.counts.registered, totals.counts.closed, totals.counts.one],
    [30000, 3003, 1015],
  );
  for (const cap of [100, 1000]) {
    totals[cap] = pooled(
      all.map((r) => {
        const { runs, ceiling: c, sensitivity, endingOnly } = r[cap];
        return {
          runs,
          sensitivity,
          endingOnly,
          ceiling: {
            same: c.same,
            one: c.one,
            within: c.within.max,
            any: c.any.max,
            nextReturn: c.nextReturn,
          },
        };
      }),
    );
  }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    digest,
    days,
    results,
    totals,
  };
}
if (require.main === module) {
  const data = build();
  if (process.argv.length === 3 && process.argv[2] === "--record") {
    fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  } else {
    assert.equal(process.argv.length, 2);
    assert.deepEqual(data, JSON.parse(fs.readFileSync(out, "utf8")));
  }
  console.log(
    "Window capacity",
    data.totals.counts,
    data.totals[100].ceiling,
    data.totals[1000].ceiling,
  );
}
module.exports = { read, edf, matching, oracle, worker, replay, build, out };
