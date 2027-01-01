"use strict";

// One trusted, continuous price stream in integer minutes. Discard the index
// at a gap, a change of scope or a stop in availability. Feed all changes up
// to now before at(now). A price change is effective at its own minute.
const MAX = 1e12;
function requireValue(ok) {
  if (!ok) throw new Error("Invalid price window");
}
function integer(x, lo = 0, hi = MAX) {
  requireValue(Number.isSafeInteger(x) && x >= lo && x <= hi);
}
// Same order as Math.max, including the signed zero edge case.
function above(a, b) {
  return a > b || (Object.is(a, 0) && Object.is(b, -0));
}
function index(scope, minutes) {
  let first,
    through = -1,
    total;
  // Earlier retained prices are strictly higher and expire sooner.
  let head = null,
    tail = null,
    count = 0;
  function expire(now) {
    while (head && head.until <= now) {
      head = head.newer;
      if (head) head.older = null;
      else tail = null;
      count--;
    }
  }
  function push(stamp, value) {
    integer(stamp);
    integer(value, -MAX);
    requireValue(stamp > through);
    expire(stamp);
    if (through === -1) first = stamp;
    else if (above(total, value)) {
      // The old price was valid until this change, however long it lasted.
      const entry = {
        value: total,
        until: stamp + minutes,
        older: tail,
        newer: null,
      };
      if (tail) tail.newer = entry;
      else head = entry;
      tail = entry;
      count++;
    } else {
      while (tail && !above(tail.value, value)) {
        tail = tail.older;
        if (tail) tail.newer = null;
        else head = null;
        count--;
      }
    }
    through = stamp;
    total = value;
  }
  function at(now) {
    integer(now);
    requireValue(now >= through && first <= now - minutes);
    expire(now);
    through = now;
    return {
      v: 1,
      scope,
      through,
      minutes,
      total,
      high: head ? head.value : total,
    };
  }
  // Schedule the next reduction of high only if the stream stays unchanged.
  // This is not a freshness guarantee: any new push invalidates the schedule.
  function nextExpiry() {
    return head && head.until <= MAX ? head.until : null;
  }
  function size() {
    return count + 1;
  }
  return Object.freeze({ push, at, nextExpiry, size });
}
function create(scope, rows, minutes = 180) {
  requireValue(
    typeof scope === "string" && /^[a-zA-Z0-9_.:-]{1,96}$/.test(scope),
  );
  integer(minutes, 1, 525600);
  requireValue(Array.isArray(rows) && rows.length > 0 && rows.length <= 50000);
  const state = index(scope, minutes);
  for (const row of rows) {
    requireValue(Array.isArray(row) && row.length === 2);
    state.push(row[0], row[1]);
  }
  return state;
}
module.exports = Object.freeze({ create });
