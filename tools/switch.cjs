"use strict";
// Local pilot. Each replacement is complete. The owner approves a single
// trusted shop, catalog and common deadline for one limited edition.
const { context, validateRows } = require("./frontier.js");
const { merchant } = require("./launch.js");
const check = (v) => {
  if (!v) throw Error("행사, 상품, 적용 구역과 배송 조건을 확인하세요.");
};
const nat = (v) => Number.isSafeInteger(v) && v >= 0 && !Object.is(v, -0);
const won = (v) => nat(v) && v < 1e12;
const amount = (v) => typeof v === "string" && /^[1-9][0-9]{0,11}$/.test(v);
const code = (v) => typeof v === "string" && /^[0-9]{5}$/.test(v);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function parse(raw) {
  check(typeof raw === "string" && raw.length > 0 && raw.length <= 65536);
  const [value] = merchant('{"products":[' + raw + "]}", "json");
  check(same(value, JSON.parse(raw)));
  return value;
}
function validate(doc, format) {
  check(Array.isArray(doc) && doc.length === 7 && ["json", "html", "price"].includes(format));
  const [v, market, step, at, end, items, rates] = doc;
  check(v === "switch-1" && Array.isArray(market) && market.length === 4);
  const [store, country, currency, edition] = market;
  context({ store, country, currency, edition });
  check(nat(step) && step > 0 && nat(at) && nat(end) && end > at && end - at <= 86400000);
  const terse = format === "price";
  check(Array.isArray(rates) && rates.length === (terse ? 0 : 2));
  for (const [i, r] of rates.entries()) {
    check(
      Array.isArray(r) &&
        r.length === 4 &&
        (i === 0 ? code(r[0]) : r[0] === "default") &&
        r.slice(1).every(won),
    );
  }
  check(Array.isArray(items) && items.length <= 100);
  if (items.length)
    validateRows(
      items.map((r) => {
        check(
          Array.isArray(r) &&
            r.length === (terse ? 2 : 3) &&
            amount(r[1]) &&
            (terse || r[2] === 0 || r[2] === 1),
        );
        for (const rate of rates) check(won(Number(r[1]) + rate[1 + r[2]]));
        return [r[0], r[1], r[1]];
      }),
    );
  return doc;
}
function encode(doc, format) {
  const [v, market, step, at, end, rows, rates] = validate(doc, format);
  const lines = [
    [v, ...market, "revision", step, "from", at, "until", end].join(" "),
    rates.length ? "SKU Price Class" : "SKU Price",
    ...rows.map((r) => r.join(" ")),
  ];
  if (rates.length)
    lines.push("Postcode Standard Class1 FreeFrom", ...rates.map((r) => r.join(" ")));
  const text = format === "json" ? JSON.stringify(doc) : "<pre>" + lines.join("<br>") + "</pre>";
  check(text.length <= 16384);
  return text;
}
function read(text, format) {
  check(typeof text === "string" && text.length <= 16384);
  let doc;
  if (format === "json") doc = JSON.parse(text);
  else {
    const lines = text.slice(5, -6).split("<br>");
    const h = lines.shift().split(" ");
    lines.shift();
    const rates =
      format === "html"
        ? lines
            .splice(-3)
            .slice(1)
            .map((s) => {
              const [name, ...r] = s.split(" ");
              return [name, ...r.map(Number)];
            })
        : [];
    doc = [
      h[0],
      h.slice(1, 5),
      Number(h[6]),
      Number(h[8]),
      Number(h[10]),
      lines.map((s) => {
        const r = s.split(" ");
        if (r.length === 3) r[2] = Number(r[2]);
        return r;
      }),
      rates,
    ];
  }
  check(encode(doc, format) === text);
  return doc;
}
function prepare(value) {
  check(value && same(Object.keys(value).sort(), ["items", "zones"]));
  const { items, zones } = value;
  const keys = Object.keys(zones).filter((s) => s !== "default");
  check(
    Array.isArray(items) &&
      items.length >= 1 &&
      items.length <= 100 &&
      keys.length === 1 &&
      code(keys[0]),
  );
  const rates = [keys[0], "default"].map((k) => {
    const r = zones[k];
    check(Array.isArray(r) && r.length === 3 && r.every(won));
    return [k, ...r];
  });
  const rows = [];
  validateRows(
    items.map((r) => {
      check(Array.isArray(r) && r.length === 4 && typeof r[3] === "boolean");
      const [sku, p, original, special] = r;
      if (p !== null || original !== null) {
        check(amount(p) && amount(original) && Number(p) < Number(original));
        rows.push([sku, p, Number(special)]);
      }
      return [sku, "1", "1"];
    }),
  );
  return { rows, rates, catalog: items.map((r) => r[0]) };
}
function publisher({ scope, approved, end }) {
  check(approved === true && nat(end));
  const market = Object.values(context(scope));
  let previous = null,
    last = 0,
    revision = 0;
  function scan(value, at) {
    check(nat(at) && at >= last && at < end && end - at <= 86400000);
    const { rows, rates, catalog } = prepare(value);
    if (previous) check(same(previous.catalog, catalog) && previous.rates[0][0] === rates[0][0]);
    last = at;
    if (previous && same(previous.rows, rows) && same(previous.rates, rates)) return null;
    const prefix = ["switch-1", market, revision + 1, at, end];
    const both = [...prefix, rows, rates];
    const docs = {
      json: encode(both, "json"),
      html: encode(both, "html"),
      price: encode([...prefix, rows.map((r) => r.slice(0, 2)), []], "price"),
    };
    previous = { rows, rates, catalog };
    return { step: ++revision, at, end, docs };
  }
  return Object.freeze({ scan });
}
function project(text, format, postcode, scope) {
  check(code(postcode));
  const [, market, step, at, end, rows, rates] = read(text, format);
  check(same(market, Object.values(context(scope))));
  const rate = rates.find((r) => r[0] === postcode) ?? rates.at(-1);
  return {
    step,
    at,
    end,
    rows: rows.map(([sku, p, cls]) => {
      const fee = rate && Number(p) < rate[3] ? rate[1 + cls] : 0;
      return [sku, p, String(Number(p) + fee)];
    }),
  };
}
module.exports = { publisher, project, read, parse, prepare };
