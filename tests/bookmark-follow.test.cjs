"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { tick } = require("../optional/bookmark_tick.cjs");
const B = require("../tools/bookmark.cjs");
const { saved } = require("../results/measured/bookmark-popup.json");
const demo = require("../examples/bookmark/demo.cjs");
function input() {
  const reply = structuredClone(demo.reply);
  reply.url = B.plan([saved]);
  Object.assign(reply.rows[0], {
    sku: saved.sku,
    id: saved.id,
    permalink: saved.url,
  });
  return {
    end: 5000,
    record: {
      mode: "always",
      item: saved,
      authorized: true,
      last: 99999,
      done: false,
    },
    reply,
    cart: {
      status: "ready",
      sku: saved.sku,
      currency: "KRW",
      decimals: 0,
      count: 1,
      coupon_applied: true,
      discount: 10000,
      shipping: 5000,
      tax: 0,
      total: 94999,
    },
  };
}
test("a fresh decision rejects expired grants or a replay after delivery", () => {
  const obj = input();
  assert.equal(tick(obj, 4999).op, "show");
  assert.equal(tick(obj, 5000).op, "stop");
  for (const patch of [
    { authorized: false },
    { authorized: "true" },
    { done: true },
    { mode: "other" },
  ]) {
    assert.equal(
      tick({ ...obj, record: { ...obj.record, ...patch } }, 100).op,
      "stop",
    );
  }
});
test("consistent delivery totals only", () => {
  const obj = input();
  for (const change of [
    { total: 1 },
    { sku: "L-OTHER" },
    { count: 2 },
    { status: "unavailable" },
    { coupon_applied: false },
    { currency: "USD" },
    { shipping: 15000, total: 104999 },
    { shipping: -1, total: 89998 },
  ]) {
    assert.equal(
      tick({ ...obj, cart: { ...obj.cart, ...change } }, 100).op,
      "hold",
    );
  }
  obj.reply.rows[0].permalink = saved.origin + "/product/retired-lamp/";
  assert.equal(tick(obj, 100).op, "hold");
});
test("identical public unit and newly eligible shipping", () => {
  const obj = input();
  for (const mode of ["change", "drop", "always"]) {
    obj.record.mode = mode;
    assert.equal(tick(obj, 100).op, mode === "always" ? "show" : "skip");
  }
});
