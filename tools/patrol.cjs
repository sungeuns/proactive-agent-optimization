"use strict";
// One product, one destination and a fixed per-item delivered-price limit.
// Work only with observed samples. Do not impute the dates between observations.
const { prepare } = require("./switch.cjs");
const check = (ok) => {
  if (!ok) throw Error("전체 회차의 순서, 상품 목록, 구역과 배송비를 다시 확인하세요.");
};
const array = (v, n) => Array.isArray(v) && v.length === n;
const nat = (v) => Number.isSafeInteger(v) && v >= 0 && !Object.is(v, -0);
const price = (v) => nat(v) && v > 0 && v < 1e12;
const cost = (p, fee) => nat(fee) && price(p + fee);

function recorder() {
  let identity, zero, last;
  const events = [];
  function push(observation) {
    check(array(observation, 3) && events.length < 288);
    const [start, end, raw] = observation;
    check(nat(start) && nat(end) && end >= start && (!events.length || start > last));
    const { rates, catalog } = prepare(raw);
    const current = JSON.stringify([catalog, rates[0][0]]);
    check(identity === undefined || current === identity);
    check(end - (zero ?? start) <= 86400000);
    const frame = raw.items.map(([, unit, , cls]) => {
      if (unit === null) return null;
      const p = Number(unit);
      const fees = rates.map((r) => (p >= r[3] ? 0 : r[1 + Number(cls)]));
      check(fees.every((f) => cost(p, f)));
      return [p, ...fees];
    });
    // Keep the original identifiers only to verify new readings, never export
    // them, the absolute time, the customer location, or a checkout URL.
    identity = current;
    zero ??= start;
    last = end;
    events.push([start - zero, end - zero, frame]);
  }
  function finish() {
    check(events.length >= 2);
    return ["patrol-1", structuredClone(events)];
  }
  return { push, finish };
}
function validate(trace) {
  check(array(trace, 2) && trace[0] === "patrol-1");
  const events = trace[1];
  check(Array.isArray(events) && events.length >= 2 && events.length <= 288);
  let last = -1,
    width;
  for (const e of events) {
    check(array(e, 3));
    const [start, end, rows] = e;
    check(
      nat(start) &&
        nat(end) &&
        (last < 0 ? start === 0 : start > last) &&
        end >= start &&
        end <= 86400000,
    );
    check(Array.isArray(rows) && rows.length >= 1 && rows.length <= 100);
    width ??= rows.length;
    check(rows.length === width);
    for (const row of rows) {
      if (row === null) continue;
      check(array(row, 3) && price(row[0]) && cost(row[0], row[1]) && cost(row[0], row[2]));
    }
    last = end;
  }
  return events;
}
function parseTrace(raw) {
  check(typeof raw === "string" && raw.length <= 1400000);
  const s = raw.trim();
  const trace = JSON.parse(s);
  check(JSON.stringify(trace) === s);
  validate(trace);
  return trace;
}
function project(trace, zone) {
  check(zone === "special" || zone === "default");
  return validate(trace).map(([, , rows]) =>
    rows.map((r) => r && [r[0], r[zone === "special" ? 1 : 2]]),
  );
}

function series(frames) {
  check(Array.isArray(frames) && frames.length >= 2 && frames.length <= 288);
  const n = frames[0]?.length;
  check(n >= 1 && n <= 2000 && frames.length * n <= 64000);
  for (const frame of frames) {
    check(array(frame, n));
    for (const q of frame) {
      if (q === null || q === "?") continue;
      check(array(q, 2) && price(q[0]) && (q[1] === null || cost(...q)));
    }
  }
  return frames;
}
const total = (q) => (q === null ? Infinity : q[0] + q[1]);
const unknown = (q) => q === "?" || (q !== null && q[1] === null);

function inspect(track, budget, id) {
  if (track.some(unknown)) return { id, track, kind: "unknown" };
  let first = -1,
    later = -1,
    checks = 0,
    exits = 0,
    repeat = 0,
    priorMin = Infinity;
  let kind = "never",
    band = null,
    eligible = false;
  const bands = [];
  for (const [i, q] of track.entries()) {
    const prev = track[i - 1];
    const amount = total(q);
    const fit = amount <= budget;
    if (eligible && !fit) exits++;
    if (q && prev && q[0] === prev[0] && amount < priorMin) {
      // New all-time minimum. Each integer budget in this interval enters
      // for the first time and the intervals of one product cannot overlap.
      bands.push([i, amount, priorMin - 1]);
    }
    if (fit && !eligible) {
      if (first >= 0) repeat++;
      else {
        first = i;
        kind =
          i === 0
            ? "start"
            : !prev
              ? "listed"
              : q[0] === prev[0]
                ? "shipping"
                : q[1] === prev[1]
                  ? "unit"
                  : "both";
        if (kind === "shipping") band = [amount, priorMin - 1];
      }
    }
    if (later < 0 && q && q[0] <= budget && (!prev || q[0] !== prev[0])) {
      checks++;
      if (fit) later = i;
    }
    eligible = fit;
    priorMin = Math.min(amount, priorMin);
  }
  return { id, track, kind, first, later, checks, exits, repeat, bands, band };
}
function audit(frames, budget) {
  check(price(budget));
  const [initial] = series(frames);
  const items = initial.map((_, i) =>
    inspect(
      frames.map((frame) => frame[i]),
      budget,
      i + 1,
    ),
  );
  const known = items.filter((r) => r.kind !== "unknown");
  const ready = known.filter((r) => r.first >= 0);
  const tally = { start: 0, listed: 0, shipping: 0, unit: 0, both: 0, never: 0, unknown: 0 };
  for (const r of items) tally[r.kind]++;
  const sum = (f) => known.reduce((s, r) => s + Number(f(r)), 0);
  const fixed = frames.map((_, i) => ({
    step: i,
    checks: sum((r) => r.track[i] !== null && r.track[i][0] <= budget),
    found: sum((r) => total(r.track[i]) <= budget),
    timely: sum((r) => r.first === i),
  }));
  const best = fixed.reduce((a, b) => (a.found >= b.found ? a : b));
  const once = {
    checks: sum((r) => r.checks > 0),
    found: sum((r) => r.checks === 1 && r.later >= 0),
    timely: sum((r) => r.checks === 1 && r.later === r.first && r.first >= 0),
  };
  const changes = {
    checks: sum((r) => r.checks),
    found: ready.filter((r) => r.later >= 0).length,
    timely: ready.filter((r) => r.first === r.later).length,
  };
  const complete = { checks: ready.length, found: ready.length, timely: ready.length };
  return {
    summary: {
      size: items.length,
      known: known.length,
      steps: frames.length,
      firsts: ready.length,
      tally,
      exits: sum((r) => r.exits),
      repeat: sum((r) => r.repeat),
      anyBudget: sum((r) => r.bands.length > 0),
      once,
      changes,
      complete,
      best,
    },
    items,
    fixed,
    budget,
  };
}
function thin(result, budget, stride, phase) {
  check(
    price(budget) &&
      budget === result.budget &&
      nat(stride) &&
      stride > 0 &&
      nat(phase) &&
      phase < stride &&
      phase < result.fixed.length,
  );
  let found = 0,
    timely = 0;
  for (const r of result.items) {
    if (r.kind === "unknown" || r.first < 0) continue;
    for (let i = phase; i < r.track.length; i += stride) {
      if (total(r.track[i]) <= budget) {
        found++;
        if (i === r.first) timely++;
        break;
      }
    }
  }
  return { found, timely };
}

module.exports = { recorder, parseTrace, project, audit, thin, series };
