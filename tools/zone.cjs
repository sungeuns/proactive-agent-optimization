"use strict";
// One common, seller-approved domestic offer. No personal address in a request
// for the public document. This experiment handles exact postcodes only.
const { context, validateRows } = require("./frontier.js");
const { parse } = require("./bounds.js");
const ok = (value) => {
  if (!value) throw Error("공개 상품, 예외 지역과 배송료, 기한 또는 승인 범위를 확인하세요.");
};
const tick = (n) => Number.isSafeInteger(n) && n >= 0 && !Object.is(n, -0);
const won = (n) => tick(n) && n < 1e12;
const zip = (s) => typeof s === "string" && /^[0-9]{5}$/.test(s);
const exact = (obj, keys) =>
  obj &&
  typeof obj === "object" &&
  !Array.isArray(obj) &&
  JSON.stringify(Object.keys(obj).sort()) === JSON.stringify([...keys].sort());
const formats = ["price", "flat", "html", "json"];
function rules(zones) {
  const extra = Object.keys(zones)
    .filter((k) => k !== "default")
    .sort();
  ok(extra.length === 1 && extra.every(zip) && exact(zones, ["default", ...extra]));
  return [...extra, "default"].map((k) => {
    const r = zones[k];
    ok(exact(r, ["fee", "threshold"]) && won(r.fee) && won(r.threshold));
    return [k, r.fee, r.threshold];
  });
}
function amount(p, r) {
  const n = Number(p) + (Number(p) >= r[2] ? 0 : r[1]);
  ok(won(n));
  return n;
}
function validate(a, format) {
  ok(formats.includes(format) && Array.isArray(a) && a.length === 7);
  const [kind, scope, step, at, end, products, rates] = a;
  ok(kind === "zone-1" && Array.isArray(scope) && scope.length === 4);
  const [store, country, currency, edition] = scope;
  context({ store, country, currency, edition });
  ok(tick(step) && step > 0 && tick(at) && tick(end) && end > at && end - at <= 86400000);
  ok(Array.isArray(products) && products.length <= 100 && Array.isArray(rates));
  ok(rates.length === (format === "price" ? 0 : format === "flat" ? 1 : 2));
  rates.forEach((r, i) => {
    ok(Array.isArray(r) && r.length === 3 && won(r[1]) && won(r[2]));
    ok(i === rates.length - 1 ? r[0] === "default" : zip(r[0]));
  });
  validateRows(
    products.map((row) => {
      ok(Array.isArray(row) && row.length === 2);
      const [sku, p] = row;
      ok(typeof p === "string" && p !== "");
      for (const rate of rates) amount(p, rate);
      return [sku, p, p];
    }),
  );
  return a;
}
function encode(a, format) {
  const [kind, scope, step, at, end, products, rates] = validate(a, format);
  if (format === "json") return JSON.stringify(a);
  const header = [kind, ...scope, "step", step, "at", at, "before", end].join(" ");
  const lines = [header, "SKU Unit", ...products.map((r) => r.join(" "))];
  if (rates.length) lines.push("Postcode Fee FreeFrom", ...rates.map((r) => r.join(" ")));
  return "<pre>" + lines.join("<br>") + "</pre>";
}
function publish({ scope, approved, step, at, end, initial, live }) {
  ok(
    approved === true &&
      exact(live, ["products", "zones"]) &&
      exact(initial, ["products", "zones"]),
  );
  const rates = rules(live.zones);
  ok(rules(initial.zones)[0][0] === rates[0][0]);
  const before = parse(JSON.stringify(initial.products)),
    now = parse(JSON.stringify(live.products), before.ids);
  const products = [];
  for (const [i, [sku, price]] of now.rows.entries()) {
    const [id, registered] = before.rows[i];
    ok(sku === id && registered !== null);
    if (price !== null && Number(price) < Number(registered)) products.push([sku, price]);
  }
  if (!products.length) return null;
  const header = ["zone-1", Object.values(context(scope)), step, at, end, products];
  return Object.fromEntries(
    formats.map((format) => [
      format,
      encode(
        [...header, format === "price" ? [] : format === "flat" ? rates.slice(-1) : rates],
        format,
      ),
    ]),
  );
}
function read(text, format) {
  ok(
    typeof text === "string" && text.length > 0 && text.length <= 16384 && formats.includes(format),
  );
  let doc;
  if (format === "json") doc = JSON.parse(text);
  else {
    ok(text.startsWith("<pre>") && text.endsWith("</pre>"));
    const lines = text.slice(5, -6).split("<br>");
    const header = lines.shift().split(" ");
    ok(lines.shift() === "SKU Unit");
    const mark = lines.indexOf("Postcode Fee FreeFrom");
    const rates =
      mark < 0
        ? []
        : lines
            .splice(mark)
            .slice(1)
            .map((line) => {
              const [k, f, t] = line.split(" ");
              return [k, Number(f), Number(t)];
            });
    doc = [
      header[0],
      header.slice(1, 5),
      Number(header[6]),
      Number(header[8]),
      Number(header[10]),
      lines.map((line) => line.split(" ")),
      rates,
    ];
  }
  ok(encode(doc, format) === text);
  return doc;
}
function project(text, format, postcode, scope) {
  ok(zip(postcode));
  const [, market, step, at, end, items, rates] = read(text, format);
  ok(JSON.stringify(market) === JSON.stringify(Object.values(context(scope))));
  // The default is the complement of the listed postcodes. Never pool the
  // rates or choose the lowest fee across the two areas.
  const rate = rates.find((r) => r[0] === postcode) ?? rates.at(-1);
  const rows = items.map(([sku, p]) => [sku, p, String(rate ? amount(p, rate) : Number(p))]);
  return { step, at, end, rows };
}
module.exports = { publish, project, read };
