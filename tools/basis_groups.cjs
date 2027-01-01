"use strict";
// One trusted price epoch, one zone, one guest, one unit. This object must
// never be shared between revisions. Empty/unknown policies require a full read.
const key = (v) => typeof v === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/.test(v);
const money = (v) => Number.isSafeInteger(v) && v >= 0 && v < 1e12 && !Object.is(v, -0);
function check(ok) {
  if (!ok) throw Error("확인 범위와 회차, 요금 구분, 견적을 점검하세요.");
}
function group({ items, approved, complete, scope, revision, until, now }) {
  check(approved === true && (complete === false || complete === true));
  check(Array.isArray(items) && items.length >= 1 && items.length <= 2000);
  check(Array.isArray(scope) && scope.length === 3 && Array.from(scope).every(key));
  check(Number.isSafeInteger(revision) && revision >= 1);
  check(Number.isSafeInteger(until) && Number.isSafeInteger(now) && now >= 0 && now < until);
  const binding = [scope[0], scope[1], scope[2]];
  const seen = new Set(),
    groups = new Map(),
    heads = new Map(),
    lines = [];
  for (const row of items) {
    check(Array.isArray(row) && row.length === 4);
    const [id, unit, delivery, handling] = row;
    check(key(id) && !seen.has(id.toLowerCase()) && money(unit));
    seen.add(id.toLowerCase());
    check((delivery === null || key(delivery)) && (handling === null || key(handling)));
    const bucket =
      complete && delivery !== null && handling !== null
        ? JSON.stringify([delivery, handling])
        : JSON.stringify([id]);
    if (!groups.has(bucket)) {
      groups.set(bucket, id);
      heads.set(id, unit);
    }
    lines.push([id, unit, groups.get(bucket)]);
  }
  let used = false;
  const expand = (batch) => {
    check(!used);
    used = true;
    check(
      batch &&
        batch.revision === revision &&
        batch.approved === true &&
        Array.isArray(batch.scope) &&
        batch.scope.length === 3 &&
        binding.every((v, i) => batch.scope[i] === v) &&
        Number.isSafeInteger(batch.now) &&
        batch.now >= now &&
        batch.now < until,
    );
    check(Array.isArray(batch.rows) && batch.rows.length === heads.size);
    const extra = new Map();
    for (const row of batch.rows) {
      check(Array.isArray(row) && row.length === 3);
      const [id, unit, total] = row;
      check(
        heads.has(id) &&
          !extra.has(id) &&
          money(unit) &&
          heads.get(id) === unit &&
          money(total) &&
          unit <= total,
      );
      extra.set(id, total - unit);
    }
    return lines.map(([id, unit, source]) => {
      const value = unit + extra.get(source);
      check(money(value));
      return [id, value];
    });
  };
  return { select: [...heads.keys()], expand };
}
module.exports = { group };
