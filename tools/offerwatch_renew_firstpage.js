"use strict";
// One immutable store snapshot. Public price hints never authorize a notification.
// Run with node for a local example. No dependencies, accounts, or network.
const FirstPage = (() => {
  const requireValid = (v) => {
    if (!v) throw new Error("Invalid FirstPage record");
  };
  const token = (s) => typeof s === "string" && /^[A-Za-z0-9_-]{1,48}$/.test(s);
  const price = (p) => Number.isSafeInteger(p) && p > 0;
  function validate(rows, ids) {
    requireValid(Array.isArray(rows) && rows.length > 0 && rows.length <= 4096);
    for (const row of rows) {
      requireValid(
        Array.isArray(row) &&
          row.length === 2 &&
          token(row[0]) &&
          price(row[1]) &&
          !ids.has(row[0]),
      );
      ids.add(row[0]);
    }
  }
  function publish(snapshot, rows) {
    requireValid(token(snapshot));
    validate(rows, new Set());
    const copy = rows.map((r) => [...r]);
    return (offset, size) => {
      requireValid(
        Number.isSafeInteger(offset) &&
          offset >= 0 &&
          offset < copy.length &&
          price(size) &&
          size <= 4096,
      );
      return {
        snapshot,
        offset,
        count: copy.length,
        items: copy.slice(offset, offset + size).map((row) => [...row]),
      };
    };
  }
  async function find({ snapshot, sku, max, read, pages = 4096 }) {
    requireValid(
      token(snapshot) &&
        token(sku) &&
        price(max) &&
        price(pages) &&
        pages <= 4096,
    );
    let offset = 0,
      total = null;
    const ids = new Set();
    for (let i = 0; i < pages; i++) {
      const record = await read(offset);
      requireValid(
        record &&
          Object.keys(record).sort().join(",") ===
            "count,items,offset,snapshot",
      );
      const { count, items } = record;
      requireValid(
        record.snapshot === snapshot &&
          record.offset === offset &&
          price(count) &&
          count <= 4096 &&
          (total === null || count === total),
      );
      total = count;
      validate(items, ids);
      offset += items.length;
      requireValid(offset <= total);
      const hit = items.find((r) => r[0] === sku);
      if (hit) return hit[1] <= max ? "recheck" : "over";
      if (offset === total) return "absent";
    }
    return "incomplete";
  }
  function decide({ allowed, sku, max, now, expires, quote }) {
    if (
      allowed !== true ||
      !token(sku) ||
      !price(max) ||
      !Number.isSafeInteger(now) ||
      now < 0 ||
      !price(expires) ||
      now >= expires
    )
      return null;
    if (
      !quote ||
      quote.sku !== sku ||
      quote.currency !== "KRW" ||
      quote.units !== 1 ||
      quote.status !== 201 ||
      !price(quote.amount) ||
      quote.amount > max
    )
      return null;
    return quote.amount;
  }
  return Object.freeze({ publish, find, decide });
})();
if (typeof module !== "undefined") {
  module.exports = FirstPage;
  if (require.main === module) {
    (async () => {
      const snapshot = "demo-1",
        sku = "OW-D",
        max = 110000;
      const rows = Array.from({ length: 100 }, (_, i) => [
        "other-" + i,
        105000,
      ]);
      rows.push([sku, 105000]);
      const get = FirstPage.publish(snapshot, rows);
      for (const [size, pages] of [
        [20, 1],
        [20, 6],
        [101, 1],
      ]) {
        let requests = 0;
        const result = await FirstPage.find({
          snapshot,
          sku,
          max,
          pages,
          read: (offset) => {
            requests++;
            return get(offset, size);
          },
        });
        console.log({ size, requests, result });
      }
      const quote = {
        sku,
        currency: "KRW",
        units: 1,
        status: 201,
        amount: 110000,
      };
      for (const now of [349, 350]) {
        const amount = FirstPage.decide({
          sku,
          allowed: true,
          max,
          now,
          expires: 350,
          quote,
        });
        console.log({ now, amount });
      }
    })();
  }
}
