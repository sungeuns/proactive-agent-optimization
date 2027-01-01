"use strict";
// Replay two synthetic checks from public fields and an independent KRW guest cart.
const assert = require("node:assert/strict");
const { origin, method, Reader } = require("../../tools/doorway.cjs");
const root = origin + "/wp-json/offerwatch/v1/";
const now = 1800000000;
const record = {
  origin,
  approved: true,
  limit: 100000,
  coupon: 10000,
  end: now + 600,
  items: [
    { id: 10, sku: "DP01", url: origin + "/product/example-dp01/" },
    { id: 11, sku: "DP02", url: origin + "/product/example-dp02/" },
  ],
};
const link = {
  rel: "service-desc",
  type: "application/json",
  href: root + "doorway",
  "data-doorway": "v1",
};
const description = {
  format: "offerwatch-doorway-1",
  mode: "snapshot",
  method: "GET",
  endpoint: root + "prices",
  representation: "ow-lab/1",
  currency: "KRW",
  market: "lab-kr",
  quote: "separate",
};
const data = {
  format: "ow-lab/1",
  market: "lab-kr",
  currency: "KRW",
  observed: now,
  until: now + 30,
  items: [
    [10, "DP01", 150000, 1],
    [11, "DP02", 100000, 1],
  ],
};
const quote = {
  status: "ready",
  sku: "DP02",
  currency: "KRW",
  decimals: 0,
  count: 1,
  shipping: 0,
  discount: 10000,
  tax: 0,
  total: 90000,
  coupon_applied: true,
};
function replay(inline) {
  // Save only an enum alongside the pre-authorized watch. The listing is still closed.
  const hint = method([
    inline ? { ...link, "data-prices": root + "prices" } : link,
  ]);
  const reader = new Reader(
    inline ? "inline" : "link",
    record,
    JSON.parse(JSON.stringify(hint)),
  );
  const output = [];
  for (const t of [now + 1, now + 4]) {
    const request = reader.request(t);
    const item = reader.read(
      {
        status: 200,
        url: request.url,
        data: request.kind === "doc" ? description : data,
      },
      t,
    );
    const alert = item ? reader.confirm(quote, t) : null;
    output.push([request.kind, alert]);
  }
  return output;
}
if (require.main === module) {
  for (const inline of [true, false]) {
    const result = replay(inline);
    const shown = result.filter(([, v]) => v);
    assert.deepEqual(shown, [["prices", { sku: "DP02", total: 90000 }]]);
    console.log(
      inline ? "페이지에 조회 방법 포함" : "별도 설명 문서",
      String(result.findIndex(([, v]) => v) + 1) + "번째 확인 · DP02 · 배송 포함 90,000원",
    );
  }
}
module.exports = { root, now, record, link, description, data, quote, replay };
