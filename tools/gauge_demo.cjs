"use strict";
// Issuer input stays in this synthetic shop. Each private registration receives
// the same pair of notices. Only a separate, current cart can return an amount.
const { publish, enroll } = require("./gauge_caps.cjs");
const shop = {
  scope: ["local", "winter", "west"],
  caps: [9999, 10000, 10001],
  approved: true,
  allowInference: true,
};
function simulate(budget) {
  const grant = {
    scope: shop.scope,
    caps: shop.caps,
    budget,
    item: "P1",
    id: "test",
    from: 10,
    until: 1800,
    approved: true,
  };
  const reserve = enroll(grant);
  const attempts = [];
  for (const [i, amount] of [10002, 10001, 10000, 9999].entries()) {
    const at = 100 * (i + 1);
    const rev = i + 1;
    const text = publish(shop, { rev, at, end: at + 100, rows: [["P1", amount]] });
    const confirm = reserve({ text, head: rev, now: at + 5, current: grant });
    if (!confirm) continue;
    const cart = {
      scope: shop.scope,
      rev,
      item: "P1",
      checked: at + 20,
      available: true,
      total: amount,
    };
    const verified = confirm({ cart, head: rev, now: at + 25, current: grant });
    attempts.push({ rev, verified });
  }
  return attempts;
}
module.exports = { simulate };
if (require.main === module) {
  for (const budget of [9998, ...shop.caps]) {
    console.log("가상 한도", budget, "원 · 새 확인 결과", JSON.stringify(simulate(budget)));
  }
}
