"use strict";
// Use only on the trusted seller's own pending observation. Shipping
// cannot add/remove products, relax an approval or extend a deadline.
const { parse } = require("./bounds.js");
const check = (ok) => {
  if (!ok) throw Error("단품의 공개 범위와 같은 매장의 배송 설정을 확인하세요.");
};
const won = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0) && x < 1e12;
function validate(rule) {
  check(
    rule &&
      typeof rule === "object" &&
      !Array.isArray(rule) &&
      Object.keys(rule).sort().join(",") === "fee,threshold" &&
      won(rule.fee) &&
      won(rule.threshold),
  );
  return { fee: rule.fee, threshold: rule.threshold };
}
function policy(raw) {
  check(typeof raw === "string" && raw.length <= 80);
  const pair = validate(JSON.parse(raw));
  check(raw === JSON.stringify(pair) + "\n");
  return pair;
}
function revise(snapshot, terms) {
  check(snapshot && Object.keys(snapshot).sort().join(",") === "fee,products,threshold");
  const { products, fee, threshold } = structuredClone(snapshot);
  validate({ fee, threshold });
  const checked = validate(terms);
  const { rows } = parse(JSON.stringify(products));
  for (const [, price] of rows) {
    if (price !== null) check(won(Number(price) + fee) && won(Number(price) + checked.fee));
  }
  return { ...checked, products };
}
module.exports = { revise, policy };
