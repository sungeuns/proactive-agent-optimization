"use strict";
// Single-use decision process in a synthetic KRW shop. The parent supplies the
// database record and lab cart, and never lets this process contact a store.
const { parse: read, plan, review } = require("../tools/bookmark.cjs");
function tick({ record: r, end, reply, cart }, now = Date.now()) {
  const modes = ["drop", "change", "always"];
  if (
    !r ||
    !modes.includes(r.mode) ||
    r.authorized !== true ||
    r.done !== false ||
    !Number.isSafeInteger(end) ||
    !Number.isSafeInteger(now) ||
    now >= end ||
    r.item?.origin !== "https://offerwatch.invalid" ||
    r.item?.sku !== "L-ASCII" ||
    r.item?.id !== 10 ||
    !Number.isSafeInteger(r.last) ||
    r.last <= 0
  )
    return { op: "stop" };
  const items = [r.item],
    url = plan(items);
  if (!url) return { op: "stop" };
  if (!reply) return { op: "read", url };
  const p = review(items, reply)?.[0];
  if (p?.state !== "cart_needed") return { op: "hold" };
  const unit = p.unit;
  if (
    (r.mode === "drop" && unit >= r.last) ||
    (r.mode === "change" && unit === r.last)
  )
    return { op: "skip", unit };
  if (!cart) return { op: "cart", id: r.item.id, unit };
  if (
    cart.status !== "ready" ||
    cart.sku !== r.item.sku ||
    cart.currency !== "KRW" ||
    cart.decimals !== 0 ||
    cart.count !== 1 ||
    cart.coupon_applied !== true ||
    cart.discount !== 10000 ||
    cart.tax !== 0 ||
    !Number.isSafeInteger(cart.shipping) ||
    cart.shipping < 0 ||
    !Number.isSafeInteger(cart.total) ||
    cart.total <= 0 ||
    cart.total !== unit + cart.shipping - cart.discount ||
    cart.total > 100000
  )
    return { op: "hold", unit };
  return { op: "show", unit, sku: r.item.sku, total: cart.total };
}
module.exports = { tick };
if (require.main === module) {
  if (process.argv[2] !== "--lab") process.exitCode = 2;
  else
    console.log(
      JSON.stringify(tick(read(require("node:fs").readFileSync(0, "utf8")))),
    );
}
