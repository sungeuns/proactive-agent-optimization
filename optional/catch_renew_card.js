"use strict";
// A strict reader for the lab's published card grammar, shared by all arms.
function readPage(raw) {
  const [head, ...lines] = raw.split("\n");
  if (
    head !== "<!doctype html><meta charset=utf-8><title>OfferWatch</title>" ||
    lines.length !== 8
  )
    throw Error("page");
  const rows = lines.map((line, i) => {
    const parts = line.split('<script type="application/ld+json">');
    const found =
      /^<article><h2>(WX-10[1-8])<\/h2><p>(\d+) KRW<\/p><p>End (\d+)<\/p>(?:<p>Regular (\d+) (\d+)<\/p>)?<\/article>$/.exec(
        parts[0],
      );
    if (!found || parts.length > 2 || found[1] !== "WX-" + (101 + i))
      throw Error("card");
    const [, sku, unit, end, stamp, prior] = found;
    const row = [
      sku,
      +unit,
      +end,
      stamp === undefined ? null : +stamp,
      prior === undefined ? null : +prior,
    ];
    if (!row.slice(1).every((n) => n === null || Number.isSafeInteger(n)))
      throw Error("amount");
    if (parts.length === 2) {
      if (!parts[1].endsWith("</script>")) throw Error("data");
      const p = JSON.parse(parts[1].slice(0, -9));
      const a = p.additionalProperty;
      if (
        p["@context"] !== "https://schema.org" ||
        p["@type"] !== "Product" ||
        p.offers["@type"] !== "Offer" ||
        p.offers.priceCurrency !== "KRW" ||
        !Array.isArray(a) ||
        a.length !== (stamp === undefined ? 1 : 3) ||
        a.some(
          (f, j) =>
            f["@type"] !== "PropertyValue" ||
            f.name !== ["End", "Observed", "Regular"][j],
        )
      )
        throw Error("schema");
      const copy = [
        p.sku,
        p.offers.price,
        a[0].value,
        ...(a.length === 1 ? [null, null] : [a[1].value, a[2].value]),
      ];
      if (JSON.stringify(copy) !== JSON.stringify(row)) throw Error("mismatch");
      return copy;
    }
    return row;
  });
  if (rows.some((row) => (row[3] === null) !== (rows[0][3] === null)))
    throw Error("mixed");
  return rows;
}
if (typeof module === "object") module.exports = readPage;
