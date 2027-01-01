"use strict";
// Pilot scope: two approved alternatives, guest, one physical item, KR 04524,
// integer KRW, no tax, coupons or extra charges. Never authorize a purchase.
const Twins = (() => {
  function check(ok) {
    if (!ok) throw new TypeError("배송 조건이나 금액을 확인해 주세요.");
  }
  function amount(n, zero = false) {
    check(Number.isSafeInteger(n) && n >= (zero ? 0 : 1) && n <= 1e9);
    return n;
  }
  function price(unit, t) {
    amount(unit);
    check(t && Object.keys(t).length === 2);
    amount(t.paid, true);
    return amount(unit + (unit >= amount(t.minimum) ? 0 : t.paid));
  }
  function decide(open, items, fees, mode) {
    for (const a of [open, items, fees])
      check(Array.isArray(a) && a.length === 2);
    check(["unit", "free", "one", "rules", "current"].includes(mode));
    const old = [0, 1].map((j) =>
      amount(amount(open[j].unit) + amount(open[j].shipping, true)),
    );
    const goal = Math.min(...old);
    const a = old.indexOf(goal),
      b = 1 - a;
    const projected = [0, 1].map((j) => {
      amount(items[j]);
      if (mode === "unit") return items[j];
      if (mode === "one" && j === b) return null;
      if (fees[j] === null) return null;
      amount(fees[j], true);
      if (mode === "free" && fees[j] !== 0) return null;
      return amount(items[j] + fees[j]);
    });
    const better = (scores) => (scores[a] <= scores[b] ? a : b);
    let pick;
    if (projected[a] === null && projected[b] === null) pick = better(items);
    else if (projected[a] !== null && projected[b] !== null)
      pick = better(projected);
    else {
      const known = projected[a] === null ? b : a;
      pick = projected[known] < goal ? known : 1 - known;
    }
    return { pick, goal, projected };
  }
  function choose(open, items, terms, mode) {
    check(Array.isArray(terms) && terms.length === 2);
    return decide(
      open,
      items,
      [0, 1].map((j) => price(items[j], terms[j]) - items[j]),
      mode,
    );
  }
  // Restricted canonical publication. Fail closed on gaps, overlaps or another destination.
  function document(t, fmt) {
    price(1, t);
    if (fmt === "html")
      return (
        "<p>KR 04524 · " +
        t.minimum.toLocaleString("ko-KR") +
        "원 이상 무료배송 · 미만 " +
        t.paid.toLocaleString("ko-KR") +
        "원</p>"
      );
    check(fmt === "json");
    const band = (orderValue, value) => ({
      "@type": "ShippingConditions",
      shippingDestination: {
        "@type": "DefinedRegion",
        addressCountry: "KR",
        postalCode: "04524",
      },
      orderValue: { "@type": "MonetaryAmount", currency: "KRW", ...orderValue },
      shippingRate: { "@type": "MonetaryAmount", currency: "KRW", value },
    });
    return JSON.stringify({
      "@context": "https://schema.org",
      "@type": "ShippingService",
      shippingConditions: [
        band({ minValue: 0, maxValue: t.minimum - 1 }, t.paid),
        band({ minValue: t.minimum }, 0),
      ],
    });
  }
  function read(text, fmt) {
    check(typeof text === "string" && text.length < 4096);
    let t;
    if (fmt === "html") {
      const m =
        /^<p>KR 04524 · ([\d,]+)원 이상 무료배송 · 미만 ([\d,]+)원<\/p>$/.exec(
          text,
        );
      check(m);
      t = {
        minimum: Number(m[1].replaceAll(",", "")),
        paid: Number(m[2].replaceAll(",", "")),
      };
    } else {
      const { shippingConditions: c } = JSON.parse(text);
      t = { minimum: c[1].orderValue.minValue, paid: c[0].shippingRate.value };
    }
    check(document(t, fmt) === text);
    return t;
  }
  function reuse(open, items, files, keys, fmt, mode, sha) {
    check(
      ["one", "rules"].includes(mode) &&
        [files, keys].every((a) => Array.isArray(a) && a.length === 2),
    );
    const fees = [0, 1].map((j) => {
      if (files[j] === null || keys[j] === null) return null;
      const t = read(files[j], fmt);
      const key = sha(
        [
          "OW-" + "AB"[j],
          "KR",
          "04524",
          "guest",
          "1",
          "KRW",
          t.minimum,
          t.paid,
        ].join("|"),
      ).slice(0, 24);
      return key === keys[j] ? price(items[j], t) - items[j] : null;
    });
    return decide(open, items, fees, mode);
  }
  return { choose, decide, document, read, reuse };
})();
if (typeof module === "object" && module.exports) module.exports = Twins;
