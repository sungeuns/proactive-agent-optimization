"use strict";
const { test } = require("node:test");
const a = require("node:assert/strict");
const B = require("../tools/bookmark.cjs");
const { run } = require("../tools/bookmark_agent.cjs");
const { item, reply } = require("../examples/bookmark/demo.cjs");
function batch(n = 1) {
  const items = Array.from({ length: n }, (_, i) => ({
    ...item,
    id: 20 + i,
    url: item.origin + "/product/lamp-" + i + "/",
    sku: "L-" + i,
  }));
  return {
    items,
    reply: {
      status: 200,
      url: B.plan(items),
      rows: items.map((x) => ({
        ...structuredClone(reply.rows[0]),
        sku: x.sku,
        id: x.id,
        permalink: x.url,
      })),
    },
  };
}
test("bounded Korean JSON, no ambiguous keys", () => {
  for (const s of [
    '{"x":2,"x":3}',
    '{"q":[{"a":0,"\\u0061":3}]}',
    "[".repeat(33) + "]".repeat(33),
    " ".repeat(2000000) + "2",
    "{",
    "NaN",
  ])
    a.throws(() => B.parse(s));
  const v = [{ x: '{}[]{"x":4, "x":3}' }, { a: ["}", { x: "한글" }] }];
  a.deepEqual(B.parse(JSON.stringify(v)), v);
});
test("public item, bounded ASCII SKU and product shapes", () => {
  for (const patch of [
    { origin: "https://other.invalid" },
    { id: 0 },
    { id: "20" },
    { sku: "20" },
    { sku: "0" },
    { sku: "BAD " },
    { total: 1234 },
    { url: item.url + "?variant=queen" },
    { url: item.url + "#id" },
    { url: item.url + "?email=shop" },
    { root: item.origin + "/other/" },
    { url: item.origin + "/%2F/" },
    { url: item.origin + "/%20/" },
    { url: "https://u@offerwatch.invalid/a/" },
    { id: NaN },
  ]) {
    a.equal(B.plan([{ ...item, ...patch }]), null, JSON.stringify(patch));
  }
  const alt = {
    ...item,
    url: item.origin + "/?product=%ec%a0%84%eb%93%b1",
    root: item.origin + "/index.php?rest_route=/",
  };
  a.match(B.plan([alt]), /rest_route=\/wc\/store\/v1\/products&include=20&/);
  const r = structuredClone(reply);
  r.url = B.plan([alt]);
  r.rows[0].permalink = alt.url.replace(/%../g, (x) => x.toUpperCase());
  a.equal(B.review([alt], r)[0].state, "cart_needed");
});
test("reject mixed shops, roots and duplicates, 1 to 100", () => {
  a.equal(B.plan([]), null);
  a.equal(batch(101).reply.url, null);
  for (const change of ["id", "sku", "url", "root", "host"]) {
    const { items } = batch(2);
    if (change === "root")
      items[1].root = item.origin + "/index.php?rest_route=/";
    else if (change === "host")
      items[1] = JSON.parse(
        JSON.stringify(items[1]).replaceAll(
          "offerwatch.invalid",
          "elsewhere.invalid",
        ),
      );
    else items[1][change] = items[0][change];
    a.equal(B.plan(items), null);
  }
  const b = batch(100);
  a.match(b.reply.url, /per_page=100/);
  a.ok(!b.reply.url.includes(b.items[0].sku));
  b.reply.rows.reverse();
  a.deepEqual(
    run(JSON.stringify(b)).review.map((x) => x.id),
    b.items.map((x) => x.id),
  );
});
test("response bound to URL, IDs and status", () => {
  const { items, reply: r } = batch(2),
    [row] = r.rows;
  for (const patch of [
    { status: 302 },
    { status: "200" },
    { url: r.url + "x" },
    { rows: {} },
    { rows: [row, row] },
    { rows: [{ ...row, id: 44 }] },
    { headers: {} },
  ]) {
    a.equal(B.review(items, { ...r, ...patch }), null);
  }
  a.equal(B.review(items, { ...r, rows: [row] })[1].state, "missing");
});
test("wrong product, currency, amount, stock or option cannot become a cart request", () => {
  for (const value of [
    { sku: "WRONG" },
    { type: "variable" },
    { type: "variation" },
    { permalink: item.origin + "/product/other/" },
    { is_in_stock: "true" },
    { extra: 0 },
    ...["USD", 0, null].map((x) => ({
      prices: { ...reply.rows[0].prices, currency_code: x },
    })),
    ...["0", "012", "-77", "1.0", 25, null].map((price) => ({
      prices: { ...reply.rows[0].prices, price },
    })),
    {
      prices: { ...reply.rows[0].prices, price_range: { min_amount: "9000" } },
    },
  ]) {
    const { items, reply: r } = batch(3);
    Object.assign(r.rows[1], value);
    a.deepEqual(
      B.review(items, r).map((x) => x.state),
      ["cart_needed", "review", "cart_needed"],
    );
  }
  for (const patch of [
    { is_on_backorder: true },
    { is_in_stock: false },
    { is_purchasable: false },
  ]) {
    const { items, reply: r } = batch();
    Object.assign(r.rows[0], patch);
    a.deepEqual(B.review(items, r), [{ id: 20, state: "unavailable" }]);
  }
});
test("quarantine both sides of an identity collision, preserve the rest", () => {
  for (const field of ["sku", "permalink"]) {
    const { items, reply: r } = batch(100);
    r.rows[1][field] = r.rows[0][field];
    r.rows.reverse();
    const out = B.review(items, r);
    a.equal(out.filter((x) => x.unit).length, 98);
    a.deepEqual(
      out.slice(0, 2).map((x) => x.state),
      ["review", "review"],
    );
  }
});
test("CLI starts from saved input on each invocation and does not infer consent", () => {
  const { items, reply: r } = batch();
  a.deepEqual(run(JSON.stringify({ items })), { url: r.url, method: "GET" });
  a.deepEqual(run(JSON.stringify({ items, reply: r })), {
    review: [{ id: 20, state: "cart_needed", unit: 99999 }],
  });
  for (const v of [
    { items, notify: true },
    { items, reply: null },
    { items: [{}] },
    {},
    null,
  ])
    a.throws(() => run(JSON.stringify(v)));
});
