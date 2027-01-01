"use strict";
// Runs only in the isolated world of the user-selected shop document.
// No budget, consent deadline, badge, notification, or local decision enters this function.
async function cartlinkRead(site, id) {
  try {
    const need = (x) => {
      if (!x) throw Error("hold");
    };
    const num = (x, max = 1e12) => {
      need(Number.isSafeInteger(x) && x > 0 && x < max);
      return x;
    };
    const price = (x) => {
      need(typeof x === "string" && /^(?:0|[1-9]\d{0,11})$/.test(x));
      return Number(x);
    };
    const currency = (v) =>
      need(v.currency_code === "KRW" && v.currency_minor_unit === 0);
    const empty = (x) => need(Array.isArray(x) && x.length === 0);
    const one = (x) => {
      need(Array.isArray(x) && x.length === 1);
      return x[0];
    };
    const sku = (x) => {
      need(
        typeof x === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}$/.test(x),
      );
      return x;
    };
    const stock = (x) => {
      if (x.low_stock_remaining !== null) num(x.low_stock_remaining);
    };
    function cart(d) {
      for (const a of [d.coupons, d.fees, d.errors, d.totals.tax_lines])
        empty(a);
      const t = d.totals;
      currency(t);
      need(Array.isArray(d.items) && num(d.items_count, 21) === d.items.length);
      const lines = [],
        keys = new Set(),
        ids = new Set(),
        labels = new Set();
      let subtotal = 0;
      for (const i of d.items) {
        num(i.id, 2147483648);
        sku(i.sku);
        need(
          i.type === "simple" &&
            i.catalog_visibility === "visible" &&
            i.quantity === 1 &&
            i.parent_item_key === null,
        );
        empty(i.variation);
        empty(i.item_data);
        need(
          i.backorders_allowed === false && i.show_backorder_badge === false,
        );
        stock(i);
        for (const k of ["is_in_stock", "is_purchasable"])
          need(!(k in i) || i[k] === true);
        const q = i.quantity_limits,
          p = i.prices,
          v = i.totals;
        need(q.minimum === 1 && q.multiple_of === 1 && num(q.maximum));
        need(
          typeof i.key === "string" &&
            i.key.length > 0 &&
            !keys.has(i.key) &&
            !ids.has(i.id) &&
            !labels.has(i.sku.toLowerCase()),
        );
        keys.add(i.key);
        ids.add(i.id);
        labels.add(i.sku.toLowerCase());
        currency(p);
        currency(v);
        const unit = num(price(p.price));
        need(
          unit === price(v.line_subtotal) &&
            unit === price(v.line_total) &&
            unit <= price(p.regular_price),
        );
        need(price(v.line_subtotal_tax) === 0 && price(v.line_total_tax) === 0);
        lines.push({ id: i.id, sku: i.sku, unit });
        subtotal += unit;
      }
      for (const k of [
        "total_items_tax",
        "total_fees",
        "total_fees_tax",
        "total_discount",
        "total_discount_tax",
        "total_tax",
      ])
        need(price(t[k]) === 0);
      need(subtotal === price(t.total_items));
      let shipping = 0,
        rate = "virtual";
      if (d.needs_shipping === true) {
        need(
          d.has_calculated_shipping === true &&
            d.shipping_address.country === "KR",
        );
        const pack = one(d.shipping_rates);
        need(
          pack.destination.country === "KR" &&
            Array.isArray(pack.items) &&
            pack.items.length === lines.length,
        );
        for (const it of pack.items)
          need(it.quantity === 1 && keys.delete(it.key));
        const method = one(pack.shipping_rates);
        currency(method);
        need(
          method.selected === true &&
            method.method_id === "flat_rate" &&
            price(method.taxes) === 0,
        );
        rate = "flat_rate:" + num(method.instance_id, 2147483648);
        shipping = price(method.price);
        need(
          method.rate_id === rate &&
            shipping === price(t.total_shipping) &&
            price(t.total_shipping_tax) === 0,
        );
      } else {
        need(
          d.needs_shipping === false &&
            d.has_calculated_shipping === false &&
            t.total_shipping === null &&
            t.total_shipping_tax === null,
        );
        empty(d.shipping_rates);
      }
      need(subtotal + shipping === price(t.total_price));
      return {
        lines: lines.sort((a, b) => a.id - b.id),
        rate,
        shipping,
        total: subtotal + shipping,
      };
    }
    function product(p) {
      need(
        num(p.id, 2147483648) === id &&
          p.type === "simple" &&
          p.is_in_stock === true &&
          p.is_purchasable === true,
      );
      need(
        p.has_options === false &&
          p.is_on_backorder === false &&
          p.is_password_protected === false,
      );
      stock(p);
      sku(p.sku);
      currency(p.prices);
      const unit = num(price(p.prices.price)),
        regular = num(price(p.prices.regular_price));
      need(unit <= regular && typeof p.on_sale === "boolean");
      const info = {
        id,
        sku: p.sku,
        unit,
        regular,
        active: p.on_sale,
        deal: null,
      };
      const a = p.extensions?.["offerwatch-cartlink"];
      if (a === undefined) return info;
      need(
        a &&
          typeof a === "object" &&
          Object.keys(a).length === 6 &&
          a.sku === p.sku &&
          a.regular === regular,
      );
      const { start, end, shipping, sale } = a;
      need(
        num(start) < num(end, 4102444801) &&
          num(sale) < regular &&
          Number.isSafeInteger(shipping) &&
          shipping >= 0 &&
          shipping + regular < 1e12,
      );
      need(
        p.on_sale
          ? unit === sale && price(p.prices.sale_price) === unit
          : unit === regular,
      );
      return {
        ...info,
        deal: { start: start * 1000, end: end * 1000, shipping, sale },
      };
    }
    need(
      site === location.origin &&
        (location.protocol === "https:" ||
          (location.protocol === "http:" && location.hostname === "127.0.0.1")),
    );
    const begin = Date.now();
    const url =
      site +
      "/wp-json/wc/store/v1/" +
      (id === null ? "cart" : "products/" + num(id, 2147483648));
    const res = await fetch(url, {
      method: "GET",
      mode: "same-origin",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(2500),
    });
    need(
      res.status === 200 &&
        !res.redirected &&
        res.url === url &&
        /^application\/json(?:;|$)/i.test(
          res.headers.get("content-type") || "",
        ),
    );
    const age = res.headers.get("age");
    need(age === null || age === "0");
    const stamp = Date.parse(res.headers.get("date"));
    need(
      Number.isFinite(stamp) &&
        stamp >= begin - 2500 &&
        stamp <= Date.now() + 1500,
    );
    const reader = res.body.getReader(),
      decoder = new TextDecoder("utf-8", { fatal: true });
    let total = 0,
      text = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > 1048576) {
        await reader.cancel();
        return null;
      }
      text += decoder.decode(value, { stream: true });
    }
    const d = JSON.parse(text + decoder.decode());
    const out = id === null ? cart(d) : product(d);
    need(Date.now() >= begin && Date.now() < begin + 2500);
    return { begin, out };
  } catch {
    return null;
  }
}

