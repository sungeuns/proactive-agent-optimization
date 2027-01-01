"use strict";
// Staging only. The shop supplies both records from the same approved
// catalog and market. Reuse the PRICE observation time, never renew its age.
const { prepare } = require("./switch.cjs");
const ok = (v) => {
  if (!v) throw Error("등급 정정의 기준 상품과 구역, 관측 시각을 확인하세요.");
};
function reconcile({ initial, at, terms, observedAt, approved }) {
  ok(
    approved === true &&
      Number.isSafeInteger(at) &&
      at >= 0 &&
      Number.isSafeInteger(observedAt) &&
      observedAt >= at,
  );
  const base = prepare(initial);
  ok(
    terms &&
      Object.keys(terms).sort().join(",") === "items,zones" &&
      Array.isArray(terms.items) &&
      terms.items.length === base.catalog.length,
  );
  const items = terms.items.map((r, i) => {
    ok(Array.isArray(r) && r.length === 2 && r[0] === base.catalog[i] && typeof r[1] === "boolean");
    return [...initial.items[i].slice(0, 3), r[1]];
  });
  const snapshot = { items, zones: structuredClone(terms.zones) };
  const updated = prepare(snapshot);
  ok(base.rates[0][0] === updated.rates[0][0]);
  return { snapshot, at };
}
module.exports = { reconcile };
