"use strict";
// For a complete local store observation. The caller binds input and enrollment
// to a single transaction before exposing any part of the new snapshot.
const B = require("./bounds.js"),
  F = require("./frontier.js"),
  M = require("./meter.cjs");
const check = (ok) => {
  if (!ok) throw Error("연결 시점과 매장, 등록판, 상품 관측을 다시 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
function validate(v) {
  F.context(v.scope);
  check(
    tick(v.step) &&
      tick(v.observedAt) &&
      tick(v.validUntil) &&
      v.validUntil > v.observedAt &&
      [1, 2].includes(v.depth) &&
      Array.isArray(v.rows) &&
      v.rows.length <= 100 &&
      (!v.rows.length || v.step > 0),
  );
  if (v.rows.length) F.validateRows(v.rows);
  for (const [, p, t] of v.rows) check(p !== null && t !== null);
}
function view(state, meter) {
  const { scope, step, validUntil, duration, depth, initial, pairs, last } = M.validate(state);
  check(step >= 0 && meter.fee === last.fee && meter.threshold === last.threshold);
  const products = B.parse(
    JSON.stringify(meter.products),
    pairs.map((x) => x[0]),
  );
  const rows = [];
  for (const [i, [sku, p]] of products.rows.entries()) {
    check(sku === pairs[i][1]);
    if (p === null || Number(p) >= initial[i]) continue;
    const total = Number(p) + (Number(p) < last.threshold ? last.fee : 0);
    rows.push([sku, p, String(total)]);
  }
  const v = {
    scope: F.context(scope),
    step,
    observedAt: validUntil - duration,
    validUntil,
    depth,
    rows,
  };
  validate(v);
  return v;
}
function select(previous, current) {
  validate(current);
  const { scope, step, observedAt, validUntil, depth } = current;
  if (previous !== null) {
    validate(previous);
    check(
      previous.step < step &&
        previous.validUntil <= observedAt &&
        previous.depth === depth &&
        JSON.stringify(F.context(previous.scope)) === JSON.stringify(F.context(scope)),
    );
  }
  // Each watch has fixed upper bounds. A newly eligible item must improve
  // on at least one amount or return from an unavailable state.
  const prior =
    previous && previous.step + 1 === step ? new Map(previous.rows.map((x) => [x[0], x])) : new Map();
  const rows = current.rows.filter(([sku, p, t]) => {
    const old = prior.get(sku);
    return !old || Number(p) < Number(old[1]) || Number(t) < Number(old[2]);
  });
  if (!rows.length) return null;
  const text = JSON.stringify([
    "meter-1",
    Object.values(F.context(scope)),
    0,
    step,
    observedAt,
    validUntil,
    depth,
    rows,
  ]);
  F.readMeter(text, { ...current, registeredStep: 0, approved: true });
  return text;
}
module.exports = { view, select, validate };
