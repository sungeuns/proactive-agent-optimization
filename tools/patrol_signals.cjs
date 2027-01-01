"use strict";
// Local counterfactual replay. The public side cannot read a subscriber's
// budget or cached fee. Each call covers a complete ordered product series.
const { audit, thin } = require("./patrol.cjs");
function check(x) {
  if (!x) throw Error("전체 상품 기록의 순서와 금액을 확인하세요.");
}
const nat = (n) => Number.isSafeInteger(n) && n >= 0 && n < 1e12 && !Object.is(n, -0);
function publish(track) {
  check(Array.isArray(track) && track.length >= 2 && track.length <= 288);
  const events = [];
  for (const [i, q] of track.entries()) {
    check(
      q === null ||
        (Array.isArray(q) &&
          q.length === 2 &&
          nat(q[0]) &&
          q[0] > 0 &&
          nat(q[1]) &&
          nat(q[0] + q[1])),
    );
    const prev = track[i - 1];
    if (i && q?.[0] === prev?.[0] && q?.[1] === prev?.[1]) continue;
    const dirty = !prev || !q || q[1] !== prev[1];
    events.push([events.length + 1, i, q?.[0] ?? null, dirty]);
  }
  return events;
}
// An offline replay over a previously approved, ordered series. Never infer
// eligibility from a stale shipping fee. Stop on a gap or an invalid quote.
function replay(events, budget, quote) {
  check(
    nat(budget) && budget > 0 && Array.isArray(events) && events.length && events.length <= 288,
  );
  let fee = null,
    previous = -1,
    checks = 0,
    unit = null;
  for (const [j, event] of events.entries()) {
    check(Array.isArray(event) && event.length === 4);
    const [revision, i, p, dirty] = event;
    check(revision === j + 1 && nat(i) && i < 288 && i > previous && (j !== 0 || i === 0));
    check(typeof dirty === "boolean" && (p === null || (nat(p) && p > 0)));
    check(dirty || (p !== null && unit !== null && p !== unit));
    previous = i;
    unit = p;
    if (dirty) fee = null;
    if (p === null || p > budget || (fee !== null && p + fee > budget)) continue;
    const q = quote(i);
    check(Array.isArray(q) && q.length === 2 && q[0] === p && nat(q[1]) && nat(p + q[1]));
    fee = q[1];
    checks++;
    if (p + fee <= budget) return { first: i, checks };
  }
  return { first: -1, checks };
}
function measure(frames, budget) {
  const result = audit(frames, budget);
  let edits = 0,
    checks = 0,
    hits = 0;
  for (const row of result.items) {
    if (row.kind === "unknown") continue;
    const signals = publish(row.track);
    edits += signals.length - 1;
    const attempt = replay(signals, budget, (i) => row.track[i]);
    check(attempt.first === row.first);
    checks += attempt.checks;
    hits += Number(attempt.first >= 0);
  }
  const cadence = {};
  for (const k of [2, 4, 8])
    if (k <= frames.length) {
      cadence[k] = Array.from({ length: k }, (_, phase) => thin(result, budget, k, phase));
    }
  return {
    ...result,
    summary: { ...result.summary, edits, flag: { checks, found: hits, timely: hits }, cadence },
  };
}
module.exports = { publish, replay, measure };
