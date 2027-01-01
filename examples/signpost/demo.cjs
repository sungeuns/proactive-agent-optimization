"use strict";
// Local replay. Never derive a watch from a merchant link or send a private limit.
const assert = require("node:assert/strict");
const { discover, reuse, verify, pick } = require("../../tools/signpost.cjs");
const { watch, other, links, doc, snapshot } = require("./public.json");
const now = 1800000001;
const plan = discover(watch, links, now);
assert(plan);
const inline = pick(plan, snapshot, now);
assert.deepEqual(inline, {
  id: 10,
  sku: "OW-0",
  unit: 80001,
  quote: "separate",
});
// If a separate description was requested, failure to verify ends the read.
assert(verify(plan, doc, now));
const confirmed = pick(plan, snapshot, now);
assert.deepEqual(confirmed, inline);
const next = reuse(plan, other, now);
assert(next);
assert.equal(pick(next, snapshot, now), null);
assert.equal(pick(plan, snapshot, snapshot.until), null);
assert.equal(discover(watch, [...links, links[1]], now), null);
console.log("OW-0 · 80,001원 · 두 경로 일치 · 배송 포함 총액 확인 필요");
console.log("OW-1 · 재고 조건 불충족 · 만료된 가격과 충돌하는 안내도 제외");
