"use strict";
// A fixed, trusted local channel. Reject unknown fields and unbound evidence.
const assert = require("node:assert/strict");
const api = require("./offerwatch_renew_dropwave.cjs");
const shapes = ["html", "number", "html-short", "number-short"];
const fields = (v, keys) =>
  assert.deepEqual(Object.keys(v).sort(), keys.split(" ").sort());
function price(n) {
  assert(Number.isSafeInteger(n) && n > 0 && n < 1e9);
  return (
    '<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">&#8361;</span>' +
    n.toLocaleString("en-US") +
    "</bdi></span>"
  );
}
function quote(row, q) {
  fields(q, "terms rev id amount end");
  assert.equal(q.terms, api.terms);
  assert.equal(q.rev, row.rev);
  assert.equal(q.amount, api.valid(row));
  assert(
    Number.isSafeInteger(q.id) &&
      q.id > 0 &&
      Number.isSafeInteger(q.end) &&
      q.end >= row.open,
  );
  return q;
}
function receipt(shape, row, q) {
  assert(shapes.includes(shape));
  if (q === null) return null;
  quote(row, q);
  return shape.endsWith("-short")
    ? [q.rev, q.id, q.amount, q.end - row.open]
    : q;
}
function expand(shape, row, v) {
  assert(shapes.includes(shape));
  if (v === null) return null;
  if (!shape.endsWith("-short")) return quote(row, v);
  assert(Array.isArray(v) && v.length === 4 && v.every(Number.isSafeInteger));
  const [rev, id, amount, elapsed] = v;
  return quote(row, {
    terms: api.terms,
    rev,
    id,
    amount,
    end: row.open + elapsed,
  });
}
function offer(shape, row) {
  assert(shapes.includes(shape));
  const { terms, rev, html, open, until } = row;
  const amount = api.valid(row);
  assert.equal(price(amount), html);
  const obj = {
    terms,
    rev,
    ...(shape.startsWith("number") ? { amount } : { html }),
    open,
    until,
  };
  if (row.quote) obj.quote = receipt(shape, row, row.quote);
  return obj;
}
function decode(shape, wire) {
  assert(shapes.includes(shape));
  const number = shape.startsWith("number");
  const has = Object.hasOwn(wire, "quote");
  fields(
    wire,
    "terms rev open until " +
      (number ? "amount" : "html") +
      (has ? " quote" : ""),
  );
  const { terms, rev, open, until } = wire;
  const row = {
    terms,
    rev,
    html: number ? price(wire.amount) : wire.html,
    open,
    until,
  };
  api.valid(row);
  if (has) {
    assert(wire.quote !== null);
    row.quote = expand(shape, row, wire.quote);
  }
  return row;
}
module.exports = { shapes, offer, decode, receipt, expand, price };
