"use strict";
// Historical exercise only. No external requests or writes outside --measure.
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs"),
  path = require("node:path");
const assert = require("node:assert/strict");
const { create } = require("../tools/catch-share-index.js");
const { publish } = require("../tools/catch-cross.js");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "results/measured/catch-share-index.json");
const pin = "d6e7e5fff0f1a95a1b3246935f4ffe46fc7c021042fa2e7a481f7054b1f4352c";
const plan = "8a645f6a0eb47e0572917e4f0670a7516d62240273a4d9ef40d5a49afd5a0698";
const fuels = ["Unleaded", "Diesel"],
  modes = ["minuteScan", "minuteIndex", "expiryScan", "expiryIndex"];
const DAY = 1440,
  SPAN = 180,
  begin = 31 * DAY - 600,
  end = 334 * DAY - 600,
  sample = 287 * DAY - 600;
const sha = (raw) => createHash("sha256").update(raw).digest("hex");
function sources() {
  const digest = {};
  for (const name of [
    "research/catch-share-index-plan.ko.md",
    "tools/catch-share-index.js",
    "tools/catch-cross.js",
    "optional/catch_share_index.cjs",
    "optional/catch_cross.py",
    "optional/catch_cross_qld.py",
    "results/measured/catch-cross.json",
  ]) {
    const raw = fs.readFileSync(path.join(root, name), "utf8");
    digest[name] = sha(
      name.endsWith(".cjs")
        ? raw.replace('const pin = "' + pin + '";', 'const pin = "";')
        : raw,
    );
  }
  assert.equal(digest["research/catch-share-index-plan.ko.md"], plan);
  return digest;
}
function input() {
  const script = `
import json
from collections import Counter
from optional import catch_cross as c
c.read()
_,data=c.group()
print(json.dumps({fuel:[[sid,c.timeline(seq,Counter())] for sid,seq in sorted(sites.items())] for fuel,sites in data.items()},separators=(',',':')))
`;
  const result = spawnSync("python3", ["-B", "-c", script], {
    cwd: root,
    encoding: "utf8",
    maxBuffer: 20_000_000,
  });
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}
function intervals(sites, from, to) {
  const segments = [];
  let active = 0;
  for (const [id, seq] of sites) {
    const prior = segments.length;
    let rows = [];
    function stop(at) {
      if (!rows.length) return;
      const start = Math.max(from, rows[0][0] + SPAN);
      const until = Math.min(to, at, rows.at(-1)[0] + 31 * DAY);
      if (start < until) {
        let lo = 0,
          hi = rows.length;
        while (lo + 1 < rows.length && rows[lo + 1][0] <= start - SPAN) lo++;
        while (rows[hi - 1][0] >= until) hi--;
        segments.push({
          scope: "Q:" + id,
          start,
          until,
          // Keep the state at the first left edge. Early January AEST
          // records may be negative on the UTC-based minute axis.
          rows: [[start - SPAN, rows[lo][1]], ...rows.slice(lo + 1, hi)],
        });
      }
      rows = [];
    }
    for (const [t, price] of seq) {
      if (price === null || (rows.length && t - rows.at(-1)[0] > 31 * DAY))
        stop(t);
      if (price !== null) rows.push([t, price]);
    }
    stop(to);
    if (segments.length !== prior) active++;
  }
  return { segments, active };
}
function assess(sites) {
  const { segments, active } = intervals(sites, begin, end);
  const stats = {
    sites: sites.length,
    active,
    starts: segments.length,
    minutes: 0,
    events: 0,
    reads: 0,
    current: 0,
    highOnly: 0,
    writes: 0,
    stale: 0,
    maxRows: 0,
    maxIndex: 0,
  };
  for (const { scope, start, until, rows } of segments) {
    const points = new Set([start, until]);
    for (const [t] of rows) {
      if (t >= start) points.add(t);
      if (t + SPAN >= start && t + SPAN < until) points.add(t + SPAN);
    }
    const stamps = [...points].sort((a, b) => a - b);
    const all = [rows[0]];
    const each = create(scope, all),
      alarm = create(scope, all);
    let prev, posted, retained;
    let i = 1,
      lo = 0;
    for (let k = 0; k < stamps.length - 1; k++) {
      const now = stamps[k],
        next = stamps[k + 1],
        n = next - now;
      stats.minutes += n;
      stats.events++;
      let received = false;
      while (i < rows.length && rows[i][0] <= now) {
        each.push(...rows[i]);
        alarm.push(...rows[i]);
        all.push(rows[i++]);
        received = true;
      }
      while (lo + 1 < i && rows[lo + 1][0] <= now - SPAN) lo++;
      const truth = publish(scope, all, now);
      assert.deepEqual(each.at(now), truth);
      assert.deepEqual(each.at(next - 1), { ...truth, through: next - 1 });
      assert.deepEqual(publish(scope, all, next - 1), {
        ...truth,
        through: next - 1,
      });
      if (k === 0 || received || alarm.nextExpiry() === now) {
        retained = alarm.at(now);
        stats.reads++;
      }
      assert.ok(alarm.nextExpiry() === null || alarm.nextExpiry() >= next);
      assert.equal(retained.total, truth.total);
      assert.equal(retained.high, truth.high);
      if (!prev || prev.total !== truth.total) {
        if (prev) stats.current++;
        stats.writes++;
        posted = truth;
      } else if (prev.high !== truth.high) {
        stats.highOnly++;
        stats.writes++;
      }
      if (posted.high !== truth.high) stats.stale += n;
      stats.maxIndex = Math.max(stats.maxIndex, each.size());
      stats.maxRows = Math.max(stats.maxRows, i - lo);
      prev = truth;
    }
  }
  return stats;
}
// For the direct baselines, all input has already been validated. Only the
// latest prices inside the active window are scanned. No repeated parsing.
function run(segments, mode) {
  const indexed = mode.endsWith("Index"),
    sparse = mode.startsWith("expiry");
  let reads = 0,
    writes = 0,
    minutes = 0,
    totals = 0,
    highs = 0;
  for (const { scope, start, until, rows } of segments) {
    const index = indexed ? create(scope, [rows[0]]) : null;
    let t = start,
      i = 1,
      left = 0,
      lastTotal,
      lastHigh;
    while (t < until) {
      while (i < rows.length && rows[i][0] <= t) {
        if (index) index.push(rows[i][0], rows[i][1]);
        i++;
      }
      let high, total, expiry;
      if (index) {
        const packet = index.at(t);
        high = packet.high;
        total = packet.total;
        if (sparse) expiry = index.nextExpiry();
      } else {
        while (left + 1 < i && rows[left + 1][0] <= t - SPAN) left++;
        total = rows[i - 1][1];
        high = total;
        for (let j = left; j < i - 1; j++) high = Math.max(high, rows[j][1]);
        if (sparse) expiry = left + 1 < i ? rows[left + 1][0] + SPAN : null;
      }
      let next = t + 1;
      if (sparse) {
        // The replay driver supplies only the next event time, never its value.
        next = i < rows.length ? rows[i][0] : until;
        if (expiry !== null && expiry < next) next = expiry;
      }
      if (lastTotal !== total || lastHigh !== high) writes++;
      lastTotal = total;
      lastHigh = high;
      const duration = next - t;
      minutes += duration;
      reads++;
      totals += duration * total;
      highs += duration * high;
      t = next;
    }
  }
  return { minutes, reads, writes, totals, highs };
}
function benchmark(sites, measure) {
  const { segments, active } = intervals(sites, sample, sample + DAY);
  const counts = {},
    timing = Object.fromEntries(modes.map((k) => [k, []]));
  for (const m of modes) counts[m] = run(segments, m);
  if (measure) {
    for (const m of modes) assert.deepEqual(run(segments, m), counts[m]);
    for (let trial = 0; trial < 8; trial++)
      for (let index = 0; index < modes.length; index++) {
        const m = modes[(trial + index) % modes.length];
        const before = process.cpuUsage(),
          start = process.hrtime.bigint();
        const result = run(segments, m);
        const elapsed = Number(process.hrtime.bigint() - start);
        const cpu = process.cpuUsage(before);
        assert.deepEqual(result, counts[m]);
        timing[m].push({ cpuUs: cpu.user + cpu.system, wallNs: elapsed });
      }
  }
  return { sample: { active, starts: segments.length, counts }, timing };
}
function replay(measure) {
  const groups = input(),
    data = {},
    timing = {};
  for (const f of fuels) {
    const all = assess(groups[f]);
    const result = benchmark(groups[f], measure);
    data[f] = { all, sample: result.sample };
    timing[f] = result.timing;
  }
  return { sources: sources(), node: process.version, data, timing };
}
function check(doc) {
  assert.deepEqual(doc.sources, sources());
  for (const f of fuels) {
    const { all: a, sample: b } = doc.data[f];
    assert.ok(
      a.active <= a.sites &&
        a.active <= a.starts &&
        a.minutes <= (end - begin) * a.active,
    );
    assert.equal(a.writes, a.starts + a.current + a.highOnly);
    assert.ok(
      a.writes <= a.reads && a.reads <= a.events && a.events <= a.minutes,
    );
    assert.ok(a.maxIndex <= a.maxRows && a.maxRows <= SPAN + 1);
    assert.ok(a.stale <= a.minutes && a.highOnly <= a.stale);
    const ref = b.counts.minuteScan;
    for (const m of modes) {
      const actual = b.counts[m];
      assert.deepEqual({ ...actual, reads: ref.reads }, ref);
      assert.ok(
        actual.reads >= actual.writes && actual.reads <= actual.minutes,
      );
      if (m.startsWith("minute")) assert.equal(actual.reads, actual.minutes);
      const runs = doc.timing[f][m];
      assert.equal(runs.length, 8);
      for (const { cpuUs, wallNs } of runs) {
        assert.ok(
          Number.isSafeInteger(cpuUs) &&
            cpuUs > 0 &&
            Number.isSafeInteger(wallNs) &&
            wallNs > 0,
        );
      }
    }
    assert.ok(b.counts.expiryIndex.reads <= b.counts.expiryScan.reads);
  }
}
function report(doc) {
  for (const f of fuels) {
    const times = doc.timing[f];
    const median = (m, k) => {
      const values = times[m].map((v) => v[k]).sort((a, b) => a - b);
      return (values[3] + values[4]) / 2;
    };
    console.log(f, JSON.stringify(doc.data[f]));
    for (const m of modes)
      console.log(m, median(m, "cpuUs") / 1000, median(m, "wallNs") / 1e6);
  }
}
function main() {
  const args = process.argv.slice(2);
  assert.ok(
    !args.length ||
      (args.length === 1 &&
        ["--measure", "--replay", "--bench"].includes(args[0])),
  );
  if (args[0] === "--measure") {
    const doc = replay(true);
    check(doc);
    const bytes = JSON.stringify(doc) + "\n";
    fs.writeFileSync(file, bytes, { flag: "wx" });
    console.log(sha(bytes));
    report(doc);
    return;
  }
  const bytes = fs.readFileSync(file);
  assert.equal(sha(bytes), pin);
  const doc = JSON.parse(bytes);
  check(doc);
  if (args.length) {
    const fresh = replay(args[0] === "--bench");
    assert.deepEqual(fresh.data, doc.data);
    if (args[0] === "--bench") {
      check(fresh);
      report(fresh);
    }
  }
  console.log("Verified Queensland seller window updates", doc.node);
}
if (require.main === module) main();
module.exports = {
  assess,
  run,
  intervals,
  benchmark,
  check,
  begin,
  end,
  DAY,
  SPAN,
  sample,
  modes,
};
