"use strict";
// Only the public bounds-1 file may leave the seller. front-1 is an internal
// candidate for a fresh check. Its last field is never a receipt.
const Bounds = (() => {
  const F = typeof module !== "undefined" ? require("./frontier.js") : Frontier;
  const L = typeof module !== "undefined" ? require("./launch.js") : Launch;
  const check = (x) => {
    if (!x) throw Error("상품 목록과 배송비 범위, 시각, 등록 회차를 확인하세요.");
  };
  const amount = (s) => typeof s === "string" && /^[1-9][0-9]{0,11}$/.test(s);
  const integer = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
  const utf8 = (s) => new TextEncoder().encode(s).length;
  function validate(rows) {
    check(Array.isArray(rows) && rows.length > 0 && rows.length <= F.maximum);
    const lows = rows.map((r) => {
      check(Array.isArray(r) && r.length === 4);
      const [sku, p, low, high] = r;
      check(
        p === null
          ? low === null && high === null
          : amount(high) && amount(low) && Number(low) <= Number(high),
      );
      return [sku, p, low];
    });
    F.validateRows(lows);
    return lows;
  }
  const encode = (spec, rows, version) =>
    JSON.stringify([
      version,
      Object.values(F.context(spec.scope)),
      spec.registeredStep,
      spec.step,
      spec.observedAt,
      spec.validUntil,
      spec.depth,
      rows,
    ]);
  function candidate(stamp, rows) {
    if (!rows.length) return { ...stamp, rows: [], text: null, refresh: false, file: null };
    const low = validate(rows);
    let text = encode(stamp, low, "front-1");
    const refresh = text.length > F.limit;
    if (refresh) text = encode(stamp, null, "front-1");
    F.read(text, { ...stamp, approved: true });
    return { ...stamp, rows: low, text, refresh, file: encode(stamp, rows, "bounds-1") };
  }
  function issue({ scope, history, depth, approved }) {
    check(approved === true && Array.isArray(history) && history.length >= 2 && history.length <= 64);
    const lows = history.map((frame) => ({ ...frame, rows: validate(frame.rows) }));
    const base = F.issue({ scope, history: lows, depth, approved });
    const { registeredStep, step, observedAt, validUntil } = base;
    const maps = history.map((frame) => new Map(frame.rows.map((r) => [r[0], r])));
    const chosen = history.at(-1).rows.filter(([sku, p, low]) => {
      if (p === null || Number(p) >= Number(maps[0].get(sku)[1])) return false;
      let count = 0;
      for (let k = 1; k < maps.length - 1; k++) {
        const [, prev, , high] = maps[k].get(sku);
        if (
          prev !== null &&
          Number(prev) <= Number(p) &&
          Number(high) <= Number(low) &&
          ++count >= depth
        )
          return false;
      }
      return true;
    });
    return candidate(
      { scope: base.scope, registeredStep, step, observedAt, validUntil, depth },
      chosen,
    );
  }
  function open(file, expected) {
    check(expected?.approved === true && typeof file === "string" && file.length <= 65536);
    const { scope, registeredStep, step, observedAt, validUntil, depth } = expected;
    const rows = JSON.parse(file)?.[7];
    check(
      Array.isArray(rows) && rows.length > 0 && rows.every((r) => Array.isArray(r) && r[1] !== null),
    );
    const stamp = { scope: F.context(scope), registeredStep, step, observedAt, validUntil, depth };
    const decoded = candidate(stamp, rows);
    check(decoded.file === file);
    return {
      text: decoded.text,
      stamp,
      view: decoded.refresh ? { ...stamp, rows: decoded.rows } : null,
    };
  }
  const fields = "id,type,sku,prices,is_in_stock,is_purchasable,is_on_backorder,has_options,on_sale";
  function ids(value) {
    check(
      Array.isArray(value) &&
        value.length >= 1 &&
        value.length <= 100 &&
        value.every((n) => integer(n) && n > 0) &&
        new Set(value).size === value.length,
    );
    return [...value].sort((a, b) => a - b);
  }
  function query(list) {
    return (
      "/wp-json/wc/store/v1/products?include=" +
      ids(list).join(",") +
      "&orderby=include&per_page=100&_fields=" +
      fields
    );
  }
  function parse(source, requested) {
    check(typeof source === "string" && source.length <= L.limit && utf8(source) <= L.limit);
    const raw = source.replace(/^\uFEFF/, "");
    check(Array.isArray(JSON.parse(raw)));
    const products = L.merchant('{"products":' + raw + "}", "json");
    const order = ids(requested ?? products.map((x) => x.id));
    check(products.length === order.length);
    const rows = products
      .sort((a, b) => a.id - b.id)
      .map((x, i) => {
        check(
          Object.keys(x).length === fields.split(",").length &&
            fields.split(",").every((k) => Object.hasOwn(x, k)),
        );
        check(
          x.id === order[i] &&
            x.type === "simple" &&
            x.has_options === false &&
            x.is_on_backorder === false &&
            typeof x.on_sale === "boolean",
        );
        check(
          typeof x.is_in_stock === "boolean" &&
            typeof x.is_purchasable === "boolean" &&
            (!x.is_in_stock || x.is_purchasable),
        );
        const m = x.prices;
        check(
          m?.currency_code === "KRW" &&
            m.currency_minor_unit === 0 &&
            amount(m.price) &&
            m.price_range == null,
        );
        return [x.sku, x.is_in_stock ? m.price : null];
      });
    F.validateRows(rows.map(([s, p]) => [s, p, p]));
    return { ids: order, rows };
  }
  function rule(fee) {
    check(typeof fee === "string" && fee.length <= 51);
    const terms = fee.split(",");
    check(terms.every((x) => /^(0|[1-9][0-9]{0,11})$/.test(x)));
    if (terms.length === 1) return { maximumFee: Number(fee) };
    const [minimumFee, maximumFee, freeFrom, freeBy] = terms.map(Number);
    check(terms.length === 4 && minimumFee <= maximumFee && freeFrom <= freeBy);
    return { minimumFee, maximumFee, freeFrom, freeBy };
  }
  function frame(
    products,
    { step, observedAt, validUntil, maximumFee, minimumFee = 0, freeFrom = 1e12, freeBy = 1e12 },
  ) {
    check(integer(step) && integer(observedAt) && integer(validUntil) && validUntil > observedAt);
    check(
      integer(freeFrom) &&
        integer(freeBy) &&
        freeFrom <= freeBy &&
        freeBy <= 1e12 &&
        integer(maximumFee) &&
        integer(minimumFee) &&
        maximumFee >= minimumFee &&
        maximumFee < 1e12,
    );
    const rows = products.rows.map(([s, p]) =>
      p === null
        ? [s, null, null, null]
        : [
            s,
            p,
            String(Number(p) + (Number(p) < freeFrom ? minimumFee : 0)),
            String(Number(p) + (Number(p) < freeBy ? maximumFee : 0)),
          ],
    );
    validate(rows);
    return { step, observedAt, validUntil, rows };
  }
  return Object.freeze({ issue, open, parse, query, frame, rule, ids, fields });
})();
if (typeof module !== "undefined") module.exports = Bounds;
