"use strict";
// The short form only applies to this one synthetic merchant with WX-1xx SKUs.
function shelfFormat(entries, style) {
  const rows = entries.map(([id, price]) => {
    if (!/^WX-10[1-8]$/.test(id) || !Number.isSafeInteger(price) || price <= 0)
      throw Error("item");
    return [id, price];
  });
  if (rows.length < 1 || rows.length > 5) throw Error("count");
  const long = ([id, price]) => id + " " + price + "원";
  const short = ([id, price]) => id.slice(3) + "/" + price;
  if (style === "first")
    return {
      title: "배송 포함 · 모의 재할인",
      message:
        long(rows[0]) +
        (rows.length > 1 ? " 외 " + (rows.length - 1) + "개" : ""),
    };
  if (style === "brief") {
    const split = rows.length > 3 ? 2 : 1;
    return {
      title: "WX 배송포함₩ " + rows.slice(0, split).map(short).join(" "),
      message: rows.slice(split).map(short).join(" ") || "단품 1개 기준",
    };
  }
  return {
    title: "배송 포함 단품 " + rows.length + "개",
    message: rows.map(long).join(" · "),
  };
}
if (typeof module === "object") module.exports = shelfFormat;
