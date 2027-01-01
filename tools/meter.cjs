"use strict";
// Online exact observations for one explicitly authorized, fixed cohort.
const F = require("./frontier.js");
const B = require("./bounds.js");
const { createHash } = require("node:crypto");
const check = (x) => {
  if (!x) throw Error("매장 승인 범위, 배송 조건, 등록 상품과 관측 순서를 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
const won = (n) => tick(n) && n < 1e12;
const key = (data) => createHash("sha256").update(JSON.stringify(data)).digest("hex");
function seal(value) {
  return { ...value, binding: key(value) };
}
function start({ scope, pairs, depth, duration, approved }) {
  check(
    approved === true &&
      (depth === 1 || depth === 2) &&
      tick(duration) &&
      duration >= 1000 &&
      duration <= 86400000,
  );
  check(
    Array.isArray(pairs) &&
      pairs.every((x, i) => Array.isArray(x) && x.length === 2 && (!i || pairs[i - 1][0] < x[0])),
  );
  B.ids(pairs.map((x) => x[0]));
  F.validateRows(pairs.map(([, sku]) => [sku, null, null]));
  return seal({
    scope: F.context(scope),
    pairs: pairs.map((x) => [...x]),
    depth,
    duration,
    step: -1,
    validUntil: 0,
    last: null,
    initial: [],
    kept: [],
  });
}
function validate(state) {
  const { binding, ...rest } = state;
  check(binding === key(rest));
  return state;
}
// Sort by unit price, then delivered price. A row is redundant when at least
// depth other observations cost no more on either axis. Ties count as distinct
// observations. Discarded dominators have enough retained substitutes.
function retain(points, depth) {
  const sorted = points.slice().sort(([p, a], [q, b]) => p - q || a - b);
  let first = Infinity,
    second = Infinity;
  const keep = [];
  for (const point of sorted) {
    const t = point[1];
    if ((depth === 1 ? first : second) <= t) continue;
    keep.push([point[0], t]);
    if (t <= first) {
      second = first;
      first = t;
    } else second = t;
  }
  return keep;
}
function observe(state, snapshot, observedAt) {
  const { scope, pairs, step: past, depth, duration } = validate(state);
  check(
    tick(observedAt) &&
      observedAt >= state.validUntil &&
      tick(observedAt + duration) &&
      tick(past + 1),
  );
  check(
    snapshot &&
      Object.keys(snapshot).length === 3 &&
      won(snapshot.fee) &&
      won(snapshot.threshold) &&
      Array.isArray(snapshot.products),
  );
  const { fee, threshold } = snapshot;
  const input = B.parse(
    JSON.stringify(snapshot.products),
    pairs.map((x) => x[0]),
  );
  const step = past + 1,
    validUntil = observedAt + duration;
  const rows = [],
    kept = [],
    initial = [];
  for (const [i, [sku, raw]] of input.rows.entries()) {
    check(sku === pairs[i][1] && (step > 0 || raw !== null));
    const p = Number(raw),
      base = step ? state.initial[i] : p;
    initial.push(base);
    const prior = state.kept[i] ?? [];
    const total = p + (p < threshold ? fee : 0);
    check(won(total));
    if (raw === null || p >= base || prior.filter(([x, y]) => x <= p && y <= total).length >= depth) {
      kept.push(prior.map((x) => [...x]));
      continue;
    }
    rows.push([sku, raw, String(total)]);
    kept.push(retain([...prior, [p, total]], depth));
  }
  const file = rows.length
    ? JSON.stringify(["meter-1", Object.values(scope), 0, step, observedAt, validUntil, depth, rows])
    : null;
  if (file)
    F.readMeter(file, {
      scope,
      registeredStep: 0,
      step,
      observedAt,
      validUntil,
      depth,
      approved: true,
    });
  const changed = !!state.last && (state.last.fee !== fee || state.last.threshold !== threshold);
  const next = seal({
    scope: { ...scope },
    pairs: pairs.map((x) => [...x]),
    depth,
    duration,
    step,
    validUntil,
    last: { fee, threshold },
    initial,
    kept,
  });
  return { state: next, file, changed };
}
module.exports = { start, observe, validate };
