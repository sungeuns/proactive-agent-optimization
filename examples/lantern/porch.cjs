"use strict";

// Fixed examples for a checkout block. No request, cart token, customer or order.
const { decide } = require("../../tools/lantern_porch.cjs");
const START = Date.UTC(2026, 11, 28);

function sample({ cap = false, change = 0 } = {}) {
  const unit = 104200 + change;
  const gross = 2 * unit + 104300;
  const discount = cap ? 10000 : 15000;
  const net = gross - discount;
  return {
    permitted: true,
    same: true,
    start: START,
    now: START + 700,
    until: START + 30000,
    expected: "leaf23",
    budget: 297700,
    total: net,
    data: {
      items: [
        ["TEA-51", 2, unit, 2 * unit - (cap ? 5000 : 10000)],
        ["TEA-52", 1, 104300, 99300],
      ],
      count: 3,
      code: "leaf23",
      currency: "KRW",
      prec: 0,
      gross,
      discount,
      shipping: 0,
      tax: 0,
      fees: 0,
      net,
      destination: true,
      free: true,
      stockError: false,
      clean: true,
      ready: true,
    },
  };
}

function demo() {
  const shortage = sample();
  shortage.total = 198500;
  Object.assign(shortage.data, {
    items: [
      ["TEA-51", 1, 104200, 99200],
      ["TEA-52", 1, 104300, 99300],
    ],
    count: 2,
    gross: 208500,
    discount: 10000,
    net: 198500,
  });
  const empty = sample();
  Object.assign(empty.data, { stockError: true, clean: false });
  const original = sample();
  const cases = [
    ["세 개 모두 할인", original],
    ["두 개만 할인", sample({ cap: true })],
    ["TEA-51 단가 1원 하락", sample({ change: -1 })],
    ["TEA-51 단가 1원 상승", sample({ change: 1 })],
    [
      "화면에 이전 합계가 남음",
      { ...sample({ cap: true }), total: original.total },
    ],
    ["합계가 아직 안 보임", { ...original, total: null }],
    ["세 개에서 두 개로 감소", shortage],
    ["품절 오류", empty],
    ["다른 장바구니", { ...original, same: false }],
    [
      "마감까지 599ms",
      { ...original, now: original.start + 1500, until: original.start + 2099 },
    ],
    ["동의 철회", { permitted: false }],
  ];
  return cases.map(([scenario, input]) => {
    const state = decide(input);
    return state === "within" || state === "over"
      ? { scenario, state, krw: input.total }
      : { scenario, state };
  });
}

module.exports = { sample, demo };
if (require.main === module) {
  if (process.argv.length !== 2) throw Error("가상 입력만 사용합니다.");
  console.log(JSON.stringify(demo(), null, 2));
}
