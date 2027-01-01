"use strict";
// Only accept a small, trusted calendar for one pre-agreed public market and series.
function need(ok) {
  if (!ok) throw new Error("Invalid sale calendar");
}
function calendar(raw, format) {
  need(typeof raw === "string" && raw.length > 0 && raw.length <= 32768);
  let rows;
  if (format === "json") {
    rows = JSON.parse(raw);
    need(JSON.stringify(rows) === raw);
  } else {
    need(format === "html");
    const matches = Array.from(
      raw.matchAll(
        /<tr><td>([a-zA-Z0-9][a-zA-Z0-9._-]{0,63})<\/td><td>([1-9][0-9]{0,14})<\/td><td>([1-9][0-9]{0,14})<\/td><\/tr>/g,
      ),
    );
    need(raw === "<table>" + matches.map((m) => m[0]).join("") + "</table>");
    rows = matches.map((m) => [m[1], Number(m[2]), Number(m[3])]);
  }
  need(Array.isArray(rows) && rows.length <= 128);
  const map = new Map();
  for (const row of rows) {
    need(Array.isArray(row) && row.length === 3);
    const [sku, entry, end] = row;
    need(
      typeof sku === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(sku),
    );
    need(
      [entry, end].every(
        (v) => Number.isSafeInteger(v) && v > 0 && v <= 253402300799999,
      ),
    );
    const key = sku + "/" + entry;
    need(!map.has(key));
    map.set(key, end);
  }
  return Object.freeze({
    duration(sku, entry, until, now = Date.now()) {
      need(
        typeof sku === "string" &&
          Number.isSafeInteger(entry) &&
          Number.isSafeInteger(until) &&
          Number.isSafeInteger(now),
      );
      const end = map.get(sku + "/" + entry);
      if (!end) return 0;
      const remaining = Math.min(end, until) - now;
      return remaining >= 660 ? Math.min(820, remaining - 80) : 0;
    },
  });
}
module.exports = { calendar };
