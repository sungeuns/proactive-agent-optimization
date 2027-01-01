"use strict";
// Public observations and local decisions only. The host controls grants,
// origin allow-lists, single-use request tags, cart freshness and dispatch.
(() => {
  const B =
    typeof module === "object"
      ? require("./bookmark.cjs")
      : globalThis.OfferWatchBookmark;
  const name = "offerwatch-allowance";
  const valid = (v) => {
    if (!v) throw Error("unsupported conditions");
  };
  const int = (x) =>
    Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0) && x < 1e12;
  const exact = (x, names) =>
    x &&
    Object.getPrototypeOf(x) === Object.prototype &&
    Object.keys(x).length === names.length &&
    names.every((k) => Object.hasOwn(x, k));
  const tag = (x) => typeof x === "string" && /^[0-9a-f]{32}$/.test(x);
  function plan(items, check) {
    const url = B.plan(items);
    if (!url || !tag(check)) return null;
    return url + ",extensions." + name + "&offerwatch_check=" + check;
  }
  function validate(rate) {
    const { unit, flat, shipping, through } = rate;
    valid(
      int(unit) && unit > 0 && int(flat) && int(shipping) && int(unit + flat),
    );
    valid(
      (through === -1 && shipping === flat) ||
        (int(through) && through <= unit && shipping === 0),
    );
  }
  function quote(rate, discount) {
    validate(rate);
    valid(int(discount) && discount <= rate.unit);
    return rate.unit - discount + (discount <= rate.through ? 0 : rate.flat);
  }
  // Only the cap and the free-shipping boundary can minimize the
  // decreasing segments. A cap never implies that partial use is possible.
  function floor(rate, mode, discount) {
    try {
      validate(rate);
      valid(int(discount));
      const d = Math.min(discount, rate.unit);
      const points = [d];
      if (mode === "optional") points.push(0);
      else if (mode === "cap" && rate.through >= 0)
        points.push(Math.min(d, rate.through));
      else valid(mode === "cap" || mode === "required");
      if (mode !== "cap") valid(discount <= rate.unit);
      if (mode === "required") valid(discount > 0);
      let best = null;
      for (const x of points) {
        const total = quote(rate, x);
        if (!best || total < best.total || (total === best.total && x === 0))
          best = { total, discount: mode === "cap" ? null : x };
      }
      return best;
    } catch {
      return null;
    }
  }
  const keys = [
    "profile",
    "id",
    "sku",
    "check",
    "unit",
    "shipping",
    "flat",
    "through",
    "read",
    "until",
  ];
  function unpack(items, reply, check, now) {
    const target = plan(items, check);
    valid(
      target &&
        exact(reply, ["url", "status", "rows"]) &&
        reply.url === target &&
        reply.status === 200 &&
        int(now),
    );
    valid(Array.isArray(reply.rows) && reply.rows.length === items.length);
    const table = new Map();
    const rows = reply.rows.map(({ extensions, ...row }) => {
      valid(extensions && Object.hasOwn(extensions, name));
      const rate = extensions[name];
      valid(
        exact(rate, keys) &&
          rate.profile === "KR-one-fixed-1" &&
          rate.check === check &&
          rate.id === row.id &&
          rate.sku === row.sku &&
          rate.unit === Number(row.prices.price),
      );
      valid(
        int(rate.read) &&
          int(rate.until) &&
          rate.read <= now &&
          now < rate.until &&
          rate.until <= rate.read + 60,
      );
      validate(rate);
      table.set(row.id, rate);
      return row;
    });
    const observed = B.review(items, { url: B.plan(items), status: 200, rows });
    valid(
      observed &&
        observed.every(
          (o) => o.state === "cart_needed" || o.state === "unavailable",
        ),
    );
    return observed
      .filter((o) => o.state === "cart_needed")
      .map((o) => table.get(o.id));
  }
  function rank(x, now) {
    const { items, reply, check, rule } = x;
    valid(
      exact(rule, ["mode", "discount", "budget", "authorized", "end"]) &&
        rule.authorized === true &&
        int(rule.end) &&
        int(now) &&
        now < rule.end &&
        int(rule.budget) &&
        int(rule.discount) &&
        ["cap", "optional", "required"].includes(rule.mode),
    );
    const rates = unpack(items, reply, check, now);
    return rates
      .map((rate) => {
        const best = floor(rate, rule.mode, rule.discount);
        valid(best);
        return { rate, ...best };
      })
      .sort((a, b) => a.total - b.total || a.rate.id - b.rate.id);
  }
  function next(x, now) {
    try {
      const first = rank(x, now)[0];
      if (!first || first.total > x.rule.budget) return { state: "outside" };
      return {
        state: "verify",
        id: first.rate.id,
        minimum: first.total,
        discount: first.discount,
      };
    } catch {
      return { state: "hold" };
    }
  }
  // Compare the actual cart with every other eligible lower bound again.
  // Returning a candidate does not allocate a send or prove a human receipt.
  function confirm(x, receipt, now) {
    try {
      const [first, other] = rank(x, now);
      const { cart, id, checked, check } = receipt;
      valid(
        check === x.check &&
          id === first.rate.id &&
          int(checked) &&
          first.rate.read <= checked &&
          checked <= now &&
          now - checked <= 5,
      );
      valid(
        cart.status === "ready" &&
          cart.count === 1 &&
          cart.currency === "KRW" &&
          cart.decimals === 0 &&
          cart.sku === first.rate.sku &&
          cart.tax === 0 &&
          int(cart.discount) &&
          cart.discount <= x.rule.discount &&
          cart.coupon_applied === cart.discount > 0,
      );
      valid(first.discount === null || cart.discount === first.discount);
      const total = quote(first.rate, cart.discount);
      valid(
        int(cart.total) &&
          int(cart.shipping) &&
          cart.total === total &&
          cart.shipping === total - first.rate.unit + cart.discount &&
          total <= x.rule.budget &&
          (x.rule.mode !== "cap" || total === first.total) &&
          (!other || total <= other.total),
      );
      return { id, sku: cart.sku, total };
    } catch {
      return null;
    }
  }
  const api = Object.freeze({ plan, floor, next, confirm });
  if (typeof module === "object" && module.exports) module.exports = api;
  else globalThis.OfferWatchAllowance = api;
})();