// The reusable decision code only needs the reduced facts, never a cart token or customer data.
function decide(base, choice, offer, stamp) {
  const line = base.lines.find((x) => x.id === choice.id);
  if (
    !line ||
    !offer ||
    offer.id !== line.id ||
    offer.sku !== line.sku ||
    stamp >= choice.until
  )
    return "hold";
  const a = offer.deal;
  if (!a) return "unknown";
  if (a.end <= stamp || a.start >= choice.until) return "hold";
  const diff = line.unit - a.sale;
  if (
    diff <= 0 ||
    base.total - diff > choice.limit ||
    base.shipping !== a.shipping
  )
    return "outside";
  if (a.start > stamp) return offer.active ? "hold" : "scheduled";
  return offer.active && offer.unit === a.sale ? "confirm" : "hold";
}
function prove(base, choice, first, fresh, last, now) {
  if (
    !first ||
    !fresh ||
    !last ||
    !Number.isSafeInteger(now) ||
    now < last.begin ||
    first.begin > fresh.begin ||
    fresh.begin > last.begin ||
    first.begin + 2500 <= now
  )
    return null;
  if (
    decide(base, choice, first.out, first.begin) !== "confirm" ||
    decide(base, choice, last.out, now) !== "confirm" ||
    JSON.stringify(first.out) !== JSON.stringify(last.out)
  )
    return null;
  const current = fresh.out;
  if (
    current.lines.length !== base.lines.length ||
    base.rate !== current.rate ||
    base.shipping !== current.shipping ||
    current.total > choice.limit ||
    current.total >= base.total
  )
    return null;
  for (let i = 0; i < base.lines.length; i++) {
    const a = base.lines[i],
      b = current.lines[i];
    if (
      a.id !== b.id ||
      a.sku !== b.sku ||
      b.unit !== (a.id === choice.id ? first.out.unit : a.unit)
    )
      return null;
  }
  const line = base.lines.find((x) => x.id === choice.id);
  if (base.total - current.total !== line.unit - first.out.unit) return null;
  const before = Math.min(first.begin + 2500, choice.until, first.out.deal.end);
  if (now + 300 >= before) return null;
  return {
    sku: line.sku,
    total: current.total,
    saved: base.total - current.total,
    before,
    end: Math.min(choice.until, first.out.deal.end),
  };
}
if (typeof module !== "undefined")
  module.exports = { cartlinkRead, decide, prove };
