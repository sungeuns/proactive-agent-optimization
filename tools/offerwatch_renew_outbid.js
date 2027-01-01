/* Local comparison. Prior and fresh values only rank the single permitted cart.
   A cart below the previous best is sufficient. A global minimum is never asserted. */
"use strict";
const Outbid = (() => {
  const valid = (x) => Number.isSafeInteger(x) && x >= 0 && x <= 1e9;
  const ok = (condition) => {
    if (!condition)
      throw new TypeError("확인할 수 없는 가격 또는 매장 정보입니다.");
  };
  const pair = (a) => Array.isArray(a) && a.length === 2;
  const zip = "04524";
  function choose(open, items, fresh) {
    ok(pair(open) && pair(items) && pair(fresh));
    for (let j = 0; j < 2; j++) {
      const x = open[j];
      ok(
        valid(x.unit) &&
          x.unit > 0 &&
          valid(x.shipping) &&
          valid(x.unit + x.shipping) &&
          valid(items[j]) &&
          items[j] > 0 &&
          valid(fresh[j] ?? x.shipping) &&
          fresh[j] !== undefined,
      );
    }
    const old = open.map((a) => a.unit + a.shipping);
    const incumbent = old[1] < old[0] ? 1 : 0;
    const projected = items.map((p, j) => p + (fresh[j] ?? open[j].shipping));
    ok(projected.every(valid));
    const pick =
      projected[incumbent] <= projected[1 - incumbent]
        ? incumbent
        : 1 - incumbent;
    return { pick, goal: old[incumbent], projected };
  }
  function read(raw, format, core) {
    ok(
      typeof raw === "string" &&
        raw.length <= 50000 &&
        ["html", "json"].includes(format),
    );
    const parts =
      format === "html" ? raw.split("<!--store-->") : JSON.parse(raw);
    ok(pair(parts));
    const offers = parts.map((doc, j) => {
      const meta = core.read(
        format === "html" ? doc : JSON.stringify(doc),
        "OW-" + "AB"[j],
        format,
      );
      let shipping = null;
      if (format === "html") {
        const rows = doc.split("<p>KR ");
        ok(rows.length === 1 || rows.length === 2);
        if (rows.length === 2) {
          const m = /^04524 배송비 ([0-9,]+)원<\/p>$/.exec(rows[1]);
          ok(m);
          shipping = Number(m[1].replaceAll(",", ""));
          ok(m[1] === shipping.toLocaleString("ko-KR"));
        }
      } else {
        const all = doc.offers[0].shippingDetails;
        ok(Array.isArray(all));
        const rows = all.filter(
          (x) =>
            x["@type"] === "OfferShippingDetails" &&
            x.shippingDestination?.length === 1 &&
            x.shippingDestination[0]["@type"] === "DefinedRegion" &&
            x.shippingDestination[0].addressCountry === "KR" &&
            Array.isArray(x.shippingDestination[0].postalCode) &&
            x.shippingDestination[0].postalCode.length === 1 &&
            x.shippingDestination[0].postalCode[0] === zip,
        );
        ok(rows.length === 1);
        if (Object.hasOwn(rows[0], "shippingRate")) {
          const m = rows[0].shippingRate;
          ok(
            m?.["@type"] === "MonetaryAmount" &&
              m.currency === "KRW" &&
              valid(m.value),
          );
          shipping = m.value;
        }
      }
      ok(
        (shipping === null || valid(shipping)) &&
          Number.isSafeInteger(meta.due) &&
          meta.due > 0,
      );
      return { ...meta, shipping };
    });
    ok(offers[0].due === offers[1].due);
    return offers;
  }
  function gate(state, offers, index, quote, at) {
    if (state.allowed !== true || state.seen !== false) return "withdrawn";
    const q = quote,
      p = offers[index],
      shop = "AB"[index];
    if (
      !shop ||
      !p ||
      !q ||
      q.sku !== "OW-" + shop ||
      q.shop !== shop ||
      q.sku !== p.sku ||
      !Number.isSafeInteger(state.rev) ||
      state.rev < 1 ||
      q.rev !== state.rev ||
      q.status !== 201 ||
      q.zone !== zip ||
      q.quantity !== 1 ||
      q.currency !== "KRW" ||
      !Number.isSafeInteger(at) ||
      at <= 0 ||
      q.until !== p.due ||
      !Number.isSafeInteger(q.until) ||
      !valid(q.unit) ||
      q.unit === 0 ||
      q.unit !== p.unit ||
      !valid(q.shipping) ||
      !valid(q.total) ||
      q.fee !== 0 ||
      q.total !== q.unit + q.shipping
    )
      return "reject";
    const { goal } = choose(
      state.open,
      offers.map((p) => p.unit),
      [null, null],
    );
    if (q.total >= goal) return "over";
    return at + 1400 >= q.until ? "late" : "candidate";
  }
  return { choose, read, gate };
})();
if (typeof module === "object" && module.exports) module.exports = Outbid;
